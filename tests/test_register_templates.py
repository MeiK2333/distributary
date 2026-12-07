"""模板题复制：注册后自动获得全部模板题的一份拷贝（api/views/templates.py）。"""

from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker

from distributary.api.views.auth import register
from distributary.core.config import settings
from distributary.core.db import Base, _enable_foreign_keys
from distributary.core.models import Generator, Problem, User
from distributary.core.models import Test as DbTest
from distributary.core.schemas import UserCreate


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine("sqlite://")
    event.listen(engine, "connect", _enable_foreign_keys)
    Base.metadata.create_all(engine)
    with sessionmaker(
        bind=engine, autoflush=False, expire_on_commit=False
    )() as session:
        yield session


@pytest.fixture
def template_problem(db: Session, tmp_path: Path) -> Problem:
    """一道模板题：含已编译 generator 与一个带文件、带结论的测试点。"""
    problem = Problem(
        user_id=_user(db, "owner").id,
        display_id="1000",
        title="t",
        template=True,
    )
    db.add(problem)
    db.flush()
    generator = Generator(
        language="python", code="print(1)", problem_id=problem.id, compiled=True
    )
    db.add(generator)
    db.flush()
    in_path = Path(settings.testdata_dir) / f"{problem.id}-1.in"
    ans_path = Path(settings.testdata_dir) / f"{problem.id}-1.ans"
    in_path.write_text("1 2", encoding="utf-8")
    ans_path.write_text("3", encoding="utf-8")
    db.add(
        DbTest(
            name="1",
            in_path=str(in_path),
            ans_path=str(ans_path),
            in_size=in_path.stat().st_size,
            ans_size=ans_path.stat().st_size,
            problem_id=problem.id,
            generator_id=generator.id,
            source="generator",
            generator_stdout="gen-out",
            generator_stderr="gen-err",
        )
    )
    db.commit()
    return problem


def _user(db: Session, username: str) -> User:
    user = User(username=username, password_hash="x")
    db.add(user)
    db.flush()
    return user


def test_register_copies_template_problems(
    db: Session, template_problem: Problem, tmp_path: Path
) -> None:
    user = register(
        UserCreate(username="newuser", password="123456"),
        db,
    )

    copies = db.scalars(select(Problem).where(Problem.user_id == user.id)).all()
    assert len(copies) == 1
    copy = copies[0]
    # 元数据一致，模板标记不跟着复制
    assert (copy.display_id, copy.title, copy.template) == ("1000", "t", False)

    # 代码资源：编译状态与代码一并继承
    generators = db.scalars(
        select(Generator).where(Generator.problem_id == copy.id)
    ).all()
    assert [g.compiled for g in generators] == [True]

    # 测试点：文件按新题目 id 重新落盘，结论与诊断输出一起复制
    tests = db.scalars(select(DbTest).where(DbTest.problem_id == copy.id)).all()
    assert len(tests) == 1
    test = tests[0]
    assert (test.validated, test.solved, test.checked) == (None, None, None)
    assert (test.generator_stdout, test.generator_stderr) == ("gen-out", "gen-err")
    assert Path(test.in_path).is_file() and Path(test.ans_path).is_file()
    assert Path(test.in_path).parent == Path(settings.testdata_dir) / str(copy.id)
    assert Path(test.in_path).read_text(encoding="utf-8") == "1 2"

    # 模板本体不受影响
    assert template_problem.template is True


def test_register_without_templates_gets_nothing(db: Session) -> None:
    register(UserCreate(username="plain", password="123456"), db)
    user = db.scalar(select(User).where(User.username == "plain"))
    assert user is not None
    assert db.scalars(select(Problem).where(Problem.user_id == user.id)).all() == []
