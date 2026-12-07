import json
import os
from datetime import UTC, datetime
from pathlib import Path

from celery.exceptions import Ignore
from loguru import logger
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
from sqlalchemy import select, update

from distributary.core import events
from distributary.core.config import settings
from distributary.core.db import SessionLocal
from distributary.core.languages import LANGUAGES, Language
from distributary.core.models import Test, Validator
from distributary.core.paths import validator_run_dir
from distributary.core.verdict import Verdict
from distributary.worker.artifact_cache import get_or_build, release
from distributary.worker.runner import (
    BuildFailure,
    Limits,
    Program,
    judge,
    keep_output,
    run,
)
from distributary.worker.sandbox import get_river

_RESULT_NAME = "result.json"
_LOCK_NAME = ".lock"
# validator 不该有输出：stdout 给 1 MiB 上限，超限即 OLE
_STDOUT_LIMIT_BYTES = 1 << 20
# testlib 的 validator 用这些退出码表示「输入不合法」：_wa / _pe / _fail / 提前 EOF
_INVALID_EXIT_CODES = frozenset({1, 2, 3, 8})
# 评测机级别的故障：整轮中止，不逐个重试
_FATAL = (
    CgroupNotDelegatedError,
    KernelTooOldError,
    UserNamespaceDeniedError,
    RootfsError,
    ExecSetupError,
)


def limits_for() -> Limits:
    """Validator 运行阶段的限额：与题目限额解耦，cpu = wall = 配置值，stack = memory。

    失败原因在 stderr（testlib 把「哪里不合法」打在那里），按 runner 默认 8 MiB 收、只留前 8 KiB。
    """
    memory_bytes = settings.validator_memory_limit_kib * 1024
    return Limits(
        wall_time_ms=settings.validator_time_limit_ms,
        cpu_time_ms=settings.validator_time_limit_ms,
        memory_bytes=memory_bytes,
        stack_bytes=memory_bytes,
        stdout_bytes=_STDOUT_LIMIT_BYTES,
    )


def execute(run_id: str, validator_id: int, test_ids: list[int]) -> None:
    """校验一批测试点：逐个把 .in 喂给 validator 的 stdin，收尾写 result.json。

    result.json 出现即表示完成，API 轮询它拿结果；任务本身不写 result backend。
    """
    with SessionLocal() as db:
        validator = db.get(Validator, validator_id)
        if validator is None:
            logger.info(f"validator {validator_id} 已删除，run {run_id} 跳过")
            return
        problem_id, language, code = (
            validator.problem_id,
            validator.language,
            validator.code,
        )
        # 只取该题目下的测试点；提交后被删掉的 id 不在 dict 里
        tests = {
            row.id: (row.name, row.in_path)
            for row in db.scalars(
                select(Test).where(Test.problem_id == problem_id, Test.id.in_(test_ids))
            ).all()
        }
    directory = validator_run_dir(problem_id, validator_id, run_id)
    if not directory.is_dir():
        # 提交后、开始前被删掉了（API 不会为它建目录，也就不该再校验）
        logger.info(f"run 目录 {directory} 已不存在，run {run_id} 跳过")
        return
    if not _claim(directory):
        # acks_late 重投 / 已有执行者：不写任何东西
        raise Ignore()
    try:
        result = _validate(run_id, language, code, test_ids, tests)
    except Exception as exc:  # 兜底：API 在等 result.json，不能让它干等超时
        logger.exception(f"validator run {run_id} 失败")
        result = _blank("error", f"{type(exc).__name__}: {exc}")
        _write_result(directory, result)
        events.publish("validator_run", run_id, "done", result)
        raise
    _write_result(directory, result)
    events.publish("validator_run", run_id, "done", result)


def _claim(directory: Path) -> bool:
    """用 O_EXCL 建 .lock 抢占；已存在说明是重投或已有执行者。

    锁不删：原 worker 崩溃后，重投的副本不会接手，run 停在未完成状态。
    """
    try:
        os.close(os.open(directory / _LOCK_NAME, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
    except FileExistsError:
        return False
    return True


def _validate(
    run_id: str,
    language: str,
    code: str,
    test_ids: list[int],
    tests: dict[int, tuple[str, str]],
) -> dict:
    spec = LANGUAGES.get(language)
    if spec is None:
        return _blank("error", f"语言未注册：{language}")
    try:
        river = get_river(spec.key)
        program = get_or_build(river, spec, code)
    except (RiverError, OSError) as exc:
        return _blank("error", f"{type(exc).__name__}: {exc}")
    if isinstance(program, BuildFailure):
        result = _blank("failed")
        result["build"] = {
            "status": program.status.value,
            "log": program.log,
            "time_ms": program.cpu_time_ms,
            "memory_bytes": program.memory_bytes,
        }
        return result

    events.publish("validator_run", run_id, "progress", {"stage": "build"})
    result = _blank()
    limits = limits_for()
    try:
        # 按提交时的顺序逐个校验，结果行与弹窗里的列表一一对应
        for test_id in test_ids:
            case = _run_case(river, program, spec, test_id, tests.get(test_id), limits)
            result["cases"].append(case)
            # 逐点实时进度：index / total 与提交顺序一致，case 是完整结果行
            events.publish(
                "validator_run",
                run_id,
                "progress",
                {"index": len(result["cases"]), "total": len(test_ids), "case": case},
            )
    except (RiverError, OSError) as exc:
        # 整轮级别的环境问题（评测机故障、磁盘写满等）：已完成的测试点保留
        result["status"] = "error"
        result["error"] = f"{type(exc).__name__}: {exc}"
        return result
    finally:
        # 产物归还缓存（目录留给后续执行复用），不再由调用方删除
        release(program)
    if any(case["verdict"] != Verdict.ACCEPTED.value for case in result["cases"]):
        result["status"] = "failed"
    return result


def _run_case(
    river: River,
    program: Program,
    spec: Language,
    test_id: int,
    test: tuple[str, str] | None,
    limits: Limits,
) -> dict:
    """校验一个测试点：返回结果行。test 是 (name, in_path)，测试点已删除时为 None。"""
    row = {
        "test_id": test_id,
        "name": test[0] if test else "",
        "verdict": None,
        "time_ms": 0,
        "cpu_time_ms": 0,
        "memory_bytes": 0,
        "exit_code": None,
        "signal": None,
        "message": "",
        "stderr": "",
    }
    if test is None:
        # 提交后、开始前被删掉了：没有可校验的输入，不产生判定
        row["message"] = "测试点已删除"
        return row
    try:
        # 输入按宿主路径 copy_in 后走 stdin，不传 argv（testlib 的 validator 只认 stdin）
        result = run(river, program, Path(test[1]), limits=limits)
    except _FATAL:
        raise
    except (RiverError, OSError) as exc:
        # 单点问题（输入文件不在了等）：记 SYSTEM_ERROR 后继续
        row["verdict"] = Verdict.SYSTEM_ERROR.value
        row["message"] = str(exc)
        return row
    row.update(
        verdict=_verdict(result, spec).value,
        time_ms=result.wall_time_used_ms,
        cpu_time_ms=result.cpu_time_used_ms,
        memory_bytes=result.memory_used_bytes,
        exit_code=result.exit_code,
        signal=result.signal,
        message=result.error or "",
        stderr=keep_output(result.stderr),
    )
    # stderr 前 8 KiB 随行落库（tests.validator_stderr）；validator 不留 stdout
    with SessionLocal() as db:
        db.execute(
            update(Test)
            .where(Test.id == test_id)
            .values(validator_stderr=row["stderr"])
        )
        db.commit()
    return row


def _verdict(result: ExecResult, spec: Language) -> Verdict:
    """ExecResult -> Verdict：exit 0 输入合法；testlib 的失败退出码 = 输入不合法；其余是 validator 自身出问题。"""
    verdict = judge(result, spec)
    if verdict is Verdict.RUNTIME_ERROR and result.exit_code in _INVALID_EXIT_CODES:
        return Verdict.WRONG_ANSWER
    return verdict


def _write_result(directory: Path, result: dict) -> None:
    result["finished_at"] = datetime.now(UTC).isoformat()
    temporary = directory / f".{_RESULT_NAME}.tmp"
    try:
        temporary.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        os.replace(temporary, directory / _RESULT_NAME)
    except OSError:
        # 目录被删或磁盘写满：任务照常结束，API 侧会等到超时
        logger.exception(f"写 {directory / _RESULT_NAME} 失败")


def _blank(status: str = "ok", error: str = "") -> dict:
    return {
        "status": status,
        "error": error,
        "build": {"status": None, "log": "", "time_ms": 0, "memory_bytes": 0},
        "cases": [],
    }
