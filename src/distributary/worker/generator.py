import logging
import shlex
import shutil
from pathlib import Path
from uuid import uuid4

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

from distributary.core.config import settings
from distributary.core.db import SessionLocal
from distributary.core.languages import LANGUAGES, Language
from distributary.core.models import Generator, GeneratorRun, Problem, Test
from distributary.core.schemas import GeneratorCaseResult
from distributary.core.verdict import Verdict
from distributary.worker.runner import BuildFailure, Limits, Program, build, judge, run
from distributary.worker.sandbox import get_river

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


def limits_for() -> Limits:
    """Generator 运行阶段的限额：与题目时限解耦，cpu = wall = 配置值，stack = memory。"""
    memory_bytes = settings.generator_memory_limit_kib * 1024
    return Limits(
        wall_time_ms=settings.generator_time_limit_ms,
        cpu_time_ms=settings.generator_time_limit_ms,
        memory_bytes=memory_bytes,
        stack_bytes=memory_bytes,
    )


def argv_for(case: dict) -> list[str]:
    """命令行 = 用户参数 + 末位 seed；同一 (args, seed) 永远得到同一条 argv。"""
    return [*shlex.split(case["args"]), str(case["seed"])]


def execute_run(run_id: int) -> None:
    with SessionLocal() as db:
        run_row = db.get(GeneratorRun, run_id)
        if run_row is None or run_row.status not in _ACTIVE:
            # acks_late 重投的幂等：已结束的 run 不再重跑
            return
        try:
            _execute(db, run_row)
        except _FATAL as exc:
            _abort(db, run_id, str(exc))
        except Exception as exc:  # 兜底：置 error，避免前端一直轮询到过期
            logger.exception("generator run %s failed", run_id)
            db.rollback()
            _abort(db, run_id, f"{type(exc).__name__}: {exc}")


def _is_active(db: Session, run_id: int) -> bool:
    """run 是否仍在活动；被过期清扫（error）或删除后返回 False。"""
    status = db.scalar(select(GeneratorRun.status).where(GeneratorRun.id == run_id))
    return status in _ACTIVE


def _abort(db: Session, run_id: int, message: str) -> None:
    row = db.get(GeneratorRun, run_id)
    if row is None or row.status not in _ACTIVE:
        return
    row.status = "error"
    row.error = message
    db.commit()


def _execute(db: Session, run_row: GeneratorRun) -> None:
    run_id = run_row.id
    generator = db.get(Generator, run_row.generator_id)
    problem = db.get(Problem, run_row.problem_id)
    if generator is None or problem is None:
        _abort(db, run_id, "generator 或题目已不存在")
        return
    language = LANGUAGES.get(generator.language)
    if language is None:
        _abort(db, run_id, f"语言未注册：{generator.language}")
        return

    # 从头跑：删掉上一轮（acks_late 重投）已生成的测试点，清掉残留
    stale = [
        db.get(Test, item["test_id"]) for item in run_row.results if item.get("test_id")
    ]
    stale = [test for test in stale if test is not None]
    for test in stale:
        db.delete(test)
    run_row.status = "running"
    run_row.ok = None
    run_row.error = ""
    run_row.build_status = None
    run_row.build_log = ""
    run_row.build_time_ms = 0
    run_row.build_memory_bytes = 0
    run_row.results = []
    db.commit()
    # 库行已提交，文件清理失败只记日志
    for test in stale:
        _unlink_test_files(test)

    # rootfs 缺失时抛 FileNotFoundError，由 execute_run 兜底为 error
    river = get_river(language.key)
    outcome = build(river, language, generator.code)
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
    limits = limits_for()
    results: list[GeneratorCaseResult] = []
    try:
        for index, case in enumerate(run_row.cases):
            item = _run_case(
                db, run_row, problem, language, river, program, index, case, limits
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
    run_row.ok = bool(results) and all(r.verdict is Verdict.ACCEPTED for r in results)
    run_row.status = "done"
    db.commit()


def _unlink_test_files(test: Test) -> None:
    for path in (test.in_path, test.ans_path):
        try:
            Path(path).unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("清理测试点 %s 的文件失败：%s", test.id, exc)


def _run_case(
    db: Session,
    run_row: GeneratorRun,
    problem: Problem,
    language: Language,
    river: River,
    program: Program,
    index: int,
    case: dict,
    limits: Limits,
) -> GeneratorCaseResult | None:
    """跑一个 case，成功则落测试点。run 已失效（被过期清扫 / 删除）时返回 None。"""
    try:
        result = run(river, program, None, limits=limits, args=argv_for(case))
    except _FATAL:
        raise
    except RiverError as exc:
        return _result(index, case, Verdict.SYSTEM_ERROR, message=str(exc))
    if not _is_active(db, run_row.id):
        return None
    verdict = judge(result, language)
    if verdict is not Verdict.ACCEPTED:
        return _result(index, case, verdict, result=result)
    try:
        test = _create_test(db, problem, case["seed"], result.stdout or b"")
    except OSError as exc:
        return _result(
            index, case, Verdict.SYSTEM_ERROR, result=result, message=str(exc)
        )
    return _result(
        index, case, verdict, result=result, test_id=test.id, in_size=test.in_size
    )


def _create_test(db: Session, problem: Problem, seed: int, data: bytes) -> Test:
    """generator 的 stdout 落成测试点：只写 .in，.ans 留空、verified 保持 False。"""
    base = Path(settings.testdata_dir).expanduser() / str(problem.id)
    base.mkdir(parents=True, exist_ok=True)
    stem = uuid4().hex
    in_path = base / f"{stem}.in"
    ans_path = base / f"{stem}.ans"
    in_path.write_bytes(data)
    ans_path.write_bytes(b"")
    test = Test(
        name=f"gen-{seed}",
        in_path=str(in_path),
        ans_path=str(ans_path),
        in_size=len(data),
        problem_id=problem.id,
        source="generator",
    )
    db.add(test)
    db.flush()
    return test


def _result(
    index: int,
    case: dict,
    verdict: Verdict,
    *,
    result: ExecResult | None = None,
    test_id: int | None = None,
    in_size: int = 0,
    message: str = "",
) -> GeneratorCaseResult:
    return GeneratorCaseResult(
        index=index,
        args=case["args"],
        seed=case["seed"],
        verdict=verdict,
        test_id=test_id,
        in_size=in_size,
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
    )
