from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from distributary.core.verdict import Verdict

DisplayFormat = Literal["html", "markdown", "plain", "latex"]
JudgeMode = Literal["standard", "special"]
JudgeStyle = Literal["acm", "oi"]
TestSource = Literal["manual", "upload", "generator"]


class ProblemCreate(BaseModel):
    display_id: str = Field(max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
    title: str = Field(max_length=128)
    description: str = ""
    time_limit: int = Field(default=1000, gt=0, description="毫秒")
    memory_limit: int = Field(default=65536, gt=0, description="KiB")
    input_description: str = ""
    output_description: str = ""
    hint: str = ""
    format: DisplayFormat = "markdown"
    mode: JudgeMode = "standard"
    style: JudgeStyle = "acm"


class ProblemBrief(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    display_id: str
    title: str


class ProblemPage(BaseModel):
    items: list[ProblemBrief]
    total: int
    page: int
    page_size: int


class ProblemUpdate(BaseModel):
    display_id: str | None = Field(
        default=None, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$"
    )
    title: str | None = Field(default=None, max_length=128)
    description: str | None = None
    time_limit: int | None = Field(default=None, gt=0, description="毫秒")
    memory_limit: int | None = Field(default=None, gt=0, description="KiB")
    input_description: str | None = None
    output_description: str | None = None
    hint: str | None = None
    format: DisplayFormat | None = None
    mode: JudgeMode | None = None
    style: JudgeStyle | None = None


class ProblemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    display_id: str
    title: str
    description: str
    time_limit: int
    memory_limit: int
    input_description: str
    output_description: str
    hint: str
    format: DisplayFormat
    mode: JudgeMode
    style: JudgeStyle
    created_at: datetime
    updated_at: datetime


class TestOut(BaseModel):
    # 不含 in_path / ans_path，路径纯属内部实现，不对外暴露
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    in_size: int
    ans_size: int
    score: int
    verified: bool
    pretest: bool
    sample: bool
    source: TestSource
    created_at: datetime
    updated_at: datetime


class TestPage(BaseModel):
    items: list[TestOut]
    total: int
    page: int
    page_size: int


class TestCreate(BaseModel):
    name: str = Field(max_length=128)
    input: str = ""
    output: str = ""


class TestUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=128)
    input: str | None = None
    output: str | None = None
    sample: bool | None = None
    pretest: bool | None = None


class SampleOut(BaseModel):
    id: int
    name: str
    input: str
    output: str


class TestContentOut(BaseModel):
    input: str
    output: str


# Generator / Validator / Checker 三类代码资源共用同一结构
class CodeAssetOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    language: str
    code: str
    problem_id: int
    created_at: datetime
    updated_at: datetime


class CodeAssetPage(BaseModel):
    items: list[CodeAssetOut]
    total: int
    page: int
    page_size: int


class CodeAssetCreate(BaseModel):
    language: str = Field(min_length=1, max_length=32)
    code: str


class CodeAssetUpdate(BaseModel):
    language: str | None = Field(default=None, min_length=1, max_length=32)
    code: str | None = None


# Solver 的 expected 允许取值：Verdict 去掉对 solver 没有意义的两个
SOLVER_EXPECTED_VALUES: frozenset[str] = frozenset(
    v.value for v in Verdict if v not in (Verdict.COMPILE_ERROR, Verdict.SYSTEM_ERROR)
)

# Solver / Generator 执行的通用状态
RunStatus = Literal["pending", "running", "done", "error"]


class SolverTestResult(BaseModel):
    test_id: int
    name: str
    verdict: Verdict
    matched: bool
    # 与非空 .ans 做了比对
    compared: bool = False
    # wall
    time_ms: int
    cpu_time_ms: int
    memory_bytes: int
    exit_code: int | None = None
    signal: int | None = None
    # river 的 error
    message: str = ""
    # 前 8 KiB
    stderr: str = ""


class SolverRunBrief(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    status: RunStatus
    ok: bool | None
    build_status: Verdict | None
    updated_at: datetime


class SolverRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    solver_id: int
    problem_id: int
    status: RunStatus
    ok: bool | None
    build_status: Verdict | None
    build_log: str
    build_time_ms: int
    build_memory_bytes: int
    error: str
    results: list[SolverTestResult]
    created_at: datetime
    updated_at: datetime


# Solver 比其他代码资源多 standard / expected / last_run 三个字段
class SolverOut(CodeAssetOut):
    standard: bool
    expected: Verdict
    # 最近一次执行；由视图按 last_run_id 查出后填入
    last_run: SolverRunBrief | None = None


class SolverPage(BaseModel):
    items: list[SolverOut]
    total: int
    page: int
    page_size: int


class SolverCreate(CodeAssetCreate):
    standard: bool = False
    expected: str = "ACCEPTED"


class SolverUpdate(CodeAssetUpdate):
    standard: bool | None = None
    expected: str | None = Field(default=None, min_length=1)


class GeneratorCase(BaseModel):
    # 传给 generator 的命令行参数（seed 由平台追加在末位）
    args: str = Field(default="", max_length=1024)
    # 留空则由后端随机补齐
    seed: int | None = Field(default=None, ge=0, lt=1 << 31)


class GeneratorRunCreate(BaseModel):
    cases: list[GeneratorCase] = Field(min_length=1, max_length=100)


class GeneratorCaseResult(BaseModel):
    """run 详情里的 case 结果；不含输入全文，轮询不带大文本。"""

    model_config = ConfigDict(from_attributes=True)

    index: int
    args: str
    seed: int
    verdict: Verdict
    # generator 输出的字节数
    in_size: int = 0
    # wall
    time_ms: int
    cpu_time_ms: int
    memory_bytes: int
    exit_code: int | None = None
    signal: int | None = None
    # river 的 error
    message: str = ""
    # 前 8 KiB
    stderr: str = ""


class GeneratorCaseInputOut(BaseModel):
    input: str


class GeneratorRunBrief(BaseModel):
    """generator 列表里的最近一次执行摘要；状态在 generators 的 run 列上。"""

    batch: int
    status: RunStatus
    ok: bool | None
    build_status: Verdict | None
    updated_at: datetime


class GeneratorRunOut(BaseModel):
    """generator 当前这一次执行：状态来自 generators 的 run 列，cases / results 来自 case 行。"""

    batch: int
    generator_id: int
    problem_id: int
    status: RunStatus
    ok: bool | None
    build_status: Verdict | None
    build_log: str
    build_time_ms: int
    build_memory_bytes: int
    error: str
    # 本批次的全部 case（seed 补齐后的实际请求）
    cases: list[GeneratorCase]
    # 已跑完的 case 结果，按 index 排序；不含输入全文
    results: list[GeneratorCaseResult]
    created_at: datetime
    updated_at: datetime


class GeneratorOut(CodeAssetOut):
    # 最近一次执行；从未执行为 None，由视图按 generators 的 run 列填入
    last_run: GeneratorRunBrief | None = None


class GeneratorPage(BaseModel):
    items: list[GeneratorOut]
    total: int
    page: int
    page_size: int


class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    password: str = Field(min_length=6, max_length=128)


class UserLogin(BaseModel):
    username: str
    password: str


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    created_at: datetime


class TokenOut(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_at: datetime
