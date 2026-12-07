import json
import os
import shlex
import shutil
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from celery.exceptions import Ignore
from loguru import logger
from river import River, RiverError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from distributary.core import events
from distributary.core.config import settings
from distributary.core.db import SessionLocal
from distributary.core.languages import LANGUAGES
from distributary.core.models import Generator, Problem, Solver, Test
from distributary.core.paths import generator_dir, generator_run_dir
from distributary.core.verdict import Verdict
from distributary.worker import testexec
from distributary.worker.artifact_cache import get_or_build, release
from distributary.worker.runner import (
    BuildFailure,
    Limits,
    judge,
    keep_output,
    run,
)
from distributary.worker.sandbox import get_river

_STATUS_NAME = "status.json"
_PARAMS_NAME = "params.json"
_LOCK_NAME = ".lock"


def limits_for() -> Limits:
    """生成阶段的限额：与题目限额解耦，cpu = wall = 配置值，stack = memory。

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


def execute(run_id: str, generator_id: int) -> None:
    """跑一次生成：逐组把 stdout 落成 .in、标程顺手产出 .ans、建 tests 行
    （source="generator"、generator_id 指向本记录），再对每个新行跑一遍
    「校验 → 求解 → 判定」流水线（复用 testexec.execute，validator 缺失时
    只求解不校验）。params.json 是 API 提交时的参数快照，status.json 出现
    即批次终态。
    """
    with SessionLocal() as db:
        generator = db.get(Generator, generator_id)
        problem = db.get(Problem, generator.problem_id) if generator else None
    if generator is None or problem is None:
        logger.info(f"generator {generator_id} 或题目已删除，run {run_id} 跳过")
        return
    directory = generator_run_dir(problem.id, generator_id, run_id)
    if not directory.is_dir():
        logger.info(f"run 目录 {directory} 已不存在，run {run_id} 跳过")
        return
    try:
        cases = json.loads((directory / _PARAMS_NAME).read_text(encoding="utf-8"))[
            "cases"
        ]
    except (OSError, KeyError, ValueError):
        logger.exception(f"run {run_id} 的参数文件缺失或损坏")
        return
    if not _claim(directory):
        # acks_late 重投 / 已有执行者：不写任何东西
        raise Ignore()
    try:
        result = _generate(run_id, directory, problem, generator, cases)
    except Exception as exc:  # 兜底：status.json 不出现会让前端一直等
        logger.exception(f"generator run {run_id} 失败")
        result = _blank("error", f"{type(exc).__name__}: {exc}")
        _write_status(directory, result)
        events.publish("generator_run", run_id, "done", result)
        raise
    _write_status(directory, result)
    events.publish("generator_run", run_id, "done", result)


def _claim(directory: Path) -> bool:
    """用 O_EXCL 建 .lock 抢占；与 validator / testexec 同语义，锁不删。"""
    try:
        os.close(os.open(directory / _LOCK_NAME, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
    except FileExistsError:
        return False
    return True


def _generate(
    run_id: str,
    directory: Path,
    problem: Problem,
    generator: Generator,
    cases: list[dict],
) -> dict:
    """逐组生成；单组失败不中断整批（评测机级故障整轮 error，已完成的组保留）。"""
    spec = LANGUAGES[generator.language]
    river = get_river(spec.key)
    program = get_or_build(river, spec, generator.code)
    if isinstance(program, BuildFailure):
        result = _blank("failed", "generator build failed")
        result["build"] = {
            "status": program.status.value,
            "log": program.log,
            "time_ms": program.cpu_time_ms,
            "memory_bytes": program.memory_bytes,
        }
        return result

    result = _blank()
    limits = limits_for()
    solver = _standard_solver(problem.id)
    try:
        for index, case in enumerate(cases, start=1):
            row = _run_case(
                run_id,
                river,
                program,
                limits,
                index,
                len(cases),
                case["name"],
                case["args"],
                problem,
                generator.id,
                solver,
                result,
            )
            result["cases"].append(row)
            if row["verdict"] not in (None, Verdict.ACCEPTED.value):
                result["status"] = "failed"
    except (RiverError, OSError) as exc:
        result["status"] = "error"
        result["error"] = f"{type(exc).__name__}: {exc}"
        return result
    finally:
        release(program)
    return result


def _pipeline_progress(
    run_id: str, index: int, total: int, test_id: int, name: str
) -> "Callable[[dict], None]":
    """把流水线每个节点的结论转发成生成进度事件，前端时间线逐节点点亮。"""

    def forward(fields: dict) -> None:
        events.publish(
            "generator_run",
            run_id,
            "progress",
            {
                "index": index,
                "total": total,
                "test_id": test_id,
                "name": name,
                "stage": "pipeline",
                "fields": fields,
            },
        )

    return forward


def _run_case(
    run_id: str,
    river: River,
    program,
    limits: Limits,
    index: int,
    total: int,
    name: str,
    args: str,
    problem: Problem,
    generator_id: int,
    solver: Solver | None,
    result: dict,
) -> dict:
    """生成一组：跑 generator 落 .in、标程落 .ans、建 tests 行、跑流水线。

    返回该组的结论行；发 progress 事件（含全部行字段，前端按 index 合并）。
    """
    row = {
        "index": index,
        "args": args,
        "name": name,
        "test_id": None,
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

    def progress() -> None:
        events.publish(
            "generator_run", run_id, "progress", {"index": index, "total": total, **row}
        )

    # 1. 跑 generator，stdout 即输入
    try:
        gen_result = run(river, program, None, limits=limits, args=shlex.split(args))
    except OSError as exc:
        row["verdict"] = Verdict.SYSTEM_ERROR.value
        row["message"] = str(exc)
        progress()
        return row
    verdict = judge(gen_result, LANGUAGES[program.language.key])
    data = gen_result.stdout or b""
    if verdict is not Verdict.ACCEPTED:
        row.update(
            verdict=verdict.value,
            time_ms=gen_result.wall_time_used_ms,
            cpu_time_ms=gen_result.cpu_time_used_ms,
            memory_bytes=gen_result.memory_used_bytes,
            exit_code=gen_result.exit_code,
            signal=gen_result.signal,
            message=gen_result.error or "",
            stderr=keep_output(gen_result.stderr),
        )
        progress()
        return row
    if result["total_bytes"] + len(data) > settings.generator_run_total_bytes_limit:
        # 越线的那组不落盘，整批到不了 failed 之外的更坏状态
        row["verdict"] = "TOTAL_LIMIT"
        row["message"] = (
            f"一次生成的输入总量超过 {settings.generator_run_total_bytes_limit >> 20} MiB"
        )
        progress()
        return row

    # 2. 落盘 .in / 空 .ans，建 tests 行；名字来自请求，重名记 CONFLICT 后继续
    base = Path(settings.testdata_dir).expanduser() / str(problem.id)
    base.mkdir(parents=True, exist_ok=True)
    stem = os.urandom(8).hex()
    in_path = base / f"{stem}.in"
    ans_path = base / f"{stem}.ans"
    _atomic_write(in_path, data)
    _atomic_write(ans_path, b"")
    test = Test(
        name=name,
        in_path=str(in_path),
        ans_path=str(ans_path),
        in_size=len(data),
        ans_size=0,
        problem_id=problem.id,
        source="generator",
        generator_id=generator_id,
        # 诊断输出随行落库：stdout 是输入内容本身，截前 8 KiB（全量在 .in 文件）
        generator_stdout=keep_output(data),
        generator_stderr=keep_output(gen_result.stderr),
    )
    with SessionLocal() as db:
        try:
            db.add(test)
            db.commit()
        except IntegrityError:
            db.rollback()
            row["verdict"] = "CONFLICT"
            row["message"] = f"测试点名 {test.name} 已存在"
            _unlink_quietly(in_path, ans_path)
            progress()
            return row

    # 3. 标程求解产出 .ans；失败不回滚建行，行留在列表里由用户处理
    if solver is not None and solver.compiled:
        _produce_answer(problem, solver, in_path, ans_path, row)
    with SessionLocal() as db:
        stored = db.get(Test, test.id)
        if stored is not None:
            stored.ans_size = ans_path.stat().st_size
            db.commit()
    if row["verdict"] not in (None, Verdict.ACCEPTED.value):
        progress()
        return row

    # 生成阶段完成，先发一段事件点亮「生成」节点；随后流水线各节点结论逐个转发
    row["test_id"] = test.id
    progress()
    # 4. 「校验 → 求解 → 判定」流水线，结论由 testexec 写进该行（validator 可缺），
    # 每个节点结论同时转发成进度事件，前端时间线逐节点点亮
    testexec.execute(
        test.id, on_fields=_pipeline_progress(run_id, index, total, test.id, name)
    )
    result["total_bytes"] += len(data)
    row["in_size"] = len(data)
    progress()
    return row


def _produce_answer(
    problem: Problem, solver: Solver, in_path: Path, ans_path: Path, row: dict
) -> None:
    """用当前标程求解一次，把输出落成 .ans；求解失败时行记对应判定。"""
    spec = LANGUAGES[solver.language]
    sriver = get_river(spec.key)
    sprog = get_or_build(sriver, spec, solver.code)
    if isinstance(sprog, BuildFailure):
        # API 已确保编译通过，这里兜底（提交后被改码且未重新编译）
        row["verdict"] = Verdict.RUNTIME_ERROR.value
        row["message"] = "标程构建失败，无法生成标准答案"
        return
    memory_bytes = problem.memory_limit * 1024
    solve_limits = Limits(
        wall_time_ms=problem.time_limit,
        cpu_time_ms=problem.time_limit,
        memory_bytes=memory_bytes,
        stack_bytes=memory_bytes,
        stdout_bytes=settings.testdata_file_size_limit_bytes,
    )
    try:
        solve_result = run(sriver, sprog, in_path, limits=solve_limits)
        verdict = judge(solve_result, spec)
        if verdict is Verdict.ACCEPTED:
            _atomic_write(ans_path, solve_result.stdout or b"")
        else:
            row["message"] = solve_result.error or "标程求解未通过，标准答案为空"
        row["verdict"] = verdict.value
    except OSError as exc:
        row["verdict"] = Verdict.SYSTEM_ERROR.value
        row["message"] = str(exc)
    finally:
        release(sprog)


def _standard_solver(problem_id: int) -> Solver | None:
    """当前标程，脱离 session 使用；没有标程返回 None（只生成 .in）。"""
    with SessionLocal() as db:
        solver = db.scalar(
            select(Solver).where(
                Solver.problem_id == problem_id, Solver.standard.is_(True)
            )
        )
        if solver is None:
            return None
        db.expunge(solver)
    return solver


def _atomic_write(path: Path, data: bytes) -> None:
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_bytes(data)
    os.replace(temporary, path)


def _unlink_quietly(*paths: Path) -> None:
    for path in paths:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            logger.warning(f"清理 {path} 失败")


def _write_status(directory: Path, result: dict) -> None:
    """原子写 status.json；失败只记日志（目录被删 / 磁盘写满），任务照常结束。"""
    result["finished_at"] = datetime.now(UTC).isoformat()
    temporary = directory / f".{_STATUS_NAME}.tmp"
    try:
        temporary.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        os.replace(temporary, directory / _STATUS_NAME)
    except OSError:
        logger.exception(f"写 {directory / _STATUS_NAME} 失败")


def _blank(status: str = "ok", error: str = "") -> dict:
    return {
        "status": status,
        "error": error,
        "build": {"status": None, "log": "", "time_ms": 0, "memory_bytes": 0},
        "cases": [],
        "total_bytes": 0,
    }


def sweep_expired(problem_id: int, generator_id: int) -> None:
    """清掉该 generator 下超过保留期的 run 目录；失败只记日志。"""
    base = generator_dir(problem_id, generator_id)
    cutoff = time.time() - settings.generator_run_keep_seconds
    try:
        entries = list(base.iterdir())
    except FileNotFoundError:
        return
    except OSError as exc:
        logger.warning(f"扫描 {base} 的生成结果失败：{exc}")
        return
    for entry in entries:
        try:
            if entry.is_dir() and entry.stat().st_mtime < cutoff:
                shutil.rmtree(entry)
        except OSError as exc:
            logger.warning(f"清理过期的生成结果 {entry} 失败：{exc}")
