from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from distributary.api.security import get_current_user
from distributary.core.db import get_db
from distributary.core.models import Problem, User
from distributary.core.schemas import (
    ProblemCreate,
    ProblemOut,
    ProblemPage,
    ProblemUpdate,
)

router = APIRouter(prefix="/problems", tags=["problems"])


def _display_id_exists(db: Session, user: User, display_id: str) -> bool:
    return (
        db.scalar(
            select(Problem).where(
                Problem.user_id == user.id, Problem.display_id == display_id
            )
        )
        is not None
    )


def _get_problem_or_404(db: Session, user: User, display_id: str) -> Problem:
    problem = db.scalar(
        select(Problem).where(
            Problem.user_id == user.id, Problem.display_id == display_id
        )
    )
    if problem is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="problem not found")
    return problem


@router.post("", response_model=ProblemOut, status_code=status.HTTP_201_CREATED)
def create_problem(
    payload: ProblemCreate,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> Problem:
    if _display_id_exists(db, user, payload.display_id):
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="display_id already exists"
        )
    problem = Problem(user_id=user.id, **payload.model_dump())
    db.add(problem)
    db.commit()
    return problem


@router.get("", response_model=ProblemPage)
def list_problems(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> ProblemPage:
    condition = Problem.user_id == user.id
    total = db.scalar(select(func.count()).select_from(Problem).where(condition)) or 0
    items = db.scalars(
        select(Problem)
        .where(condition)
        .order_by(Problem.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return ProblemPage(items=items, total=total, page=page, page_size=page_size)


@router.get("/{display_id}", response_model=ProblemOut)
def get_problem(
    display_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> Problem:
    return _get_problem_or_404(db, user, display_id)


@router.patch("/{display_id}", response_model=ProblemOut)
def update_problem(
    display_id: str,
    payload: ProblemUpdate,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> Problem:
    problem = _get_problem_or_404(db, user, display_id)
    new_display_id = payload.display_id
    if (
        new_display_id is not None
        and new_display_id != display_id
        and _display_id_exists(db, user, new_display_id)
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="display_id already exists"
        )
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(problem, field, value)
    db.commit()
    return problem


@router.delete("/{display_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_problem(
    display_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> None:
    problem = _get_problem_or_404(db, user, display_id)
    db.delete(problem)
    db.commit()
