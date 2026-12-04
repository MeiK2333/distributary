import logging
import shlex
import shutil
from datetime import UTC, datetime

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
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from distributary.core.config import settings
from distributary.core.db import SessionLocal
from distributary.core.languages import LANGUAGES, Language
from distributary.core.models import Generator, GeneratorRunCase, Problem
from distributary.core.verdict import Verdict
from distributary.worker.runner import BuildFailure, Limits, Program, build, judge, run
from distributary.worker.sandbox import get_river

logger = logging.getLogger(__name__)

_ACTIVE = ("pending", "running")
_STDERR_KEEP_BYTES = 8 << 10
# 一次 run 的输入总量上限：输入全文都在库里，超了整轮中止
_MAX_RUN_INPUT_BYTES = 256 << 20
# 评测机故障：整轮中止并记 error，不自动重试（重试等于整轮重跑）
_FATAL = (
    CgroupNotDelegatedError,
    KernelTooOldError,
    UserNamespaceDeniedError,
    RootfsError,
    ExecSetupError,
)


class _InputTooLarge(Exception):
    """一次 run 的输入总量超过上限。"""


def limits_for() -> Limits:
    """Generator 运行阶段的限额：与题目时限解耦，cpu = wall = 配置值，stack = memory。"""
    memory_bytes = settings.generator_memory_limit_kib * 1024
    return Limits(
        wall_time_ms=settings.generator_time_limit_ms,
        cpu_time_ms=settings.generator_time_limit_ms,
        memory_bytes=memory_bytes,
        stack_bytes=memory_bytes,
    )


def argv_for(args: str, seed: int) -> list[str]:
    """命令行 = 用户参数 + 末位 seed；同一 (args, seed) 永远得到同一条 argv。"""
    return [*shlex.split(args), str(seed)]


def execute_run(generator_id: int, batch: int) -> None:
    with SessionLocal() as db:
        generator = db.get(Generator, generator_id)
        if generator is None or not _is_active(db, generator_id, batch):
            # acks_late 重投的幂等：已结束 / 已被更新的批次取代 / 已删除
            return
        try:
            _execute(db, generator, batch)
        except (_FATAL, _InputTooLarge) as exc:
            _abort(db, generator_id, batch, str(exc))
        except Exception as exc:  # 兜底：置 error，避免前端一直轮询到过期
            logger.exception("generator run %s/%s failed", generator_id, batch)
            db.rollback()
            _abort(db, generator_id, batch, f"{type(exc).__name__}: {exc}")


def _is_active(db: Session, generator_id: int, batch: int) -> bool:
    """本次 run 是否仍是 generator 的当前活动 run。

    被过期清扫（error）、被更新的批次取代或 generator 已删除后返回 False；每次都重新查库。
    """
    row = db.execute(
        select(Generator.run_batch, Generator.run_status).where(
            Generator.id == generator_id
        )
    ).one_or_none()
    return row is not None and row.run_batch == batch and row.run_status in _ACTIVE


def _set_run_state(db: Session, generator_id: int, batch: int, **values) -> bool:
    """仅当本次 run 仍是当前活动 run 时写 run 状态（CAS），返回是否命中。

    状态在 generators 行上，新旧 worker 都会写；条件不满足说明本次 run 已被清扫或被新批次取代，
    此时不能再覆盖（否则会把更新的 run 标成结束）。
    """
    result = db.execute(
        update(Generator)
        .where(
            Generator.id == generator_id,
            Generator.run_batch == batch,
            Generator.run_status.in_(_ACTIVE),
        )
        .values(run_updated_at=datetime.now(UTC), **values)
    )
    return result.rowcount == 1


def _abort(db: Session, generator_id: int, batch: int, message: str) -> None:
    _set_run_state(db, generator_id, batch, run_status="error", run_error=message)
    db.commit()


def _execute(db: Session, generator: Generator, batch: int) -> None:
    generator_id = generator.id
    problem = db.get(Problem, generator.problem_id)
    if problem is None:
        _abort(db, generator_id, batch, "题目已不存在")
        return
    language = LANGUAGES.get(generator.language)
    if language is None:
        _abort(db, generator_id, batch, f"语言未注册：{generator.language}")
        return

    # 从头跑：把本批次上一轮（acks_late 重投）已写入的结果清回未执行
    db.execute(
        update(GeneratorRunCase)
        .where(
            GeneratorRunCase.generator_id == generator_id,
            GeneratorRunCase.batch == batch,
        )
        .values(
            verdict=None,
            input=None,
            in_size=0,
            time_ms=0,
            cpu_time_ms=0,
            memory_bytes=0,
            exit_code=None,
            signal=None,
            message="",
            stderr="",
        )
    )
    started = _set_run_state(
        db,
        generator_id,
        batch,
        run_status="running",
        run_ok=None,
        run_error="",
        run_build_status=None,
        run_build_log="",
        run_build_time_ms=0,
        run_build_memory_bytes=0,
    )
    if not started:
        # 已被清扫或被新批次取代：连同上面的重置一起回滚
        db.rollback()
        return
    db.commit()

    # rootfs 缺失时抛 FileNotFoundError，由 execute_run 兜底为 error
    river = get_river(language.key)
    outcome = build(river, language, generator.code)
    if isinstance(outcome, BuildFailure):
        _set_run_state(
            db,
            generator_id,
            batch,
            run_status="done",
            run_ok=False,
            run_build_status=outcome.status.value,
            run_build_log=outcome.log,
            run_build_time_ms=outcome.cpu_time_ms,
            run_build_memory_bytes=outcome.memory_bytes,
        )
        db.commit()
        return

    program = outcome
    limits = limits_for()
    cases = db.scalars(
        select(GeneratorRunCase)
        .where(
            GeneratorRunCase.generator_id == generator_id,
            GeneratorRunCase.batch == batch,
        )
        .order_by(GeneratorRunCase.index)
    ).all()
    total = 0
    accepted = 0
    try:
        for row in cases:
            if not _run_case(
                db, generator_id, batch, language, river, program, row, limits
            ):
                return
            total += row.in_size
            if total > _MAX_RUN_INPUT_BYTES:
                # 本 case 刚写回行上的结果还没提交，先撤销；已提交的 case 留在库里
                db.rollback()
                raise _InputTooLarge(
                    f"一次 run 的输入总量超过 {_MAX_RUN_INPUT_BYTES >> 20} MiB"
                )
            accepted += row.verdict == Verdict.ACCEPTED.value
            if not _set_run_state(db, generator_id, batch):
                # 本次 run 已失效：刚算出的结果一并回滚
                db.rollback()
                return
            db.commit()
    finally:
        shutil.rmtree(program.dir, ignore_errors=True)

    ok = accepted > 0 and accepted == len(cases)
    if not _set_run_state(db, generator_id, batch, run_status="done", run_ok=ok):
        db.rollback()
        return
    db.commit()
    if ok:
        _clear_earlier_batches(db, generator_id, batch)


def _clear_earlier_batches(db: Session, generator_id: int, batch: int) -> None:
    """本次 run 全部成功后，删掉同一 generator 更早批次的 case 行。

    只删 batch 更小的：迟到的旧 worker 不会误删更新的批次。
    """
    db.execute(
        delete(GeneratorRunCase).where(
            GeneratorRunCase.generator_id == generator_id,
            GeneratorRunCase.batch < batch,
        )
    )
    db.commit()


def _run_case(
    db: Session,
    generator_id: int,
    batch: int,
    language: Language,
    river: River,
    program: Program,
    row: GeneratorRunCase,
    limits: Limits,
) -> bool:
    """跑一个 case 并把结果写回行；本次 run 已失效（被清扫 / 被新批次取代）时返回 False。"""
    try:
        result = run(
            river, program, None, limits=limits, args=argv_for(row.args, row.seed)
        )
    except _FATAL:
        raise
    except RiverError as exc:
        _fill_case(row, Verdict.SYSTEM_ERROR, message=str(exc))
        return True
    if not _is_active(db, generator_id, batch):
        return False
    verdict = judge(result, language)
    data = result.stdout or b""
    _fill_case(
        row,
        verdict,
        result=result,
        data=data if verdict is Verdict.ACCEPTED else None,
    )
    return True


def _fill_case(
    row: GeneratorRunCase,
    verdict: Verdict,
    *,
    result: ExecResult | None = None,
    data: bytes | None = None,
    message: str = "",
) -> None:
    """把一次执行的结果写回 case 行；输入全文只在成功时带上。"""
    row.verdict = verdict.value
    # 输入只存在 case 行里，不落 tests、不落文件
    row.input = data.decode("utf-8", errors="replace") if data is not None else None
    row.in_size = len(data) if data is not None else 0
    row.time_ms = result.wall_time_used_ms if result else 0
    row.cpu_time_ms = result.cpu_time_used_ms if result else 0
    row.memory_bytes = result.memory_used_bytes if result else 0
    row.exit_code = result.exit_code if result else None
    row.signal = result.signal if result else None
    row.message = message or (result.error or "" if result else "")
    row.stderr = (
        (result.stderr or b"")[:_STDERR_KEEP_BYTES].decode("utf-8", errors="replace")
        if result
        else ""
    )
