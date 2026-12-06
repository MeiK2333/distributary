import tempfile
from pathlib import Path

from loguru import logger
from river import ExecResult, River
from sqlalchemy import select

from distributary.core import events
from distributary.core.db import SessionLocal
from distributary.core.languages import LANGUAGES
from distributary.core.models import Checker, Problem, Solver, Test, Validator
from distributary.core.verdict import Verdict
from distributary.worker.artifact_cache import get_or_build, release
from distributary.worker.checker import compare
from distributary.worker.runner import (
    BuildFailure,
    Limits,
    Program,
    judge,
    run,
    run_command,
)
from distributary.worker.sandbox import get_river

# testlib 的 checker 用 _wa / _pe / _fail 等非 0 退出码表示判定失败，这里只关心 0 与否
# testlib 的 validator 失败退出码（复用 validator.py 的约定）：仅用于文档说明


def execute(test_id: int) -> None:
    """对一个测试点执行「校验 → 求解 → 判定」，唯一的产物是 tests 表的字段。

    每步通过时同时回写对应的来源外键（validator_id / solver_id / checker_id）；
    失败时保留本次尝试到的外键（外键 + false 即失败信号），未执行到的步骤不动；
    不落任何结果文件。
    """
    with SessionLocal() as db:
        test = db.get(Test, test_id)
        if test is None:
            logger.info(f"test {test_id} 已删除，跳过执行")
            return
        problem = db.get(Problem, test.problem_id)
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
            and validator is not None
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
        _pipeline(snapshot)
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
    validator: Validator,
    solver: Solver,
    checker: Checker | None,
) -> dict | None:
    """收集执行所需的最小信息；资源未编译时返回 None。"""
    if not (validator.compiled and solver.compiled):
        return None
    if checker is not None and not checker.compiled:
        return None
    return {
        "test_id": test.id,
        "validator_id": validator.id,
        "solver_id": solver.id,
        "checker_id": checker.id if checker else None,
        "in_path": Path(test.in_path),
        "ans_path": Path(test.ans_path),
        "special": problem.mode == "special",
        "time_limit_ms": problem.time_limit,
        "memory_limit_kib": problem.memory_limit,
        "validator": (validator.language, validator.code),
        "solver": (solver.language, solver.code),
        "checker": (checker.language, checker.code) if checker else None,
    }


def _pipeline(snapshot: dict) -> dict:
    """逐级短路执行；每步结束立即把该步的结论与来源外键写库。"""
    # 每个资产用自己的语言对应的 River（rootfs），不能共用 validator 的
    river = get_river(LANGUAGES[snapshot["validator"][0]].key)
    limits = _problem_limits(snapshot)
    in_path: Path = snapshot["in_path"]
    test_id: int = snapshot["test_id"]
    # 标准赛制没有 checker，checker_id 保持 None
    checked_id = snapshot["checker_id"] if snapshot["special"] else None

    # 1. 校验输入：exit 0 即合法，否则（含 validator 自身故障）一律视为未通过
    vprog = _acquire(river, snapshot["validator"])
    try:
        v_result = run(river, vprog, in_path, limits=limits)
    finally:
        release(vprog)
    if v_result.exit_code != 0:
        # validator 试过但没通过：保留外键作为失败信号，后续步骤不执行
        _write_result(
            test_id,
            _conclusion(False, snapshot["validator_id"], None, None, None, None),
        )
        return
    # validator 通过的结论在库里要等 solver 一起写，事件这里先单独发一段，前端能实时看到第一节点变绿
    events.publish(
        "test",
        test_id,
        "progress",
        {"validated": True, "validator_id": snapshot["validator_id"]},
    )

    # 2. 标程求解：非 AC（TLE / MLE / RE / OLE）即未通过
    sriver = get_river(LANGUAGES[snapshot["solver"][0]].key)
    sprog = _acquire(sriver, snapshot["solver"])
    try:
        s_result = run(sriver, sprog, in_path, limits=limits)
        if judge(s_result, LANGUAGES[snapshot["solver"][0]]) is not Verdict.ACCEPTED:
            # checker 未执行到，不更新
            _write_result(
                test_id,
                _conclusion(
                    True,
                    snapshot["validator_id"],
                    False,
                    snapshot["solver_id"],
                    None,
                    None,
                ),
            )
            return
        _write_result(
            test_id,
            _conclusion(
                True, snapshot["validator_id"], True, snapshot["solver_id"], None, None
            ),
        )

        # 3. 判定：SPJ 走 checker（argv：输入 / 输出 / 标准答案），标准赛制内置宽松比较
        if snapshot["special"]:
            checked = _run_checker(snapshot, s_result, limits)
        else:
            expected = snapshot["ans_path"].read_bytes()
            checked = compare(s_result.stdout or b"", expected, strict=False)
        _write_result(test_id, _conclusion(None, None, None, None, checked, checked_id))
    finally:
        release(sprog)


def _acquire(river: River, asset: tuple[str, str]) -> Program:
    """从产物缓存拿（或新构建）一个 Program；用完 release，不删目录。"""
    spec = LANGUAGES[asset[0]]
    program = get_or_build(river, spec, asset[1])
    if isinstance(program, BuildFailure):
        # API 已确保编译通过，这里兜底（资产在提交后被改码且未重新编译）；
        # 缓存按内容哈希做 key，改码后 key 变化会重新构建，一般到不了这里
        raise TypeError(f"asset build failed: {asset[0]}")
    return program


def _run_checker(snapshot: dict, solver_result: ExecResult, limits: Limits) -> bool:
    checker = snapshot["checker"]
    if checker is None:  # special 但 checker 被并发删除
        return False
    spec = LANGUAGES[checker[0]]
    criver = get_river(spec.key)
    cprog = _acquire(criver, checker)
    try:
        with tempfile.TemporaryDirectory(prefix="dsh-exec-") as temporary:
            out_path = Path(temporary) / "output.txt"
            out_path.write_bytes(solver_result.stdout or b"")
            command = run_command(spec, limits)
            files = dict(cprog.files)
            files.update(
                {
                    "in.txt": snapshot["in_path"],
                    "out.txt": out_path,
                    "ans.txt": snapshot["ans_path"],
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
    finally:
        release(cprog)
    # river 的 AC 只表示 exit 0；checker 的判定结论就是退出码是否为 0
    return result.exit_code == 0


def _problem_limits(snapshot: dict) -> Limits:
    """用题目限额跑校验 / 求解 / 判定；stack 与 memory 同限。"""
    memory_bytes = snapshot["memory_limit_kib"] * 1024
    return Limits(
        wall_time_ms=snapshot["time_limit_ms"],
        cpu_time_ms=snapshot["time_limit_ms"],
        memory_bytes=memory_bytes,
        stack_bytes=memory_bytes,
    )


def _write_result(test_id: int, result: dict) -> None:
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
    event = "done" if fields.get("checked") is not None else "progress"
    events.publish("test", test_id, event, fields)
