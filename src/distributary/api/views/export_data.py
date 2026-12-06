import json
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from distributary.core.models import (
    Attachment,
    Checker,
    Generator,
    Problem,
    Solver,
    Test,
    Validator,
)
from distributary.core.paths import attachment_dir


@dataclass
class TestEntry:
    """单个测试点的导出素材：库字段 + 文件内容（缺失记 None）。"""

    name: str
    score: int
    sample: bool
    in_bytes: bytes | None
    ans_bytes: bytes | None


@dataclass
class ProblemData:
    """导出所需的全部题目素材：库里的元数据 + 磁盘上的文件内容。"""

    problem: Problem
    tests: list[TestEntry]  # 按 id 升序
    # 每题最多一项的三类资源，None = 未配置
    generator: Generator | None
    validator: Validator | None
    checker: Checker | None
    solvers: list[Solver]  # 按 id 升序
    # (name, bytes)，按 id 升序
    attachments: list[tuple[str, bytes]]

    @property
    def display_id(self) -> str:
        return self.problem.display_id


def read_file(path: Path) -> bytes | None:
    return path.read_bytes() if path.is_file() else None


def collect_problem_data(db: Session, problem: Problem) -> ProblemData:
    """读库 + 读文件，收集导出素材；磁盘文件缺失的内容记为 None。"""
    tests: list[TestEntry] = []
    for test in db.scalars(
        select(Test).where(Test.problem_id == problem.id).order_by(Test.id)
    ):
        tests.append(
            TestEntry(
                name=test.name,
                score=test.score,
                sample=test.sample,
                in_bytes=read_file(Path(test.in_path)),
                ans_bytes=read_file(Path(test.ans_path)),
            )
        )
    solvers = list(
        db.scalars(
            select(Solver).where(Solver.problem_id == problem.id).order_by(Solver.id)
        )
    )
    attachments: list[tuple[str, bytes]] = []
    for attachment in db.scalars(
        select(Attachment)
        .where(Attachment.problem_id == problem.id)
        .order_by(Attachment.id)
    ):
        content = read_file(attachment_dir(problem.id, attachment.id) / attachment.name)
        if content is not None:
            attachments.append((attachment.name, content))

    return ProblemData(
        problem=problem,
        tests=tests,
        generator=db.scalar(
            select(Generator).where(Generator.problem_id == problem.id)
        ),
        validator=db.scalar(
            select(Validator).where(Validator.problem_id == problem.id)
        ),
        checker=db.scalar(select(Checker).where(Checker.problem_id == problem.id)),
        solvers=solvers,
        attachments=attachments,
    )


def problem_meta(problem: Problem) -> dict:
    """problem.json 只保留 ProblemCreate 的字段集，结构与种子题的 problem.json 一致。"""
    return {
        "display_id": problem.display_id,
        "title": problem.title,
        "description": problem.description,
        "time_limit": problem.time_limit,
        "memory_limit": problem.memory_limit,
        "input_description": problem.input_description,
        "output_description": problem.output_description,
        "hint": problem.hint,
        "format": problem.format,
        "mode": problem.mode,
        "style": problem.style,
    }


def asset_extension(language: str) -> str:
    """代码资源的源文件扩展名（含点）；未注册语言落 .txt。"""
    from distributary.core.languages import file_extension

    return file_extension(language) or ".txt"


def yaml_str(value: str) -> str:
    """字符串转 YAML 双引号标量（JSON 字符串字面量是合法的 YAML 节点，转义语义一致）。"""
    return json.dumps(value, ensure_ascii=False)
