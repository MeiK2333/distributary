# 模板题复制：Problem.template = True 的题目在新用户注册时整份复制一份归新用户。
#
# 复制范围：题目元数据、四类代码资源（编译结论一并继承——产物缓存按内容哈希去重，
# 缓存丢失时 worker 会自动重建）、测试点（.in / .ans 文件按新题目 id 落盘）连同
# 执行结论与诊断输出、附件（文件按新附件 id 落盘）。display_id 保持不变，
# 唯一约束是 (user_id, display_id)，不同用户之间互不冲突。

import shutil
from pathlib import Path

from loguru import logger
from sqlalchemy import select
from sqlalchemy.orm import Session

from distributary.core.config import settings
from distributary.core.models import (
    Attachment,
    Checker,
    Generator,
    Problem,
    Solver,
    Test,
    User,
    Validator,
)
from distributary.core.paths import attachment_dir


def copy_template_problems(db: Session, user: User) -> None:
    """给刚注册的用户复制全部模板题；单题失败不影响其他题，也不阻断注册本身。"""
    templates = db.scalars(select(Problem).where(Problem.template.is_(True))).all()
    for problem in templates:
        try:
            _copy_problem(db, problem, user)
            db.commit()
        except Exception:  # noqa: BLE001 - 复制失败只记日志，账号照常可用
            db.rollback()
            logger.opt(exception=True).warning(
                f"模板题 {problem.display_id} 复制给 {user.username} 失败"
            )


def _copy_problem(db: Session, problem: Problem, user: User) -> None:
    copy = Problem(
        user_id=user.id,
        display_id=problem.display_id,
        title=problem.title,
        description=problem.description,
        time_limit=problem.time_limit,
        memory_limit=problem.memory_limit,
        input_description=problem.input_description,
        output_description=problem.output_description,
        hint=problem.hint,
        format=problem.format,
        mode=problem.mode,
        style=problem.style,
    )
    db.add(copy)
    db.flush()

    # 代码资源：旧 id -> 新 id 的映射，供测试点的来源外键使用
    asset_map: dict[int, int] = {}
    for model in (Generator, Validator, Solver, Checker):
        for asset in db.scalars(select(model).where(model.problem_id == problem.id)):
            row = model(
                language=asset.language,
                code=asset.code,
                problem_id=copy.id,
                compiled=asset.compiled,
                stdout=asset.stdout,
                stderr=asset.stderr,
                **(
                    {"standard": asset.standard, "expected": asset.expected}
                    if model is Solver
                    else {}
                ),
            )
            db.add(row)
            db.flush()
            asset_map[asset.id] = row.id

    # 测试点：文件按新题目 id 重新落盘，结论 / 诊断输出 / 来源外键一起复制
    for test in db.scalars(select(Test).where(Test.problem_id == problem.id)):
        db.add(
            Test(
                name=test.name,
                in_path=str(_copy_testdata_file(copy.id, test.in_path)),
                ans_path=str(_copy_testdata_file(copy.id, test.ans_path)),
                in_size=test.in_size,
                ans_size=test.ans_size,
                score=test.score,
                problem_id=copy.id,
                generator_id=asset_map.get(test.generator_id),
                validator_id=asset_map.get(test.validator_id),
                solver_id=asset_map.get(test.solver_id),
                checker_id=asset_map.get(test.checker_id),
                pretest=test.pretest,
                sample=test.sample,
                validated=test.validated,
                solved=test.solved,
                checked=test.checked,
                generator_stdout=test.generator_stdout,
                generator_stderr=test.generator_stderr,
                validator_stdout=test.validator_stdout,
                validator_stderr=test.validator_stderr,
                solver_stdout=test.solver_stdout,
                solver_stderr=test.solver_stderr,
                checker_stdout=test.checker_stdout,
                checker_stderr=test.checker_stderr,
                source=test.source,
            )
        )

    # 附件：先 flush 拿到新 id，文件按新附件 id 落盘
    for attachment in db.scalars(
        select(Attachment).where(Attachment.problem_id == problem.id)
    ):
        row = Attachment(
            name=attachment.name,
            size=attachment.size,
            content_type=attachment.content_type,
            problem_id=copy.id,
        )
        db.add(row)
        db.flush()
        source = attachment_dir(problem.id, attachment.id) / attachment.name
        target_dir = attachment_dir(copy.id, row.id)
        target_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target_dir / attachment.name)


def _copy_testdata_file(problem_id: int, source: str) -> Path:
    src = Path(source)
    base = Path(settings.testdata_dir).expanduser() / str(problem_id)
    base.mkdir(parents=True, exist_ok=True)
    target = base / src.name
    shutil.copy2(src, target)
    return target
