import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from kombu.exceptions import OperationalError
from sqlalchemy import select
from sqlalchemy.orm import Session

from distributary.api.security import get_current_user
from distributary.core.db import get_db
from distributary.core.models import Checker, Problem, Solver, Test, User, Validator
from distributary.core.schemas import TestExecuteOut
from distributary.worker.tasks import execute_test

router = APIRouter(
    prefix="/problems/{display_id}/tests/{test_id}/execute", tags=["tests"]
)


@router.post("", response_model=TestExecuteOut, status_code=status.HTTP_202_ACCEPTED)
def start_execute(
    display_id: str,
    test_id: int,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> TestExecuteOut:
    """提交一次测试点执行：只做前置校验并投递任务，结果由 worker 回写 tests 表字段。"""
    problem = db.scalar(
        select(Problem).where(
            Problem.user_id == user.id, Problem.display_id == display_id
        )
    )
    if problem is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="problem not found")
    test = db.scalar(
        select(Test).where(Test.problem_id == problem.id, Test.id == test_id)
    )
    if test is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="test not found")

    validator = db.scalar(select(Validator).where(Validator.problem_id == problem.id))
    solver = db.scalar(
        select(Solver).where(Solver.problem_id == problem.id, Solver.standard.is_(True))
    )
    checker = db.scalar(select(Checker).where(Checker.problem_id == problem.id))
    if validator is None or not validator.compiled:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="no compiled validator")
    if solver is None or not solver.compiled:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail="no compiled standard solver"
        )
    if problem.mode == "special" and (checker is None or not checker.compiled):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="no compiled checker")

    # 重置该行的执行状态：NULL = 未执行，前端据此 + 短路语义判断流程结束
    test.validated = None
    test.validator_id = None
    test.solved = None
    test.solver_id = None
    test.checked = None
    test.checker_id = None
    db.commit()

    task_id = uuid.uuid4().hex
    try:
        execute_test.apply_async(args=[test.id], task_id=task_id)
    except OperationalError as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail="task queue unavailable"
        ) from exc
    return TestExecuteOut(task_id=task_id)
