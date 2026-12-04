from sqlalchemy import JSON, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from distributary.core.db import Base, TimestampMixin


class Problem(TimestampMixin, Base):
    __tablename__ = "problems"
    __table_args__ = (UniqueConstraint("user_id", "display_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    display_id: Mapped[str] = mapped_column(String(64), index=True)
    title: Mapped[str] = mapped_column(String(128))
    description: Mapped[str] = mapped_column(Text, default="")
    # 单位：毫秒 / KiB
    time_limit: Mapped[int] = mapped_column(default=1000)
    memory_limit: Mapped[int] = mapped_column(default=65536)
    input_description: Mapped[str] = mapped_column(Text, default="")
    output_description: Mapped[str] = mapped_column(Text, default="")
    hint: Mapped[str] = mapped_column(Text, default="")
    # html / markdown / plain / latex
    format: Mapped[str] = mapped_column(String(16), default="markdown")
    # standard / special（special judge）
    mode: Mapped[str] = mapped_column(String(16), default="standard")
    # acm / oi
    style: Mapped[str] = mapped_column(String(16), default="acm")


class Test(TimestampMixin, Base):
    __tablename__ = "tests"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    in_path: Mapped[str] = mapped_column(String(256))
    ans_path: Mapped[str] = mapped_column(String(256))
    # 单位：字节
    in_size: Mapped[int] = mapped_column(default=0)
    ans_size: Mapped[int] = mapped_column(default=0)
    score: Mapped[int] = mapped_column(default=0)
    problem_id: Mapped[int] = mapped_column(
        ForeignKey("problems.id", ondelete="CASCADE"), index=True
    )
    verified: Mapped[bool] = mapped_column(default=False)
    pretest: Mapped[bool] = mapped_column(default=False)
    sample: Mapped[bool] = mapped_column(default=False)
    # 创建来源：manual（网页编辑）/ upload（文件上传）/ generator
    source: Mapped[str] = mapped_column(String(16), default="manual")


class Generator(TimestampMixin, Base):
    __tablename__ = "generators"

    id: Mapped[int] = mapped_column(primary_key=True)
    language: Mapped[str] = mapped_column(String(32))
    code: Mapped[str] = mapped_column(Text)
    problem_id: Mapped[int] = mapped_column(
        ForeignKey("problems.id", ondelete="CASCADE"), index=True
    )
    # 最近一次执行的 GeneratorRun.id；普通整数列、不做外键（与 generator_runs.generator_id 成环）
    last_run_id: Mapped[int | None] = mapped_column(default=None)


class GeneratorRun(TimestampMixin, Base):
    """一次 Generator 执行：构建结果 + 请求快照；逐 case 的结果见 GeneratorRunCase。"""

    __tablename__ = "generator_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    problem_id: Mapped[int] = mapped_column(
        ForeignKey("problems.id", ondelete="CASCADE"), index=True
    )
    generator_id: Mapped[int] = mapped_column(
        ForeignKey("generators.id", ondelete="CASCADE"), index=True
    )
    # pending / running / done / error
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    # 全部 case 都成功；结束后才有值
    ok: Mapped[bool | None] = mapped_column(default=None)
    # 仅构建失败时为 COMPILE_ERROR，成功或未到该阶段为 None
    build_status: Mapped[str | None] = mapped_column(String(32), default=None)
    build_log: Mapped[str] = mapped_column(Text, default="")
    build_time_ms: Mapped[int] = mapped_column(default=0)
    build_memory_bytes: Mapped[int] = mapped_column(default=0)
    # 环境类错误：评测机故障 / broker 不可达 / stale
    error: Mapped[str] = mapped_column(Text, default="")
    # 请求快照 list[GeneratorCase]；整体重新赋值才会落库，不要原地 append
    cases: Mapped[list[dict]] = mapped_column(JSON, default=list)


class GeneratorRunCase(TimestampMixin, Base):
    """一次 Generator 执行里单个 case 的结果；生成的输入全文只存在这里。"""

    __tablename__ = "generator_run_cases"
    __table_args__ = (UniqueConstraint("run_id", "index"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("generator_runs.id", ondelete="CASCADE"), index=True
    )
    # run 内的序号，与 GeneratorRun.cases 的位置一致
    index: Mapped[int] = mapped_column()
    args: Mapped[str] = mapped_column(String(1024))
    seed: Mapped[int] = mapped_column()
    verdict: Mapped[str] = mapped_column(String(32))
    # generator 的 stdout（UTF-8）；失败的 case 为 None
    input: Mapped[str | None] = mapped_column(Text, default=None)
    # 单位：字节
    in_size: Mapped[int] = mapped_column(default=0)
    # wall
    time_ms: Mapped[int] = mapped_column(default=0)
    cpu_time_ms: Mapped[int] = mapped_column(default=0)
    memory_bytes: Mapped[int] = mapped_column(default=0)
    exit_code: Mapped[int | None] = mapped_column(default=None)
    signal: Mapped[int | None] = mapped_column(default=None)
    # river 的 error
    message: Mapped[str] = mapped_column(Text, default="")
    # 前 8 KiB
    stderr: Mapped[str] = mapped_column(Text, default="")


class Validator(TimestampMixin, Base):
    __tablename__ = "validators"

    id: Mapped[int] = mapped_column(primary_key=True)
    language: Mapped[str] = mapped_column(String(32))
    code: Mapped[str] = mapped_column(Text)
    problem_id: Mapped[int] = mapped_column(
        ForeignKey("problems.id", ondelete="CASCADE"), index=True
    )


class Solver(TimestampMixin, Base):
    __tablename__ = "solvers"

    id: Mapped[int] = mapped_column(primary_key=True)
    language: Mapped[str] = mapped_column(String(32))
    code: Mapped[str] = mapped_column(Text)
    problem_id: Mapped[int] = mapped_column(
        ForeignKey("problems.id", ondelete="CASCADE"), index=True
    )
    standard: Mapped[bool] = mapped_column(default=False)
    expected: Mapped[str] = mapped_column(String(32), default="ACCEPTED")
    # 最近一次执行的 SolverRun.id；普通整数列、不做外键（与 solver_runs.solver_id 成环）
    last_run_id: Mapped[int | None] = mapped_column(default=None)


class SolverRun(TimestampMixin, Base):
    """一次 Solver 执行：构建 + 逐测试点运行的结果快照。"""

    __tablename__ = "solver_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    problem_id: Mapped[int] = mapped_column(
        ForeignKey("problems.id", ondelete="CASCADE"), index=True
    )
    solver_id: Mapped[int] = mapped_column(
        ForeignKey("solvers.id", ondelete="CASCADE"), index=True
    )
    # pending / running / done / error
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    # expected 是否满足；结束后才有值
    ok: Mapped[bool | None] = mapped_column(default=None)
    # 仅构建失败时为 COMPILE_ERROR，成功或未到该阶段为 None
    build_status: Mapped[str | None] = mapped_column(String(32), default=None)
    build_log: Mapped[str] = mapped_column(Text, default="")
    build_time_ms: Mapped[int] = mapped_column(default=0)
    build_memory_bytes: Mapped[int] = mapped_column(default=0)
    # 环境类错误：评测机故障 / broker 不可达 / stale
    error: Mapped[str] = mapped_column(Text, default="")
    # list[SolverTestResult]；整体重新赋值才会落库，不要原地 append
    results: Mapped[list[dict]] = mapped_column(JSON, default=list)


class Checker(TimestampMixin, Base):
    __tablename__ = "checkers"

    id: Mapped[int] = mapped_column(primary_key=True)
    language: Mapped[str] = mapped_column(String(32))
    code: Mapped[str] = mapped_column(Text)
    problem_id: Mapped[int] = mapped_column(
        ForeignKey("problems.id", ondelete="CASCADE"), index=True
    )


class User(TimestampMixin, Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(128))
