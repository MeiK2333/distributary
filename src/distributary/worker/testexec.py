import json
import os
import tempfile
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from celery.exceptions import Ignore
from loguru import logger
from river import ExecResult, River, RiverError
from sqlalchemy import select

from distributary.core import events
from distributary.core.db import SessionLocal
from distributary.core.languages import LANGUAGES
from distributary.core.models import Checker, Problem, Solver, Test, Validator
from distributary.core.paths import testexec_run_dir
from distributary.core.verdict import Verdict
from distributary.worker.artifact_cache import get_or_build, release
from distributary.worker.checker import compare
from distributary.worker.runner import (
    BuildFailure,
    Limits,
    Program,
    judge,
    keep_output,
    run,
    run_command,
)
from distributary.worker.sandbox import get_river

# testlib 的 checker 用 _wa / _pe / _fail 等非 0 退出码表示判定失败，这里只关心 0 与否
# testlib 的 validator 失败退出码（复用 validator.py 的约定）：仅用于文档说明


def execute(test_id: int, *, on_fields: Callable[[dict], None] | None = None) -> None:
    """对一个测试点执行「校验 → 求解 → 判定」，唯一的产物是 tests 表的字段。

    每步通过时同时回写对应的来源外键（validator_id / solver_id / checker_id）；
    失败时保留本次尝试到的外键（外键 + false 即失败信号），未执行到的步骤不动；
    不落任何结果文件。on_fields 在每个节点结论落库时同步收到同一份字段快照
    （供 Generator 生成流程转发到自己的进度事件），异常时调用方自行兜底。
    """
    with SessionLocal() as db:
        test = db.get(Test, test_id)
        if test is None:
            logger.info(f"test {test_id} 已删除，跳过执行")
            return
        problem = db.get(Problem, test.problem_id)
        # validator 可选：缺失时跳过校验阶段（validated 保持 NULL），仍求解 / 判定
        validator = db.scalar(
            select(Validator).where(Validator.problem_id == test.problem_id)
        )
        solver = db.scalar(
            select(Solver).where(
                Solver.problem_id == test.problem_id, Solver.standard.is_(True)
            )
        )
        checker = db.scalar(
            select(Checker).where(Checker.problem_id == test.problem_id)
        )
        snapshot = None
        if (
            problem is not None
            and solver is not None
            and (problem.mode != "special" or checker is not None)
        ):
            snapshot = _snapshot(test, problem, validator, solver, checker)
    if snapshot is None:
        # 资源缺失或题目已删：没有可写的结论，保持原状
        logger.info(f"test {test_id} 的资源不满足执行条件，跳过")
        return
    try:
        # 每步的结论由 _pipeline 内部即时写库，这里只兜异常
        _pipeline(snapshot, on_fields)
    except Exception:
        logger.exception(f"test {test_id} 执行失败")
        # 进度未知：不动库里已有的结论，避免写出错误状态
        return


def _conclusion(
    validated: bool,
    validator_id: int | None,
    solved: bool | None,
    solver_id: int | None,
    checked: bool | None,
    checker_id: int | None,
) -> dict:
    """结论字段为 None 表示「未执行到」，回写时跳过。"""
    return {
        "validated": validated,
        "validator_id": validator_id,
        "solved": solved,
        "solver_id": solver_id,
        "checked": checked,
        "checker_id": checker_id,
    }


def _snapshot(
    test: Test,
    problem: Problem,
    validator: Validator | None,
    solver: Solver,
    checker: Checker | None,
) -> dict | None:
    """收集执行所需的最小信息；资源未编译时返回 None（validator 可缺失）。"""
    if validator is not None and not validator.compiled:
        return None
    if not solver.compiled:
        return None
    if checker is not None and not checker.compiled:
        return None
    return {
        "test_id": test.id,
        "validator_id": validator.id if validator else None,
        "solver_id": solver.id,
        "checker_id": checker.id if checker else None,
        "in_path": Path(test.in_path),
        "ans_path": Path(test.ans_path),
        "special": problem.mode == "special",
        "time_limit_ms": problem.time_limit,
        "memory_limit_kib": problem.memory_limit,
        "validator": (validator.language, validator.code) if validator else None,
        "solver": (solver.language, solver.code),
        "checker": (checker.language, checker.code) if checker else None,
    }


def _pipeline(snapshot: dict, on_fields: Callable[[dict], None] | None = None) -> dict:
    """逐级短路执行；每步结束立即把该步的结论与来源外键写库。"""
    # 每个资产用自己的语言对应的 River（rootfs），不能共用其他资产的
    if snapshot["validator"] is not None:
        river = get_river(LANGUAGES[snapshot["validator"][0]].key)
    else:
        river = get_river(LANGUAGES[snapshot["solver"][0]].key)
    limits = _problem_limits(snapshot)
    in_path: Path = snapshot["in_path"]
    test_id: int = snapshot["test_id"]
    # 标准赛制没有 checker，checker_id 保持 None
    checked_id = snapshot["checker_id"] if snapshot["special"] else None

    # 1. 校验输入：exit 0 即合法，否则（含 validator 自身故障）一律视为未通过；
    # validator 缺失时跳过本阶段（validated 保持 NULL = 未校验）
    if snapshot["validator"] is not None:
        vprog = _acquire(river, snapshot["validator"])
        try:
            v_result = run(river, vprog, in_path, limits=limits)
        finally:
            release(vprog)
        # validator 不留 stdout，stderr 截前 8 KiB 落库；无论通过与否都随本次校验写库
        validator_out = {"validator_stderr": keep_output(v_result.stderr)}
        if v_result.exit_code != 0:
            # validator 试过但没通过：保留外键作为失败信号，后续步骤不执行
            _write_result(
                test_id,
                _conclusion(False, snapshot["validator_id"], None, None, None, None)
                | validator_out,
                on_fields,
            )
            return
        # validator 通过的结论在库里要等 solver 一起写，事件这里先单独发一段，前端能实时看到第一节点变绿
        validated_fields = {
            "validated": True,
            "validator_id": snapshot["validator_id"],
            **validator_out,
        }
        _emit(validated_fields, on_fields)
        events.publish("test", test_id, "progress", validated_fields)
    else:
        validator_out = {}

    # 2. 标程求解：非 AC（TLE / MLE / RE / OLE）即未通过；validated 只有校验过才写 True
    validated = True if snapshot["validator_id"] is not None else None
    sriver = get_river(LANGUAGES[snapshot["solver"][0]].key)
    sprog = _acquire(sriver, snapshot["solver"])
    try:
        s_result = run(sriver, sprog, in_path, limits=limits)
        solver_out = {
            "solver_stdout": keep_output(s_result.stdout),
            "solver_stderr": keep_output(s_result.stderr),
        }
        if judge(s_result, LANGUAGES[snapshot["solver"][0]]) is not Verdict.ACCEPTED:
            # checker 未执行到，不更新
            _write_result(
                test_id,
                _conclusion(
                    validated,
                    snapshot["validator_id"],
                    False,
                    snapshot["solver_id"],
                    None,
                    None,
                )
                | validator_out
                | solver_out,
                on_fields,
            )
            return
        _write_result(
            test_id,
            _conclusion(
                validated,
                snapshot["validator_id"],
                True,
                snapshot["solver_id"],
                None,
                None,
            )
            | validator_out
            | solver_out,
            on_fields,
        )

        # 3. 判定：SPJ 走 checker（argv：输入 / 输出 / 标准答案），标准赛制内置宽松比较
        if snapshot["special"]:
            checked, checker_out = _run_checker(snapshot, s_result, limits)
        else:
            expected = snapshot["ans_path"].read_bytes()
            checked = compare(s_result.stdout or b"", expected, strict=False)
            checker_out = {}
        _write_result(
            test_id,
            _conclusion(None, None, None, None, checked, checked_id) | checker_out,
            on_fields,
        )
    finally:
        release(sprog)


def _emit(fields: dict, on_fields: Callable[[dict], None] | None) -> None:
    """把一份结论字段同步交给调用方的回调（Generator 生成流程转发进度用）。"""
    if on_fields is not None:
        try:
            on_fields(fields)
        except Exception:  # noqa: BLE001 - 回调失败不影响流水线本身
            logger.opt(exception=True).warning("结论进度回调失败")


def _acquire(river: River, asset: tuple[str, str]) -> Program:
    """从产物缓存拿（或新构建）一个 Program；用完 release，不删目录。"""
    spec = LANGUAGES[asset[0]]
    program = get_or_build(river, spec, asset[1])
    if isinstance(program, BuildFailure):
        # API 已确保编译通过，这里兜底（资产在提交后被改码且未重新编译）；
        # 缓存按内容哈希做 key，改码后 key 变化会重新构建，一般到不了这里
        raise TypeError(f"asset build failed: {asset[0]}")
    return program


def _run_checker(
    snapshot: dict, solver_result: ExecResult, limits: Limits
) -> tuple[bool, dict]:
    """单点流水线的判定入口：自取自还 checker 产物后执行判定。

    返回 (是否通过, 判定阶段输出字段)；checker 缺失时输出字段为空。
    """
    checker = snapshot["checker"]
    if checker is None:  # special 但 checker 被并发删除
        return False, {}
    spec = LANGUAGES[checker[0]]
    criver = get_river(spec.key)
    cprog = _acquire(criver, checker)
    try:
        return _exec_checker(
            criver,
            cprog,
            spec,
            snapshot["in_path"],
            snapshot["ans_path"],
            solver_result.stdout or b"",
            limits,
        )
    finally:
        release(cprog)


def _exec_checker(
    criver: River,
    cprog: Program,
    spec,
    in_path: Path,
    ans_path: Path,
    output: bytes,
    limits: Limits,
) -> tuple[bool, dict]:
    """执行一次 checker（argv：输入 / 输出 / 标准答案），退出码 0 即判定通过。

    返回 (是否通过, 判定阶段输出字段 stdout / stderr，各截前 8 KiB)。
    """
    with tempfile.TemporaryDirectory(prefix="dsh-exec-") as temporary:
        out_path = Path(temporary) / "output.txt"
        out_path.write_bytes(output)
        command = run_command(spec, limits)
        files = dict(cprog.files)
        files.update(
            {
                "in.txt": in_path,
                "out.txt": out_path,
                "ans.txt": ans_path,
            }
        )
        result = criver.exec(
            command[0],
            # testlib 约定 argv[1..3] = 输入 / 输出 / 标准答案，用沙盒内的文件名
            args=[*command[1:], "in.txt", "out.txt", "ans.txt"],
            copy_in=files,
            wall_time_limit_ms=limits.wall_time_ms,
            memory_limit_bytes=limits.memory_bytes,
            cpu_time_limit_ms=limits.cpu_time_ms,
            stack_limit_bytes=limits.stack_bytes,
            stderr_limit_bytes=limits.stderr_bytes,
        )
    # river 的 AC 只表示 exit 0；checker 的判定结论就是退出码是否为 0
    checked = result.exit_code == 0
    return checked, {
        "checker_stdout": keep_output(result.stdout),
        "checker_stderr": keep_output(result.stderr),
    }


def _problem_limits(snapshot: dict) -> Limits:
    """用题目限额跑校验 / 求解 / 判定；stack 与 memory 同限。"""
    memory_bytes = snapshot["memory_limit_kib"] * 1024
    return Limits(
        wall_time_ms=snapshot["time_limit_ms"],
        cpu_time_ms=snapshot["time_limit_ms"],
        memory_bytes=memory_bytes,
        stack_bytes=memory_bytes,
    )


def _write_result(
    test_id: int, result: dict, on_fields: Callable[[dict], None] | None = None
) -> None:
    with SessionLocal() as db:
        test = db.get(Test, test_id)
        if test is None:
            return
        for key, value in result.items():
            if value is not None:
                setattr(test, key, value)
        db.commit()
    # 事件只是库字段的镜像，字段名与 tests 表一致，前端按同样的短路语义消费；
    # 写入「checked」非空结论即全程结束，发 done（注意：_conclusion 的键恒全在，要按值判断）
    fields = {key: value for key, value in result.items() if value is not None}
    _emit(fields, on_fields)
    event = "done" if fields.get("checked") is not None else "progress"
    events.publish("test", test_id, event, fields)


# ---- 批量执行：串行分阶段跑「校验 → 求解 → 判定」，逐行结论复用 _write_result 进 tests 表，
# 批次终态只落 run 目录的 status.json（slim：不存逐行结果，行结论本来就在库里）----

_STATUS_NAME = "status.json"
_LOCK_NAME = ".lock"


def execute_all(run_id: str, problem_id: int, test_ids: list[int]) -> None:
    """批量执行一批测试点；test_ids 是提交时刻的快照，按提交顺序串行执行。"""
    with SessionLocal() as db:
        problem = db.get(Problem, problem_id)
        if problem is None:
            logger.info(f"problem {problem_id} 已删除，批量执行 {run_id} 跳过")
            return
        validator = db.scalar(
            select(Validator).where(Validator.problem_id == problem.id)
        )
        solver = db.scalar(
            select(Solver).where(
                Solver.problem_id == problem.id, Solver.standard.is_(True)
            )
        )
        checker = db.scalar(select(Checker).where(Checker.problem_id == problem.id))
        # 提交后被删掉的 id 不在 dict 里；路径转成普通字符串，脱离 session 使用
        tests = {
            row.id: (row.in_path, row.ans_path)
            for row in db.scalars(
                select(Test).where(Test.problem_id == problem.id, Test.id.in_(test_ids))
            ).all()
        }
    directory = testexec_run_dir(problem_id, run_id)
    if not directory.is_dir():
        logger.info(f"批量执行目录 {directory} 已不存在，run {run_id} 跳过")
        return
    if not _claim(directory):
        # acks_late 重投 / 已有执行者：不写任何东西
        raise Ignore()
    try:
        result = _run_batch(
            run_id,
            problem.mode == "special",
            problem.time_limit,
            problem.memory_limit,
            validator,
            solver,
            checker,
            test_ids,
            tests,
        )
    except Exception as exc:  # 兜底：status.json 迟迟不出现会让 API / 前端干等超时
        logger.exception(f"批量执行 {run_id} 失败")
        result = _batch_blank("error", f"{type(exc).__name__}: {exc}")
        _write_status(directory, result)
        events.publish("test_batch", run_id, "done", result)
        raise
    _write_status(directory, result)
    events.publish("test_batch", run_id, "done", result)


def _claim(directory: Path) -> bool:
    """用 O_EXCL 建 .lock 抢占；与 validator.execute 同语义，锁不删。"""
    try:
        os.close(os.open(directory / _LOCK_NAME, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
    except FileExistsError:
        return False
    return True


def _run_batch(
    run_id: str,
    special: bool,
    time_limit_ms: int,
    memory_limit_kib: int,
    validator: Validator | None,
    solver: Solver | None,
    checker: Checker | None,
    test_ids: list[int],
    tests: dict[int, tuple[str, str]],
) -> dict:
    """分阶段串行执行；返回写 status.json 的结论（不含 finished_at）。

    每个测试点行内短路（validator 失败不求解，solver 失败不判定），批内不因单点失败中断；
    资产构建失败时整批中止，已执行的行保留结论，未执行到的行保持 NULL（= 未执行）。
    validator 可缺：缺失时跳过校验阶段（validated 保持 NULL），全部行直接进入求解。
    """
    if solver is None or (special and checker is None):
        return _batch_blank("error", "solver / checker 资源缺失")
    limits = Limits(
        wall_time_ms=time_limit_ms,
        cpu_time_ms=time_limit_ms,
        memory_bytes=memory_limit_kib * 1024,
        stack_bytes=memory_limit_kib * 1024,
    )
    total = len(test_ids)

    # 阶段 0：构建 validator（产物缓存按内容哈希去重，构建只发生一次）；可缺
    vriver = vprog = None
    if validator is not None:
        try:
            vriver, vprog = _prepare(validator.language, validator.code)
        except (RiverError, OSError) as exc:
            return _batch_blank("error", f"{type(exc).__name__}: {exc}")
        if isinstance(vprog, BuildFailure):
            return _build_failed("validator", vprog)
        events.publish(
            "test_batch", run_id, "progress", {"stage": "build", "asset": "validator"}
        )

    try:
        # 阶段 1：校验输入，exit 0 即合法；不合法的行到此短路；validator 缺失时全部行存活
        alive: list[int] = []
        if vprog is not None and validator is not None:
            for index, test_id in enumerate(test_ids, start=1):
                test = tests.get(test_id)
                if test is None:
                    # 提交后、开始前被删掉了：没有可执行的输入，保持 NULL
                    continue
                ok = _run_stage_validate(
                    run_id,
                    vriver,
                    vprog,
                    limits,
                    index,
                    total,
                    test_id,
                    test[0],
                    validator.id,
                )
                if ok:
                    alive.append(test_id)
        else:
            alive = [test_id for test_id in test_ids if test_id in tests]
    finally:
        if vprog is not None:
            release(vprog)

    if not alive:
        return _batch_blank("ok")

    # 阶段 2：构建 solver，标程求解；非 AC 的行到此短路。
    # 求解产物落临时目录，判定阶段直接按路径 copy_in，避免把全部输出攒在内存里
    try:
        sriver, sprog = _prepare(solver.language, solver.code)
    except (RiverError, OSError) as exc:
        return _batch_blank("error", f"{type(exc).__name__}: {exc}")
    if isinstance(sprog, BuildFailure):
        return _build_failed("solver", sprog)
    events.publish(
        "test_batch", run_id, "progress", {"stage": "build", "asset": "solver"}
    )

    outputs: dict[int, Path] = {}
    try:
        with tempfile.TemporaryDirectory(prefix="dsh-batch-") as temporary:
            # 阶段 2：标程求解；非 AC 的行到此短路。special 模式下 AC 的输出落临时目录，
            # 供判定阶段按路径 copy_in，避免把全部输出攒在内存里
            for index, test_id in enumerate(alive, start=1):
                _run_stage_solve(
                    run_id,
                    sriver,
                    sprog,
                    LANGUAGES[solver.language],
                    solver.id,
                    special,
                    limits,
                    index,
                    len(alive),
                    test_id,
                    tests[test_id][0],
                    tests[test_id][1],
                    Path(temporary),
                    outputs,
                )

            if special and outputs:
                # 阶段 3：构建 checker，逐点判定（只判求解通过的行）；
                # 必须在同一个临时目录作用域内：输出文件只在这个目录存活
                try:
                    criver, cprog = _prepare(checker.language, checker.code)
                except (RiverError, OSError) as exc:
                    return _batch_blank("error", f"{type(exc).__name__}: {exc}")
                if isinstance(cprog, BuildFailure):
                    return _build_failed("checker", cprog)
                events.publish(
                    "test_batch",
                    run_id,
                    "progress",
                    {"stage": "build", "asset": "checker"},
                )
                try:
                    for index, test_id in enumerate(outputs, start=1):
                        _run_stage_check(
                            run_id,
                            criver,
                            cprog,
                            LANGUAGES[checker.language],
                            checker.id,
                            limits,
                            index,
                            len(outputs),
                            test_id,
                            tests[test_id],
                            outputs[test_id],
                        )
                finally:
                    release(cprog)
    finally:
        release(sprog)
    return _batch_blank("ok")


def _prepare(language: str, code: str) -> tuple[River, Program | BuildFailure]:
    """构建一个资产，返回 (river, program)；环境问题抛 RiverError / OSError。"""
    spec = LANGUAGES[language]
    river = get_river(spec.key)
    return river, get_or_build(river, spec, code)


def _build_failed(label: str, failure: BuildFailure) -> dict:
    """资产构建失败：整批 failed，附编译日志；行的结论保持原状。"""
    result = _batch_blank("failed", f"{label} build failed")
    result["build"] = {
        "asset": label,
        "status": failure.status.value,
        "log": failure.log,
        "time_ms": failure.cpu_time_ms,
        "memory_bytes": failure.memory_bytes,
    }
    return result


def _stage_event(
    run_id: str, stage: str, index: int, total: int, test_id: int, fields: dict
) -> None:
    """发一个批量进度事件；fields 与 tests 表字段同名，前端按行合并。"""
    events.publish(
        "test_batch",
        run_id,
        "progress",
        {
            "stage": stage,
            "index": index,
            "total": total,
            "test_id": test_id,
            "fields": fields,
        },
    )


def _run_stage_validate(
    run_id: str,
    river: River,
    program: Program,
    limits: Limits,
    index: int,
    total: int,
    test_id: int,
    in_path: str,
    validator_id: int,
) -> bool:
    """校验一个测试点：exit 0 即合法；单点环境问题记不通过后继续。返回该点是否存活。"""
    try:
        result = run(river, program, Path(in_path), limits=limits)
    except OSError as exc:
        logger.warning(f"测试点 {test_id} 校验执行失败：{exc}")
        _write_result(test_id, _conclusion(False, validator_id, None, None, None, None))
        _stage_event(
            run_id,
            "validate",
            index,
            total,
            test_id,
            {"validated": False, "validator_id": validator_id},
        )
        return False
    ok = result.exit_code == 0
    # 外键 + false 即失败信号，与单点流水线同语义；validator 不留 stdout
    validator_out = {"validator_stderr": keep_output(result.stderr)}
    _write_result(
        test_id,
        _conclusion(ok, validator_id, None, None, None, None) | validator_out,
    )
    _stage_event(
        run_id,
        "validate",
        index,
        total,
        test_id,
        {"validated": ok, "validator_id": validator_id, **validator_out},
    )
    return ok


def _run_stage_solve(
    run_id: str,
    river: River,
    program: Program,
    spec,
    solver_id: int,
    special: bool,
    limits: Limits,
    index: int,
    total: int,
    test_id: int,
    in_path: str,
    ans_path: str,
    temporary: Path,
    outputs: dict[int, Path],
) -> None:
    """标程求解一个测试点：非 AC 即短路；AC 时 special 模式把输出落临时目录供判定阶段使用，
    标准赛制直接内置宽松比较完成判定。"""
    try:
        result = run(river, program, Path(in_path), limits=limits)
    except OSError as exc:
        logger.warning(f"测试点 {test_id} 求解执行失败：{exc}")
        _write_result(test_id, _conclusion(None, None, False, solver_id, None, None))
        _stage_event(
            run_id,
            "solve",
            index,
            total,
            test_id,
            {"solved": False, "solver_id": solver_id},
        )
        return
    solver_out = {
        "solver_stdout": keep_output(result.stdout),
        "solver_stderr": keep_output(result.stderr),
    }
    if judge(result, spec) is not Verdict.ACCEPTED:
        _write_result(
            test_id,
            _conclusion(None, None, False, solver_id, None, None) | solver_out,
        )
        _stage_event(
            run_id,
            "solve",
            index,
            total,
            test_id,
            {"solved": False, "solver_id": solver_id, **solver_out},
        )
        return
    _write_result(
        test_id, _conclusion(None, None, True, solver_id, None, None) | solver_out
    )
    _stage_event(
        run_id,
        "solve",
        index,
        total,
        test_id,
        {"solved": True, "solver_id": solver_id, **solver_out},
    )
    if special:
        out_path = temporary / f"{test_id}.out"
        out_path.write_bytes(result.stdout or b"")
        outputs[test_id] = out_path
        return
    # 标准赛制没有独立判定阶段：宽松比对后直接写 checked
    checked = compare(result.stdout or b"", Path(ans_path).read_bytes(), strict=False)
    _write_result(test_id, _conclusion(None, None, None, None, checked, None))
    _stage_event(run_id, "check", index, total, test_id, {"checked": checked})


def _run_stage_check(
    run_id: str,
    criver: River,
    cprog: Program,
    spec,
    checker_id: int,
    limits: Limits,
    index: int,
    total: int,
    test_id: int,
    paths: tuple[str, str],
    out_path: Path,
) -> None:
    """判定一个测试点：checker 已由调用方构建好，这里只执行判定并回写结论。"""
    try:
        checked, checker_out = _exec_checker(
            criver,
            cprog,
            spec,
            Path(paths[0]),
            Path(paths[1]),
            out_path.read_bytes(),
            limits,
        )
    except OSError as exc:
        logger.warning(f"测试点 {test_id} 判定执行失败：{exc}")
        checked = False
        checker_out = {}
    _write_result(
        test_id, _conclusion(None, None, None, None, checked, checker_id) | checker_out
    )
    _stage_event(
        run_id,
        "check",
        index,
        total,
        test_id,
        {"checked": checked, "checker_id": checker_id, **checker_out},
    )


def _batch_blank(status: str = "ok", error: str = "") -> dict:
    return {"status": status, "error": error}


def _write_status(directory: Path, result: dict) -> None:
    """原子写 status.json；失败只记日志（目录被删 / 磁盘写满），任务照常结束。"""
    result["finished_at"] = datetime.now(UTC).isoformat()
    temporary = directory / f".{_STATUS_NAME}.tmp"
    try:
        temporary.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        os.replace(temporary, directory / _STATUS_NAME)
    except OSError:
        logger.exception(f"写 {directory / _STATUS_NAME} 失败")
