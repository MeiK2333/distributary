import logging
import shutil
from collections.abc import Callable
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from distributary.api.security import get_current_user
from distributary.core.db import get_db
from distributary.core.languages import LANGUAGES
from distributary.core.models import (
    Checker,
    Generator,
    Problem,
    Solver,
    User,
    Validator,
)
from distributary.core.paths import generator_dir, validator_dir
from distributary.core.schemas import (
    CodeAssetCreate,
    CodeAssetOut,
    CodeAssetPage,
    CodeAssetUpdate,
    SolverCreate,
    SolverOut,
    SolverPage,
    SolverUpdate,
)

CodeAssetModel = Generator | Validator | Checker | Solver

Kind = Literal["generator", "validator", "checker", "solver"]

logger = logging.getLogger(__name__)


def _delete_generator_files(generator: Generator) -> None:
    """删除 generator 后清掉它的生成结果目录；库行已提交，失败只记日志。"""
    directory = generator_dir(generator.problem_id, generator.id)
    try:
        if directory.is_dir():
            shutil.rmtree(directory)
    except OSError as exc:
        logger.warning("清理 generator %s 的生成结果失败：%s", generator.id, exc)


def _delete_validator_files(validator: Validator) -> None:
    """删除 validator 后清掉它的校验结果目录；库行已提交，失败只记日志。"""
    directory = validator_dir(validator.problem_id, validator.id)
    try:
        if directory.is_dir():
            shutil.rmtree(directory)
    except OSError as exc:
        logger.warning("清理 validator %s 的校验结果失败：%s", validator.id, exc)


def _ensure_language(language: str) -> None:
    if language not in LANGUAGES:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail=f"unsupported language: {language}"
        )


def _unset_other_standard(db: Session, problem_id: int, exclude_id: int | None) -> None:
    """标程互斥：将同题目的其他 solver 的 standard 置为 False。"""
    others = db.scalars(
        select(Solver).where(
            Solver.problem_id == problem_id,
            Solver.standard == True,  # noqa: E712
            Solver.id != exclude_id,
        )
    ).all()
    for other in others:
        other.standard = False


def _get_problem_or_404(db: Session, user: User, display_id: str) -> Problem:
    problem = db.scalar(
        select(Problem).where(
            Problem.user_id == user.id, Problem.display_id == display_id
        )
    )
    if problem is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="problem not found")
    return problem


def _get_asset_or_404(
    db: Session, problem: Problem, model: type[CodeAssetModel], kind: str, item_id: int
) -> CodeAssetModel:
    item = db.scalar(
        select(model).where(model.problem_id == problem.id, model.id == item_id)
    )
    if item is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"{kind} not found")
    return item


def _make_router(
    kind: Kind,
    model: type[CodeAssetModel],
    *,
    out_schema: type = CodeAssetOut,
    page_schema: type = CodeAssetPage,
    create_schema: type = CodeAssetCreate,
    update_schema: type = CodeAssetUpdate,
    on_delete: Callable[[CodeAssetModel], None] | None = None,
    single_per_problem: bool = False,
) -> APIRouter:
    prefix = f"/problems/{{display_id}}/{kind}"
    router = APIRouter(prefix=prefix, tags=[kind])

    @router.get("", response_model=page_schema)
    def list_items(
        display_id: str,
        user: Annotated[User, Depends(get_current_user)],
        db: Annotated[Session, Depends(get_db)],
        page: Annotated[int, Query(ge=1)] = 1,
        page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    ) -> CodeAssetPage:
        problem = _get_problem_or_404(db, user, display_id)
        condition = model.problem_id == problem.id
        total = db.scalar(select(func.count()).select_from(model).where(condition)) or 0
        items = db.scalars(
            select(model)
            .where(condition)
            .order_by(model.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
        return page_schema(
            items=[out_schema.model_validate(item) for item in items],
            total=total,
            page=page,
            page_size=page_size,
        )

    @router.post("", response_model=out_schema, status_code=status.HTTP_201_CREATED)
    def create_item(
        display_id: str,
        payload: create_schema,
        user: Annotated[User, Depends(get_current_user)],
        db: Annotated[Session, Depends(get_db)],
    ) -> CodeAssetModel:
        problem = _get_problem_or_404(db, user, display_id)
        data = payload.model_dump()
        _ensure_language(data["language"])
        if single_per_problem:
            existing = db.scalar(select(model).where(model.problem_id == problem.id))
            if existing is not None:
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    detail=f"{kind} already exists for this problem",
                )
        if kind == "solver" and data["standard"]:
            _unset_other_standard(db, problem.id, None)
        item = model(**data, problem_id=problem.id)
        db.add(item)
        try:
            db.commit()
        except IntegrityError as exc:
            # 并发兜底：唯一约束在库层兜住，转成与预检查一致的 409
            db.rollback()
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail=f"{kind} already exists for this problem",
            ) from exc
        return out_schema.model_validate(item)

    @router.get("/{item_id}", response_model=out_schema)
    def get_item(
        display_id: str,
        item_id: int,
        user: Annotated[User, Depends(get_current_user)],
        db: Annotated[Session, Depends(get_db)],
    ) -> CodeAssetModel:
        problem = _get_problem_or_404(db, user, display_id)
        return out_schema.model_validate(
            _get_asset_or_404(db, problem, model, kind, item_id)
        )

    @router.patch("/{item_id}", response_model=out_schema)
    def update_item(
        display_id: str,
        item_id: int,
        payload: update_schema,
        user: Annotated[User, Depends(get_current_user)],
        db: Annotated[Session, Depends(get_db)],
    ) -> CodeAssetModel:
        problem = _get_problem_or_404(db, user, display_id)
        item = _get_asset_or_404(db, problem, model, kind, item_id)
        data = payload.model_dump(exclude_unset=True)
        if "language" in data:
            _ensure_language(data["language"])
        if kind == "solver" and data.get("standard", item.standard):
            _unset_other_standard(db, item.problem_id, item.id)
        for field, value in data.items():
            setattr(item, field, value)
        db.commit()
        return out_schema.model_validate(item)

    @router.delete("/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_item(
        display_id: str,
        item_id: int,
        user: Annotated[User, Depends(get_current_user)],
        db: Annotated[Session, Depends(get_db)],
    ) -> None:
        problem = _get_problem_or_404(db, user, display_id)
        item = _get_asset_or_404(db, problem, model, kind, item_id)
        db.delete(item)
        db.commit()
        if on_delete is not None:
            on_delete(item)

    return router


router = APIRouter()
router.include_router(
    _make_router(
        "generator",
        Generator,
        on_delete=_delete_generator_files,
        single_per_problem=True,
    )
)
router.include_router(
    _make_router(
        "validator",
        Validator,
        on_delete=_delete_validator_files,
        single_per_problem=True,
    )
)
router.include_router(_make_router("checker", Checker, single_per_problem=True))
router.include_router(
    _make_router(
        "solver",
        Solver,
        out_schema=SolverOut,
        page_schema=SolverPage,
        create_schema=SolverCreate,
        update_schema=SolverUpdate,
    )
)
