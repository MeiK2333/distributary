"""题目相关路由（骨架示例，后续按此风格拆分更多资源）。"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from distributary.core.db import get_db
from distributary.core.models import Problem
from distributary.core.schemas import ProblemCreate, ProblemOut, ProblemUpdate

router = APIRouter(prefix="/problems", tags=["problems"])


def _get_problem_or_404(db: Session, display_id: str) -> Problem:
    problem = db.scalar(select(Problem).where(Problem.display_id == display_id))
    if problem is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="problem not found")
    return problem


@router.post("", response_model=ProblemOut, status_code=status.HTTP_201_CREATED)
def create_problem(
    payload: ProblemCreate, db: Annotated[Session, Depends(get_db)]
) -> Problem:
    problem = Problem(**payload.model_dump())
    db.add(problem)
    db.commit()
    return problem


@router.get("", response_model=list[ProblemOut])
def list_problems(db: Annotated[Session, Depends(get_db)]) -> list[Problem]:
    return list(db.scalars(select(Problem).order_by(Problem.id)).all())


@router.get("/{display_id}", response_model=ProblemOut)
def get_problem(display_id: str, db: Annotated[Session, Depends(get_db)]) -> Problem:
    return _get_problem_or_404(db, display_id)


@router.patch("/{display_id}", response_model=ProblemOut)
def update_problem(
    display_id: str,
    payload: ProblemUpdate,
    db: Annotated[Session, Depends(get_db)],
) -> Problem:
    problem = _get_problem_or_404(db, display_id)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(problem, field, value)
    db.commit()
    return problem


@router.delete("/{display_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_problem(display_id: str, db: Annotated[Session, Depends(get_db)]) -> None:
    problem = _get_problem_or_404(db, display_id)
    db.delete(problem)
    db.commit()
