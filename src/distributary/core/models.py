from sqlalchemy import ForeignKey, String, Text, UniqueConstraint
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
    # 模板题：新用户注册时自动整份复制一份归新用户（api/views/templates.py）
    template: Mapped[bool] = mapped_column(default=False)


class StageOutputMixin:
    """各执行阶段（generator / validator / solver / checker）最近一次运行的诊断输出。

    stdout / stderr 各截前 8 KiB 存库（截断在 worker 侧完成）；空串 = 未执行或该阶段
    不产生输出（validator 不留 stdout，恒为空串）。提交执行时与结论字段一起重置。
    """

    generator_stdout: Mapped[str] = mapped_column(Text, default="")
    generator_stderr: Mapped[str] = mapped_column(Text, default="")
    validator_stdout: Mapped[str] = mapped_column(Text, default="")
    validator_stderr: Mapped[str] = mapped_column(Text, default="")
    solver_stdout: Mapped[str] = mapped_column(Text, default="")
    solver_stderr: Mapped[str] = mapped_column(Text, default="")
    checker_stdout: Mapped[str] = mapped_column(Text, default="")
    checker_stderr: Mapped[str] = mapped_column(Text, default="")


class Test(StageOutputMixin, TimestampMixin, Base):
    __tablename__ = "tests"
    __table_args__ = (UniqueConstraint("problem_id", "name"),)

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
    # 来源：由哪个 generator / validator / solver / checker 产出或确认，可为空
    generator_id: Mapped[int | None] = mapped_column(
        ForeignKey("generators.id", ondelete="SET NULL")
    )
    validator_id: Mapped[int | None] = mapped_column(
        ForeignKey("validators.id", ondelete="SET NULL")
    )
    solver_id: Mapped[int | None] = mapped_column(
        ForeignKey("solvers.id", ondelete="SET NULL")
    )
    checker_id: Mapped[int | None] = mapped_column(
        ForeignKey("checkers.id", ondelete="SET NULL")
    )
    pretest: Mapped[bool] = mapped_column(default=False)
    sample: Mapped[bool] = mapped_column(default=False)
    # 三类结论：validator 校验通过 / solver 求解产出 / checker 判定通过。
    # NULL = 未执行（提交执行时重置），true / false = 该步结论；来源外键指向本次使用的资源
    validated: Mapped[bool | None] = mapped_column(default=None)
    solved: Mapped[bool | None] = mapped_column(default=None)
    checked: Mapped[bool | None] = mapped_column(default=None)
    # 创建来源：manual（网页编辑）/ upload（文件上传）/ generator
    source: Mapped[str] = mapped_column(String(16), default="manual")


class CompileResultMixin:
    """编译校验的落库结果：保存代码后置为未编译，编译由后台异步完成（待实现）。"""

    compiled: Mapped[bool] = mapped_column(default=False)
    # 编译 stdout / stderr
    stdout: Mapped[str] = mapped_column(Text, default="")
    stderr: Mapped[str] = mapped_column(Text, default="")


class Generator(CompileResultMixin, TimestampMixin, Base):
    __tablename__ = "generators"
    # 每题最多一个 generator
    __table_args__ = (UniqueConstraint("problem_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    language: Mapped[str] = mapped_column(String(32))
    code: Mapped[str] = mapped_column(Text)
    problem_id: Mapped[int] = mapped_column(
        ForeignKey("problems.id", ondelete="CASCADE"), index=True
    )


class Validator(CompileResultMixin, TimestampMixin, Base):
    __tablename__ = "validators"
    # 每题最多一个 validator
    __table_args__ = (UniqueConstraint("problem_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    language: Mapped[str] = mapped_column(String(32))
    code: Mapped[str] = mapped_column(Text)
    problem_id: Mapped[int] = mapped_column(
        ForeignKey("problems.id", ondelete="CASCADE"), index=True
    )


class Solver(CompileResultMixin, TimestampMixin, Base):
    __tablename__ = "solvers"

    id: Mapped[int] = mapped_column(primary_key=True)
    language: Mapped[str] = mapped_column(String(32))
    code: Mapped[str] = mapped_column(Text)
    problem_id: Mapped[int] = mapped_column(
        ForeignKey("problems.id", ondelete="CASCADE"), index=True
    )
    standard: Mapped[bool] = mapped_column(default=False)
    expected: Mapped[str] = mapped_column(String(32), default="AC")


class Checker(CompileResultMixin, TimestampMixin, Base):
    __tablename__ = "checkers"
    # 每题最多一个 checker
    __table_args__ = (UniqueConstraint("problem_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    language: Mapped[str] = mapped_column(String(32))
    code: Mapped[str] = mapped_column(Text)
    problem_id: Mapped[int] = mapped_column(
        ForeignKey("problems.id", ondelete="CASCADE"), index=True
    )


class Attachment(TimestampMixin, Base):
    __tablename__ = "attachments"
    # 同一题目的附件不允许重名，保证题面里的链接稳定
    __table_args__ = (UniqueConstraint("problem_id", "name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    # 单位：字节
    size: Mapped[int] = mapped_column(default=0)
    content_type: Mapped[str] = mapped_column(String(128), default="")
    problem_id: Mapped[int] = mapped_column(
        ForeignKey("problems.id", ondelete="CASCADE"), index=True
    )


class User(TimestampMixin, Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(128))
