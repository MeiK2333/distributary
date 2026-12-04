import json
import logging
import os
import shlex
import shutil
from datetime import UTC, datetime
from pathlib import Path

from celery.exceptions import Ignore
from river import (
    CgroupNotDelegatedError,
    ExecSetupError,
    KernelTooOldError,
    River,
    RiverError,
    RootfsError,
    UserNamespaceDeniedError,
)

from distributary.core.config import settings
from distributary.core.db import SessionLocal
from distributary.core.languages import LANGUAGES, Language
from distributary.core.models import Generator
from distributary.core.paths import generator_run_dir
from distributary.core.verdict import Verdict
from distributary.worker.runner import BuildFailure, Limits, Program, build, judge, run
from distributary.worker.sandbox import get_river

logger = logging.getLogger(__name__)

_RESULT_NAME = "result.json"
_LOCK_NAME = ".lock"
_STDERR_KEEP_BYTES = 8 << 10
# 评测机级别的故障：整轮中止，不逐组重试
_FATAL = (
    CgroupNotDelegatedError,
    KernelTooOldError,
    UserNamespaceDeniedError,
    RootfsError,
    ExecSetupError,
)


def limits_for() -> Limits:
    """Generator 运行阶段的限额：与题目限额解耦，cpu = wall = 配置值，stack = memory。

    stdout 上限绑测试点文件上限：输出超限即 OLE，不会落盘。
    """
    memory_bytes = settings.generator_memory_limit_kib * 1024
    return Limits(
        wall_time_ms=settings.generator_time_limit_ms,
        cpu_time_ms=settings.generator_time_limit_ms,
        memory_bytes=memory_bytes,
        stack_bytes=memory_bytes,
        stdout_bytes=settings.testdata_file_size_limit_bytes,
    )


def execute(run_id: str, generator_id: int, cases: list[dict]) -> None:
    """跑一次生成：逐组把 stdout 写成 run 目录里的 .in，收尾写 result.json。

    result.json 出现即表示完成，API 轮询它拿结果；任务本身不写 result backend。
    """
    with SessionLocal() as db:
        generator = db.get(Generator, generator_id)
        if generator is None:
            logger.info("generator %s 已删除，run %s 跳过", generator_id, run_id)
            return
        problem_id, language, code = (
            generator.problem_id,
            generator.language,
            generator.code,
        )
    directory = generator_run_dir(problem_id, generator_id, run_id)
    if not directory.is_dir():
        # 提交后、开始前被删掉了（API 不会为它建目录，也就不该再生成）
        logger.info("run 目录 %s 已不存在，run %s 跳过", directory, run_id)
        return
    if not _claim(directory):
        # acks_late 重投 / 已有执行者：不写任何东西
        raise Ignore()
    try:
        result = _generate(directory, language, code, cases)
    except Exception as exc:  # 兜底：API 在等 result.json，不能让它干等超时
        logger.exception("generator run %s 失败", run_id)
        _write_result(directory, _blank("error", f"{type(exc).__name__}: {exc}"))
        raise
    _write_result(directory, result)


def _claim(directory: Path) -> bool:
    """用 O_EXCL 建 .lock 抢占；已存在说明是重投或已有执行者。

    锁不删：原 worker 崩溃后，重投的副本不会接手，run 停在未完成状态。
    """
    try:
        os.close(os.open(directory / _LOCK_NAME, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
    except FileExistsError:
        return False
    return True


def _generate(directory: Path, language: str, code: str, cases: list[dict]) -> dict:
    spec = LANGUAGES.get(language)
    if spec is None:
        return _blank("error", f"语言未注册：{language}")
    try:
        river = get_river(spec.key)
        program = build(river, spec, code)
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

    result = _blank()
    limits = limits_for()
    try:
        for index, case in enumerate(cases, start=1):
            row, data = _run_case(river, program, spec, case["args"], limits)
            if (
                data is not None
                and result["total_bytes"] + len(data)
                > settings.generator_run_total_bytes_limit
            ):
                # 越线的那一组不落盘，目录里的总量不会超过上限
                result["status"] = "error"
                result["error"] = (
                    f"一次生成的输入总量超过 "
                    f"{settings.generator_run_total_bytes_limit >> 20} MiB"
                )
                return result
            result["cases"].append({"index": index, **row})
            if data is None:
                continue
            _write_input(directory, index, data)
            result["total_bytes"] += len(data)
    except (RiverError, OSError) as exc:
        # 整轮级别的环境问题（评测机故障、磁盘写满等）：已完成的组保留
        result["status"] = "error"
        result["error"] = f"{type(exc).__name__}: {exc}"
        return result
    finally:
        shutil.rmtree(program.dir, ignore_errors=True)
    if any(case["verdict"] != Verdict.ACCEPTED.value for case in result["cases"]):
        result["status"] = "failed"
    return result


def _run_case(
    river: River, program: Program, spec: Language, args: str, limits: Limits
) -> tuple[dict, bytes | None]:
    """跑一组：返回结果行和要落盘的 stdout（非 ACCEPTED 时为 None）。"""
    row = {
        "args": args,
        "verdict": None,
        "in_size": 0,
        "time_ms": 0,
        "cpu_time_ms": 0,
        "memory_bytes": 0,
        "exit_code": None,
        "signal": None,
        "message": "",
        "stderr": "",
    }
    try:
        result = run(river, program, None, limits=limits, args=shlex.split(args))
    except _FATAL:
        raise
    except RiverError as exc:
        row["verdict"] = Verdict.SYSTEM_ERROR.value
        row["message"] = str(exc)
        return row, None
    verdict = judge(result, spec)
    data = (result.stdout or b"") if verdict is Verdict.ACCEPTED else None
    row.update(
        verdict=verdict.value,
        in_size=len(data) if data is not None else 0,
        time_ms=result.wall_time_used_ms,
        cpu_time_ms=result.cpu_time_used_ms,
        memory_bytes=result.memory_used_bytes,
        exit_code=result.exit_code,
        signal=result.signal,
        message=result.error or "",
        stderr=(result.stderr or b"")[:_STDERR_KEEP_BYTES].decode(
            "utf-8", errors="replace"
        ),
    )
    return row, data


def _write_input(directory: Path, index: int, data: bytes) -> None:
    """先写临时文件再改名，API 不会读到半截内容。"""
    temporary = directory / f".{index}.tmp"
    temporary.write_bytes(data)
    os.replace(temporary, directory / f"{index}.in")


def _write_result(directory: Path, result: dict) -> None:
    result["finished_at"] = datetime.now(UTC).isoformat()
    temporary = directory / f".{_RESULT_NAME}.tmp"
    try:
        temporary.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        os.replace(temporary, directory / _RESULT_NAME)
    except OSError:
        # 目录被删或磁盘写满：任务照常结束，API 侧会等到超时
        logger.exception("写 %s 失败", directory / _RESULT_NAME)


def _blank(status: str = "ok", error: str = "") -> dict:
    return {
        "status": status,
        "error": error,
        "build": {"status": None, "log": "", "time_ms": 0, "memory_bytes": 0},
        "cases": [],
        "total_bytes": 0,
    }
