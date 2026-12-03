from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

DisplayFormat = Literal["html", "markdown", "plain", "latex"]
JudgeMode = Literal["standard", "special"]
JudgeStyle = Literal["acm", "oi"]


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
