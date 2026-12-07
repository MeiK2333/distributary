from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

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
    # 列表页摘要：testdata_count 是全部测试点数，testdata_passed 是通过全部流程的数
    # （有 validator 则需 validated 通过，否则跳过；solved 通过；checked 通过）
    testdata_count: int = 0
    testdata_passed: int = 0
    # 四类资源要求已编译通过才算可用（Checker 在标准赛制下恒可用）
    mode: JudgeMode = "standard"
    generator: bool = False
    validator: bool = False
    solver: bool = False
    checker: bool = False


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
    template: bool | None = None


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
    # 模板题标记只在题目详情里可见，列表摘要不关心
    template: bool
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
    generator_id: int | None
    validator_id: int | None
    solver_id: int | None
    checker_id: int | None
    pretest: bool
    sample: bool
    # NULL = 未执行
    validated: bool | None
    solved: bool | None
    checked: bool | None
    source: TestSource
    created_at: datetime
    updated_at: datetime


class TestPage(BaseModel):
    items: list[TestOut]
    total: int
    page: int
    page_size: int


class TestExecuteOut(BaseModel):
    task_id: str


# ---- Tests 批量执行：逐行结论进 tests 表，批次终态只落 run 目录的 status.json ----


class TestExecuteAllOut(BaseModel):
    run_id: str
    # 提交时刻的测试点快照（按 id 升序），本批只跑这些
    test_ids: list[int]


class TestBatchRunOut(BaseModel):
    run_id: str
    status: Literal["ok", "failed", "error", "incomplete"]
    error: str = ""
    finished_at: datetime | None = None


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


class TestDiagnosticsOut(BaseModel):
    """单个测试点各执行阶段最近一次的运行诊断（stdout / stderr 各截前 8 KiB）。

    空串 = 未执行或该阶段不产生输出；来源外键与结论字段一起返回，便于前端标注。
    """

    model_config = ConfigDict(from_attributes=True)

    generator_id: int | None
    validator_id: int | None
    solver_id: int | None
    checker_id: int | None
    generator_stdout: str
    generator_stderr: str
    validator_stdout: str
    validator_stderr: str
    solver_stdout: str
    solver_stderr: str
    checker_stdout: str
    checker_stderr: str


# Generator / Validator / Checker 三类代码资源共用同一结构
class CodeAssetOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    language: str
    code: str
    problem_id: int
    # 编译校验结果（异步校验接入前恒为未编译）
    compiled: bool
    stdout: str
    stderr: str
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


# Solver 比其他代码资源多一个 standard 字段
class SolverOut(CodeAssetOut):
    standard: bool
    expected: str


class SolverPage(BaseModel):
    items: list[SolverOut]
    total: int
    page: int
    page_size: int


class SolverCreate(CodeAssetCreate):
    standard: bool = False
    expected: str = "AC"


class SolverUpdate(CodeAssetUpdate):
    standard: bool | None = None
    expected: str | None = None


# ---- Generator 执行：结果只落在本地目录（.in 文件 + result.json），不进库 ----


class GeneratorCaseIn(BaseModel):
    # 前端按「名称前缀 + 模板 + 数量」渲染后逐行给出；名字与命令行都以提交内容为准
    name: str = Field(min_length=1, max_length=128)
    # 整条命令行，seed 由用户自己写在里面
    args: str = Field(default="", max_length=4096)


class GeneratorRunCreate(BaseModel):
    # 组数上限在视图层校验（要读 settings，且要返回 400 而不是 422）
    cases: list[GeneratorCaseIn]


class GeneratorBuildOut(BaseModel):
    status: str | None = None
    log: str = ""
    time_ms: int = 0
    memory_bytes: int = 0


# ---- Generator 生成：产出直接入库成 tests 行（source="generator"），run 目录只放
# params.json（请求参数）与 status.json（批次终态），不落 .in 预览文件 ----


class GeneratorRunStartOut(BaseModel):
    run_id: str
    # 提交时刻的参数快照，case 的入库名字就是 index 的字符串形式
    cases: list[GeneratorCaseIn]


class GeneratorRunCaseOut(BaseModel):
    index: int
    args: str = ""
    name: str = ""
    test_id: int | None = None
    # 生成阶段单组的结论：ACCEPTED / 各类失败判定 / CONFLICT（重名）/ None（未执行到）
    verdict: str | None = None
    in_size: int = 0
    time_ms: int = 0
    cpu_time_ms: int = 0
    memory_bytes: int = 0
    exit_code: int | None = None
    signal: int | None = None
    message: str = ""
    stderr: str = ""


class GeneratorRunStatusOut(BaseModel):
    run_id: str
    status: Literal["ok", "failed", "error", "incomplete"]
    error: str = ""
    # 构建结果与 Validator 执行同构，复用 GeneratorBuildOut
    build: GeneratorBuildOut = Field(default_factory=GeneratorBuildOut)
    cases: list[GeneratorRunCaseOut] = Field(default_factory=list)
    finished_at: datetime | None = None


# ---- Validator 执行：结果只落在本地目录（result.json），不进库 ----


class ValidatorRunCreate(BaseModel):
    # 要校验的测试点 id 快照（弹窗里列出的全部），必须属于该题目
    test_ids: list[int]


class ValidatorCaseOut(BaseModel):
    test_id: int
    name: str = ""
    verdict: str | None = None
    time_ms: int = 0
    cpu_time_ms: int = 0
    memory_bytes: int = 0
    exit_code: int | None = None
    signal: int | None = None
    message: str = ""
    stderr: str = ""


class ValidatorRunOut(BaseModel):
    run_id: str
    status: Literal["ok", "failed", "error", "incomplete"]
    error: str = ""
    # 构建结果与 Generator 执行同构，复用 GeneratorBuildOut
    build: GeneratorBuildOut = Field(default_factory=GeneratorBuildOut)
    cases: list[ValidatorCaseOut] = Field(default_factory=list)
    finished_at: datetime | None = None


class AttachmentOut(BaseModel):
    # 不含磁盘路径，路径纯属内部实现，不对外暴露
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    size: int
    content_type: str
    created_at: datetime
    updated_at: datetime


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
    username: str
