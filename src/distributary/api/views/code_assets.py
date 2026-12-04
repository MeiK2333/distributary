import logging
import shutil
from collections.abc import Callable
from typing import Annotated, Literal

from celery.exceptions import CeleryError
from fastapi import APIRouter, Depends, HTTPException, Query, status
from kombu.exceptions import OperationalError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from distributary.api.security import get_current_user
from distributary.core.config import settings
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
from distributary.worker.tasks import check_build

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


def _ensure_buildable(language: str, code: str) -> None:
    """入库前在沙盒里构建一次：构建失败 400（带编译器日志），队列 / 环境问题 503。

    构建走 Celery（`distributary.build.check`），API 只投递并同步等结果，不直接碰沙盒。
    """
    try:
        outcome = check_build.delay(language, code).get(
            timeout=settings.build_check_timeout_seconds
        )
    except OperationalError as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail="task queue unavailable"
        ) from exc
    except CeleryError as exc:
        # 等待超时 / 任务被撤销 / worker 丢失
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"build check unavailable: {exc}",
        ) from exc
    if outcome["status"] == "ok":
        return
    if outcome["status"] == "failed":
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail={"message": "build failed", "build_log": outcome["log"]},
        )
    raise HTTPException(
        status.HTTP_503_SERVICE_UNAVAILABLE,
        detail=f"build environment unavailable: {outcome['error']}",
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
        if kind == "solver" and data["standard"]:
            _unset_other_standard(db, problem.id, None)
        _ensure_buildable(data["language"], data["code"])
        item = model(**data, problem_id=problem.id)
        db.add(item)
        db.commit()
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
        language = data.get("language", item.language)
        code = data.get("code", item.code)
        # 只在代码或语言真的变了时才构建：行内改 standard、原样保存都不构建
        if (language, code) != (item.language, item.code):
            _ensure_buildable(language, code)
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
    _make_router("generator", Generator, on_delete=_delete_generator_files)
)
router.include_router(
    _make_router("validator", Validator, on_delete=_delete_validator_files)
)
router.include_router(_make_router("checker", Checker))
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
