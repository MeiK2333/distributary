import logging
import os
import shutil
import tempfile
from collections.abc import Sequence
from pathlib import Path

from river import (
    CgroupNotDelegatedError,
    ExecResult,
    ExecSetupError,
    KernelTooOldError,
    River,
    RiverError,
    RootfsError,
    UserNamespaceDeniedError,
)
from sqlalchemy import select
from sqlalchemy.orm import Session

from distributary.core.db import SessionLocal
from distributary.core.languages import LANGUAGES, Language
from distributary.core.models import Problem, Solver, SolverRun, Test
from distributary.core.schemas import SolverTestResult
from distributary.core.verdict import Verdict
from distributary.worker import checker
from distributary.worker.runner import BuildFailure, Limits, Program, build, run
from distributary.worker.sandbox import get_river, verdict_of

logger = logging.getLogger(__name__)

_ACTIVE = ("pending", "running")
_STDERR_KEEP_BYTES = 8 << 10
# 评测机故障：整轮中止并记 error，不自动重试（重试等于整轮重跑）
_FATAL = (
    CgroupNotDelegatedError,
    KernelTooOldError,
    UserNamespaceDeniedError,
    RootfsError,
    ExecSetupError,
)


def limits_for(time_limit_ms: int, memory_limit_kib: int) -> Limits:
    """Solver 运行阶段的限额：cpu = time_limit，wall = 3 × time_limit，stack = memory。"""
    memory_bytes = memory_limit_kib * 1024
    return Limits(
        wall_time_ms=time_limit_ms * 3,
        memory_bytes=memory_bytes,
        cpu_time_ms=time_limit_ms,
        stack_bytes=memory_bytes,
    )


def judge(result: ExecResult, language: Language) -> Verdict:
    """ExecResult -> Verdict。AC（exit 0）记 ACCEPTED；Java 的 OOME 映射为 MLE。"""
    verdict = verdict_of(result)
    if verdict is None:
        return Verdict.ACCEPTED
    if (
        verdict is Verdict.RUNTIME_ERROR
        and language.key == "java"
        and b"java.lang.OutOfMemoryError" in (result.stderr or b"")
    ):
        return Verdict.MEMORY_LIMIT_EXCEEDED
    return verdict


def run_ok(expected: str, matched: Sequence[bool]) -> bool:
    """expected == ACCEPTED 须全部 matched，其余至少一个 matched。"""
    if expected == Verdict.ACCEPTED.value:
        return all(matched)
    return any(matched)


def execute_run(run_id: int) -> None:
    with SessionLocal() as db:
        run_row = db.get(SolverRun, run_id)
        if run_row is None or run_row.status not in _ACTIVE:
            # acks_late 重投的幂等：已结束的 run 不再重跑
            return
        try:
            _execute(db, run_row)
        except _FATAL as exc:
            _abort(db, run_id, str(exc))
        except Exception as exc:  # noqa: BLE001 - 兜底：置 error，避免前端一直轮询到过期
            logger.exception("solver run %s failed", run_id)
            db.rollback()
            _abort(db, run_id, f"{type(exc).__name__}: {exc}")


def _is_active(db: Session, run_id: int) -> bool:
    """run 是否仍在活动；被过期清扫（error）或删除后返回 False。"""
    status = db.scalar(select(SolverRun.status).where(SolverRun.id == run_id))
    return status in _ACTIVE


def _abort(db: Session, run_id: int, message: str) -> None:
    row = db.get(SolverRun, run_id)
    if row is None or row.status not in _ACTIVE:
        return
    row.status = "error"
    row.error = message
    db.commit()


def _execute(db: Session, run_row: SolverRun) -> None:
    run_id = run_row.id
    solver = db.get(Solver, run_row.solver_id)
    problem = db.get(Problem, run_row.problem_id)
    if solver is None or problem is None:
        _abort(db, run_id, "solver 或题目已不存在")
        return
    language = LANGUAGES.get(solver.language)
    if language is None:
        _abort(db, run_id, f"语言未注册：{solver.language}")
        return
    tests = db.scalars(
        select(Test).where(Test.problem_id == problem.id).order_by(Test.id)
    ).all()
    if not tests:
        _abort(db, run_id, "题目没有测试")
        return

    # 从头跑：清掉上一轮（acks_late 重投）的残留
    run_row.status = "running"
    run_row.ok = None
    run_row.error = ""
    run_row.build_status = None
    run_row.build_log = ""
    run_row.build_time_ms = 0
    run_row.build_memory_bytes = 0
    run_row.results = []
    db.commit()

    # rootfs 缺失时抛 FileNotFoundError，由 execute_run 兜底为 error
    river = get_river(language.key)
    outcome = build(river, language, solver.code)
    if isinstance(outcome, BuildFailure):
        run_row.build_status = outcome.status.value
        run_row.build_log = outcome.log
        run_row.build_time_ms = outcome.cpu_time_ms
        run_row.build_memory_bytes = outcome.memory_bytes
        run_row.status = "done"
        run_row.ok = False
        db.commit()
        return

    program = outcome
    limits = limits_for(problem.time_limit, problem.memory_limit)
    results: list[SolverTestResult] = []
    try:
        for test in tests:
            item = _run_test(
                db, run_row, solver, problem, language, river, program, test, limits
            )
            if item is None:
                return
            results.append(item)
            # JSON 列要整体重新赋值才会落库
            run_row.results = [r.model_dump(mode="json") for r in results]
            db.commit()
    finally:
        shutil.rmtree(program.dir, ignore_errors=True)

    if not _is_active(db, run_id):
        return
    run_row.ok = run_ok(solver.expected, [r.matched for r in results])
    run_row.status = "done"
    db.commit()


def _run_test(
    db: Session,
    run_row: SolverRun,
    solver: Solver,
    problem: Problem,
    language: Language,
    river: River,
    program: Program,
    test: Test,
    limits: Limits,
) -> SolverTestResult | None:
    """跑一个测试点并判定。run 已失效（被过期清扫 / 删除）时返回 None。"""
    in_path = Path(test.in_path)
    if not in_path.is_file():
        return _result(
            test, solver, Verdict.SYSTEM_ERROR, message=f"输入文件缺失：{in_path}"
        )
    try:
        result = run(river, program, in_path, limits=limits)
    except _FATAL:
        raise
    except RiverError as exc:
        return _result(test, solver, Verdict.SYSTEM_ERROR, message=str(exc))
    if not _is_active(db, run_row.id):
        return None
    try:
        return _evaluate(run_row, solver, problem, language, test, result)
    except OSError as exc:
        return _result(
            test, solver, Verdict.SYSTEM_ERROR, result=result, message=str(exc)
        )


def _evaluate(
    run_row: SolverRun,
    solver: Solver,
    problem: Problem,
    language: Language,
    test: Test,
    result: ExecResult,
) -> SolverTestResult:
    verdict = judge(result, language)
    if verdict is not Verdict.ACCEPTED:
        return _result(test, solver, verdict, result=result)

    ans_path = Path(test.ans_path)
    try:
        ans = ans_path.read_bytes()
    except FileNotFoundError:
        ans = None
    stdout = result.stdout or b""

    compared = False
    answer_updated = False
    # special 模式的标程、显式覆盖的标程不做比对：标程的职责是生成答案
    skip_compare = solver.standard and (
        problem.mode == "special" or run_row.overwrite_answers
    )
    if ans and not skip_compare:
        compared = True
        if checker.compare(stdout, ans):
            # 只有标程确认过的答案才置 verified
            if solver.standard:
                test.verified = True
        else:
            verdict = Verdict.WRONG_ANSWER
    elif solver.standard and (not ans or run_row.overwrite_answers):
        # 默认只回写「不存在或为空」的 .ans，非空答案要覆盖必须显式请求
        _write_answer(ans_path, stdout)
        test.ans_size = len(stdout)
        test.verified = True
        answer_updated = True

    return _result(
        test,
        solver,
        verdict,
        result=result,
        compared=compared,
        answer_updated=answer_updated,
    )


def _write_answer(path: Path, data: bytes) -> None:
    """先写同目录临时文件再 os.replace，避免读到半截答案；权限沿用原文件。"""
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".ans-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _result(
    test: Test,
    solver: Solver,
    verdict: Verdict,
    *,
    result: ExecResult | None = None,
    compared: bool = False,
    answer_updated: bool = False,
    message: str = "",
) -> SolverTestResult:
    return SolverTestResult(
        test_id=test.id,
        name=test.name,
        verdict=verdict,
        matched=verdict == solver.expected,
        compared=compared,
        time_ms=result.wall_time_used_ms if result else 0,
        cpu_time_ms=result.cpu_time_used_ms if result else 0,
        memory_bytes=result.memory_used_bytes if result else 0,
        exit_code=result.exit_code if result else None,
        signal=result.signal if result else None,
        message=message or (result.error or "" if result else ""),
        stderr=(result.stderr or b"")[:_STDERR_KEEP_BYTES].decode(
            "utf-8", errors="replace"
        )
        if result
        else "",
        answer_updated=answer_updated,
    )
