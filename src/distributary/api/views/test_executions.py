import json
import shutil
import time
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from kombu.exceptions import OperationalError
from loguru import logger
from sqlalchemy import select
from sqlalchemy.orm import Session

from distributary.api.security import get_current_user
from distributary.core.config import settings
from distributary.core.db import get_db
from distributary.core.models import Checker, Problem, Solver, Test, User, Validator
from distributary.core.paths import RUN_ID_PATTERN, testexec_dir, testexec_run_dir
from distributary.core.schemas import (
    TestBatchRunOut,
    TestExecuteAllOut,
    TestExecuteOut,
)
from distributary.worker.tasks import execute_all_tests, execute_test

router = APIRouter(
    prefix="/problems/{display_id}/tests/{test_id}/execute", tags=["tests"]
)
batch_router = APIRouter(
    prefix="/problems/{display_id}/tests/execute-all", tags=["tests"]
)

_RESULT_NAME = "status.json"


def _get_problem_or_404(db: Session, user: User, display_id: str) -> Problem:
    problem = db.scalar(
        select(Problem).where(
            Problem.user_id == user.id, Problem.display_id == display_id
        )
    )
    if problem is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="problem not found")
    return problem


def _ensure_executable(
    db: Session, problem: Problem
) -> tuple[Validator | None, Solver, Checker | None]:
    """单点 / 批量执行共用的前置条件：validator 可缺（缺了跳过校验阶段），
    配置了就必须已编译；标程 solver（SPJ 另加 checker）必须已编译。"""
    validator = db.scalar(select(Validator).where(Validator.problem_id == problem.id))
    solver = db.scalar(
        select(Solver).where(Solver.problem_id == problem.id, Solver.standard.is_(True))
    )
    checker = db.scalar(select(Checker).where(Checker.problem_id == problem.id))
    if validator is not None and not validator.compiled:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail="validator not compiled"
        )
    if solver is None or not solver.compiled:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail="no compiled standard solver"
        )
    if problem.mode == "special" and (checker is None or not checker.compiled):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="no compiled checker")
    return validator, solver, checker


def _reset_execution(test: Test) -> None:
    """重置该行的执行状态：NULL = 未执行，前端据此 + 短路语义判断流程结束。

    阶段诊断输出一并清空（空串 = 未执行）；generator 阶段的输出不动，
    重跑执行不会重新生成输入，生成时的诊断仍然有效。
    """
    test.validated = None
    test.validator_id = None
    test.validator_stdout = ""
    test.validator_stderr = ""
    test.solved = None
    test.solver_id = None
    test.solver_stdout = ""
    test.solver_stderr = ""
    test.checked = None
    test.checker_id = None
    test.checker_stdout = ""
    test.checker_stderr = ""


@router.post("", response_model=TestExecuteOut, status_code=status.HTTP_202_ACCEPTED)
def start_execute(
    display_id: str,
    test_id: int,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> TestExecuteOut:
    """提交一次测试点执行：只做前置校验并投递任务，结果由 worker 回写 tests 表字段。"""
    problem = _get_problem_or_404(db, user, display_id)
    test = db.scalar(
        select(Test).where(Test.problem_id == problem.id, Test.id == test_id)
    )
    if test is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="test not found")
    _ensure_executable(db, problem)

    _reset_execution(test)
    db.commit()

    task_id = uuid.uuid4().hex
    try:
        execute_test.apply_async(args=[test.id], task_id=task_id)
    except OperationalError as exc:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail="task queue unavailable"
        ) from exc
    return TestExecuteOut(task_id=task_id)


@batch_router.post(
    "", response_model=TestExecuteAllOut, status_code=status.HTTP_202_ACCEPTED
)
def start_execute_all(
    display_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> TestExecuteAllOut:
    """批量执行该题全部测试点：重置所有行后投一个串行分阶段任务，前端订阅批量 SSE。

    test_ids 是提交时刻的快照（按 id 升序）；投递失败（503）时已重置的行保持 NULL
    （= 未执行，不算错误结论），已投出去的消息照常执行，这个不一致窗口是安全的。
    """
    problem = _get_problem_or_404(db, user, display_id)
    _ensure_executable(db, problem)
    tests = list(
        db.scalars(
            select(Test).where(Test.problem_id == problem.id).order_by(Test.id)
        ).all()
    )
    if not tests:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="no tests to execute")

    for test in tests:
        _reset_execution(test)
    db.commit()
    test_ids = [test.id for test in tests]

    _sweep_expired(problem.id)
    run_id = uuid.uuid4().hex
    directory = testexec_run_dir(problem.id, run_id)
    directory.mkdir(parents=True, exist_ok=True)
    try:
        execute_all_tests.apply_async(args=[problem.id, test_ids], task_id=run_id)
    except OperationalError as exc:
        shutil.rmtree(directory, ignore_errors=True)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail="task queue unavailable"
        ) from exc
    return TestExecuteAllOut(run_id=run_id, test_ids=test_ids)


@batch_router.get("/{run_id}", response_model=TestBatchRunOut)
def get_execute_all(
    display_id: str,
    run_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> TestBatchRunOut:
    """读一次批量执行的批次终态；status.json 还没写出来时 status 为 incomplete。"""
    problem = _get_problem_or_404(db, user, display_id)
    if (
        not RUN_ID_PATTERN.fullmatch(run_id)
        or not testexec_run_dir(problem.id, run_id).is_dir()
    ):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="run not found")
    try:
        result = json.loads(
            (testexec_run_dir(problem.id, run_id) / _RESULT_NAME).read_text(
                encoding="utf-8"
            )
        )
    except FileNotFoundError:
        result = None
    if result is None:
        return TestBatchRunOut(run_id=run_id, status="incomplete")
    return TestBatchRunOut(
        run_id=run_id,
        status=result["status"],
        error=result.get("error", ""),
        finished_at=result.get("finished_at"),
    )


def _sweep_expired(problem_id: int) -> None:
    """清掉该题目下超过保留期的批量执行目录；失败只记日志。"""
    base = testexec_dir(problem_id)
    cutoff = time.time() - settings.testexec_run_keep_seconds
    try:
        entries = list(base.iterdir())
    except FileNotFoundError:
        return
    except OSError as exc:
        logger.warning(f"扫描 {base} 的批量执行结果失败：{exc}")
        return
    for entry in entries:
        try:
            if entry.is_dir() and entry.stat().st_mtime < cutoff:
                shutil.rmtree(entry)
        except OSError as exc:
            logger.warning(f"清理过期的批量执行结果 {entry} 失败：{exc}")
