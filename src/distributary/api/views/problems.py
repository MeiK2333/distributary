from pathlib import Path
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from distributary.api.security import get_current_user
from distributary.core.config import settings
from distributary.core.db import get_db
from distributary.core.models import Problem, SolverRun, Test, User
from distributary.core.schemas import (
    ProblemCreate,
    ProblemOut,
    ProblemPage,
    ProblemUpdate,
    SampleOut,
    TestContentOut,
    TestCreate,
    TestOut,
    TestPage,
    TestUpdate,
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


@router.get("/{display_id}/tests", response_model=TestPage)
def list_tests(
    display_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> TestPage:
    problem = _get_problem_or_404(db, user, display_id)
    condition = Test.problem_id == problem.id
    total = db.scalar(select(func.count()).select_from(Test).where(condition)) or 0
    items = db.scalars(
        select(Test)
        .where(condition)
        .order_by(Test.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return TestPage(items=items, total=total, page=page, page_size=page_size)


def _get_test_or_404(db: Session, user: User, display_id: str, test_id: int) -> Test:
    problem = _get_problem_or_404(db, user, display_id)
    test = db.scalar(
        select(Test).where(Test.problem_id == problem.id, Test.id == test_id)
    )
    if test is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="test not found")
    return test


def _read_test_file(path: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


@router.get("/{display_id}/samples", response_model=list[SampleOut])
def list_samples(
    display_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> list[SampleOut]:
    problem = _get_problem_or_404(db, user, display_id)
    samples = db.scalars(
        select(Test)
        .where(Test.problem_id == problem.id, Test.sample.is_(True))
        .order_by(Test.id)
    ).all()
    return [
        SampleOut(
            id=test.id,
            name=test.name,
            input=_read_test_file(test.in_path),
            output=_read_test_file(test.ans_path),
        )
        for test in samples
    ]


@router.patch("/{display_id}/tests/{test_id}", response_model=TestOut)
def update_test(
    display_id: str,
    test_id: int,
    payload: TestUpdate,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> Test:
    test = _get_test_or_404(db, user, display_id, test_id)
    fields = payload.model_dump(exclude_unset=True)
    # input / output 存文件而非数据库列，先落盘并同步大小
    data = fields.pop("input", None)
    if data is not None:
        in_path = Path(test.in_path).expanduser()
        in_path.write_text(data, encoding="utf-8")
        test.in_size = in_path.stat().st_size
        # 手动改过数据后标程的确认不再有效
        test.verified = False
    data = fields.pop("output", None)
    if data is not None:
        ans_path = Path(test.ans_path).expanduser()
        ans_path.write_text(data, encoding="utf-8")
        test.ans_size = ans_path.stat().st_size
        test.verified = False
    for field, value in fields.items():
        setattr(test, field, value)
    db.commit()
    return test


@router.post(
    "/{display_id}/tests", response_model=TestOut, status_code=status.HTTP_201_CREATED
)
def create_test(
    display_id: str,
    payload: TestCreate,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> Test:
    problem = _get_problem_or_404(db, user, display_id)
    base = Path(settings.testdata_dir).expanduser() / str(problem.id)
    base.mkdir(parents=True, exist_ok=True)
    stem = uuid4().hex
    in_path = base / f"{stem}.in"
    ans_path = base / f"{stem}.ans"
    in_path.write_text(payload.input, encoding="utf-8")
    ans_path.write_text(payload.output, encoding="utf-8")
    test = Test(
        name=payload.name,
        in_path=str(in_path),
        ans_path=str(ans_path),
        in_size=in_path.stat().st_size,
        ans_size=ans_path.stat().st_size,
        problem_id=problem.id,
    )
    db.add(test)
    db.commit()
    return test


@router.get("/{display_id}/tests/{test_id}/content", response_model=TestContentOut)
def get_test_content(
    display_id: str,
    test_id: int,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> TestContentOut:
    test = _get_test_or_404(db, user, display_id, test_id)
    return TestContentOut(
        input=_read_test_file(test.in_path),
        output=_read_test_file(test.ans_path),
    )


@router.delete("/{display_id}/tests/{test_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_test(
    display_id: str,
    test_id: int,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> None:
    test = _get_test_or_404(db, user, display_id, test_id)
    db.delete(test)
    db.commit()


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
    # 项目 SQLite 的 foreign_keys = 0，ondelete 不生效，显式删除执行记录
    db.execute(delete(SolverRun).where(SolverRun.problem_id == problem.id))
    db.delete(problem)
    db.commit()
