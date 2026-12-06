import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi import HTTPException
from kombu.exceptions import OperationalError
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from distributary.api.views import test_executions
from distributary.core.db import Base, _enable_foreign_keys
from distributary.core.models import Checker, Problem, Solver, User, Validator

# Test 模型换别名导入：以 Test 开头的名字会被 pytest 当成测试类去收集
from distributary.core.models import Test as DbTest

_EXECUTE = "/problems/{display_id}/tests/{test_id}/execute"


class _Task:
    """假 execute_test：记录投递的 (args, task_id)。"""

    def __init__(self) -> None:
        self.calls: list[tuple[list, str]] = []
        self.error: BaseException | None = None

    def apply_async(self, args: list, task_id: str) -> None:
        if self.error is not None:
            raise self.error
        self.calls.append((args, task_id))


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
def seeded(db: Session) -> tuple[User, Problem, DbTest]:
    user = User(username="u", password_hash="x")
    db.add(user)
    db.flush()
    problem = Problem(user_id=user.id, display_id="A", title="t")
    db.add(problem)
    db.flush()
    test = DbTest(
        name="1", in_path="/data/1.in", ans_path="/data/1.ans", problem_id=problem.id
    )
    db.add(test)
    db.commit()
    return user, problem, test


def _add_assets(
    db: Session,
    problem: Problem,
    *,
    mode: str = "standard",
    validator_compiled: bool = True,
    solver_compiled: bool = True,
    checker_compiled: bool = True,
    with_checker: bool = True,
) -> None:
    problem.mode = mode
    db.add(
        Validator(
            language="python",
            code="print(1)",
            problem_id=problem.id,
            compiled=validator_compiled,
        )
    )
    db.add(
        Solver(
            language="python",
            code="print(1)",
            problem_id=problem.id,
            standard=True,
            compiled=solver_compiled,
        )
    )
    if with_checker:
        db.add(
            Checker(
                language="python",
                code="print(1)",
                problem_id=problem.id,
                compiled=checker_compiled,
            )
        )
    db.commit()


@pytest.fixture
def task(monkeypatch: pytest.MonkeyPatch):
    def make() -> _Task:
        fake = _Task()
        monkeypatch.setattr(test_executions, "execute_test", fake)
        return fake

    return make


def _endpoint(path: str, method: str):
    for route in test_executions.router.routes:
        if route.path == path and method in route.methods:
            return route.endpoint
    raise AssertionError(f"route not found: {method} {path}")


def _start(user: User, db: Session, test_id: int) -> Any:
    return _endpoint(_EXECUTE, "POST")("A", test_id, user, db)


def test_start_returns_202_and_dispatches(
    db: Session,
    seeded: tuple[User, Problem, DbTest],
    task,
) -> None:
    user, problem, test = seeded
    _add_assets(db, problem)
    fake = task()

    out = _start(user, db, test.id)

    assert len(out.task_id) == 32
    uuid.UUID(out.task_id)  # 是合法的 uuid hex
    # 消息体只带 test_id，状态全在库里
    assert fake.calls == [([test.id], out.task_id)]


def test_start_allows_missing_validator_but_rejects_uncompiled(
    db: Session,
    seeded: tuple[User, Problem, DbTest],
    task,
) -> None:
    user, problem, test = seeded
    db.add(
        Solver(
            language="python",
            code="print(1)",
            problem_id=problem.id,
            standard=True,
            compiled=True,
        )
    )
    db.commit()
    fake = task()

    # validator 缺失：允许执行（跳过校验阶段）
    out = _start(user, db, test.id)
    assert fake.calls == [([test.id], out.task_id)]

    # validator 存在但未编译：仍拒绝
    db.add(
        Validator(
            language="python",
            code="print(1)",
            problem_id=problem.id,
            compiled=False,
        )
    )
    db.commit()
    fake2 = task()
    with pytest.raises(HTTPException) as exc:
        _start(user, db, test.id)
    assert exc.value.status_code == 400
    assert fake2.calls == []


def test_start_rejects_uncompiled_assets(
    db: Session,
    seeded: tuple[User, Problem, DbTest],
    task,
) -> None:
    user, problem, test = seeded
    _add_assets(db, problem, solver_compiled=False)
    fake = task()

    with pytest.raises(HTTPException) as exc:
        _start(user, db, test.id)

    assert exc.value.status_code == 400
    assert fake.calls == []


def test_start_rejects_standard_mode_checker_missing(
    db: Session,
    seeded: tuple[User, Problem, DbTest],
    task,
) -> None:
    """标准赛制不需要 checker：没有 checker 也能提交。"""
    user, problem, test = seeded
    _add_assets(db, problem, with_checker=False)
    fake = task()

    out = _start(user, db, test.id)

    assert len(fake.calls) == 1
    assert len(out.task_id) == 32


def test_start_requires_checker_for_special_mode(
    db: Session,
    seeded: tuple[User, Problem, DbTest],
    task,
) -> None:
    user, problem, test = seeded
    _add_assets(db, problem, mode="special", with_checker=False)
    fake = task()

    with pytest.raises(HTTPException) as exc:
        _start(user, db, test.id)

    assert exc.value.status_code == 400
    assert fake.calls == []


def test_start_requires_compiled_checker_for_special_mode(
    db: Session,
    seeded: tuple[User, Problem, DbTest],
    task,
) -> None:
    user, problem, test = seeded
    _add_assets(db, problem, mode="special", checker_compiled=False)
    fake = task()

    with pytest.raises(HTTPException) as exc:
        _start(user, db, test.id)

    assert exc.value.status_code == 400
    assert fake.calls == []


def test_start_rejects_foreign_test(
    db: Session,
    seeded: tuple[User, Problem, DbTest],
    task,
) -> None:
    user, problem, _test = seeded
    _add_assets(db, problem)
    other = Problem(user_id=user.id, display_id="B", title="t")
    db.add(other)
    db.flush()
    foreign = DbTest(
        name="1", in_path="/data/b.in", ans_path="/data/b.ans", problem_id=other.id
    )
    db.add(foreign)
    db.commit()
    fake = task()

    with pytest.raises(HTTPException) as exc:
        _start(user, db, foreign.id)

    assert exc.value.status_code == 404
    assert fake.calls == []


def test_start_reports_unavailable_queue(
    db: Session,
    seeded: tuple[User, Problem, DbTest],
    task,
) -> None:
    user, problem, test = seeded
    _add_assets(db, problem)
    fake = task()
    fake.error = OperationalError()

    with pytest.raises(HTTPException) as exc:
        _start(user, db, test.id)

    assert exc.value.status_code == 503
