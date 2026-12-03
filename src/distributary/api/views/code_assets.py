from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from distributary.api.security import get_current_user
from distributary.core.db import get_db
from distributary.core.models import (
    Checker,
    Generator,
    Problem,
    Solver,
    User,
    Validator,
)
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


def _ensure_standard_solver(standard: bool, expected: str) -> None:
    """只有期望结果为 ACCEPTED 的 solver 才能标记为标程。"""
    if standard and expected != "ACCEPTED":
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail="only a solver with expected ACCEPTED can be standard",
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


def _make_router(
    kind: Kind,
    model: type[CodeAssetModel],
    *,
    out_schema: type = CodeAssetOut,
    page_schema: type = CodeAssetPage,
    create_schema: type = CodeAssetCreate,
    update_schema: type = CodeAssetUpdate,
) -> APIRouter:
    prefix = f"/problems/{{display_id}}/{kind}"
    router = APIRouter(prefix=prefix, tags=[kind])

    def _get_problem_or_404(db: Session, user: User, display_id: str) -> Problem:
        problem = db.scalar(
            select(Problem).where(
                Problem.user_id == user.id, Problem.display_id == display_id
            )
        )
        if problem is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="problem not found")
        return problem

    def _get_or_404(
        db: Session, user: User, display_id: str, item_id: int
    ) -> CodeAssetModel:
        problem = _get_problem_or_404(db, user, display_id)
        item = db.scalar(
            select(model).where(model.problem_id == problem.id, model.id == item_id)
        )
        if item is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"{kind} not found")
        return item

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
        return page_schema(items=items, total=total, page=page, page_size=page_size)

    @router.post("", response_model=out_schema, status_code=status.HTTP_201_CREATED)
    def create_item(
        display_id: str,
        payload: create_schema,
        user: Annotated[User, Depends(get_current_user)],
        db: Annotated[Session, Depends(get_db)],
    ) -> CodeAssetModel:
        problem = _get_problem_or_404(db, user, display_id)
        data = payload.model_dump()
        if kind == "solver":
            _ensure_standard_solver(data["standard"], data["expected"])
            if data["standard"]:
                _unset_other_standard(db, problem.id, None)
        item = model(**data, problem_id=problem.id)
        db.add(item)
        db.commit()
        return item

    @router.get("/{item_id}", response_model=out_schema)
    def get_item(
        display_id: str,
        item_id: int,
        user: Annotated[User, Depends(get_current_user)],
        db: Annotated[Session, Depends(get_db)],
    ) -> CodeAssetModel:
        return _get_or_404(db, user, display_id, item_id)

    @router.patch("/{item_id}", response_model=out_schema)
    def update_item(
        display_id: str,
        item_id: int,
        payload: update_schema,
        user: Annotated[User, Depends(get_current_user)],
        db: Annotated[Session, Depends(get_db)],
    ) -> CodeAssetModel:
        item = _get_or_404(db, user, display_id, item_id)
        data = payload.model_dump(exclude_unset=True)
        if kind == "solver":
            _ensure_standard_solver(
                data.get("standard", item.standard), data.get("expected", item.expected)
            )
            if data.get("standard", item.standard):
                _unset_other_standard(db, item.problem_id, item.id)
        for field, value in data.items():
            setattr(item, field, value)
        db.commit()
        return item

    @router.delete("/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_item(
        display_id: str,
        item_id: int,
        user: Annotated[User, Depends(get_current_user)],
        db: Annotated[Session, Depends(get_db)],
    ) -> None:
        item = _get_or_404(db, user, display_id, item_id)
        db.delete(item)
        db.commit()

    return router


router = APIRouter()
router.include_router(_make_router("generator", Generator))
router.include_router(_make_router("validator", Validator))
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
