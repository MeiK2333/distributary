import json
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
from distributary.core.models import Problem, Solver, User, Validator

# Test 模型换别名导入：以 Test 开头的名字会被 pytest 当成测试类去收集
from distributary.core.models import Test as DbTest

# 别名导入：testexec_* 会被 pytest 当成测试函数收集
from distributary.core.paths import (
    testexec_dir as _testexec_dir,
)
from distributary.core.paths import (
    testexec_run_dir as _testexec_run_dir,
)

_BATCH = "/problems/{display_id}/tests/execute-all"


class _Task:
    """假 execute_all_tests：记录投递的 (args, task_id)。"""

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
def seeded(db: Session) -> tuple[User, Problem, list[DbTest]]:
    user = User(username="u", password_hash="x")
    db.add(user)
    db.flush()
    problem = Problem(user_id=user.id, display_id="A", title="t")
    db.add(problem)
    db.flush()
    tests = []
    for index in (2, 1):  # 故意乱序插入，验证快照按 id 升序
        test = DbTest(
            name=str(index),
            in_path=f"/data/{index}.in",
            ans_path=f"/data/{index}.ans",
            problem_id=problem.id,
        )
        tests.append(test)
        db.add(test)
    db.commit()
    return user, problem, tests


def _add_assets(
    db: Session,
    problem: Problem,
    *,
    validator_compiled: bool = True,
    solver_compiled: bool = True,
) -> None:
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
    db.commit()


@pytest.fixture
def task(monkeypatch: pytest.MonkeyPatch):
    def make() -> _Task:
        fake = _Task()
        monkeypatch.setattr(test_executions, "execute_all_tests", fake)
        return fake

    return make


def _endpoint(path: str, method: str):
    for route in test_executions.batch_router.routes:
        if route.path == path and method in route.methods:
            return route.endpoint
    raise AssertionError(f"route not found: {method} {path}")


def _start(user: User, db: Session) -> Any:
    return _endpoint(_BATCH, "POST")("A", user, db)


def test_start_returns_202_and_dispatches(
    db: Session,
    seeded: tuple[User, Problem, list[DbTest]],
    task,
) -> None:
    user, problem, tests = seeded
    _add_assets(db, problem)
    fake = task()

    out = _start(user, db)

    assert len(out.run_id) == 32
    uuid.UUID(out.run_id)  # 是合法的 uuid hex
    # 快照按 id 升序，与插入顺序无关
    assert out.test_ids == sorted(test.id for test in tests)
    # 消息体只带 (problem_id, test_ids)，状态全在库里
    assert fake.calls == [([problem.id, out.test_ids], out.run_id)]
    # 全部行的执行字段被重置
    for test in tests:
        refreshed = db.get(DbTest, test.id)
        assert refreshed.validated is None
        assert refreshed.solved is None
        assert refreshed.checked is None


def test_start_allows_missing_validator_but_rejects_uncompiled(
    db: Session,
    seeded: tuple[User, Problem, list[DbTest]],
    task,
) -> None:
    user, problem, _tests = seeded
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
    out = _start(user, db)
    assert fake.calls == [([problem.id, out.test_ids], out.run_id)]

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
    with pytest.raises(HTTPException) as exc:
        _start(user, db)
    assert exc.value.status_code == 400


def test_start_rejects_uncompiled_solver(
    db: Session,
    seeded: tuple[User, Problem, list[DbTest]],
    task,
) -> None:
    user, problem, _tests = seeded
    _add_assets(db, problem, solver_compiled=False)
    fake = task()

    with pytest.raises(HTTPException) as exc:
        _start(user, db)

    assert exc.value.status_code == 400
    assert fake.calls == []


def test_start_rejects_problem_without_tests(
    db: Session,
    seeded: tuple[User, Problem, list[DbTest]],
    task,
) -> None:
    user, problem, tests = seeded
    _add_assets(db, problem)
    for test in tests:
        db.delete(test)
    db.commit()
    fake = task()

    with pytest.raises(HTTPException) as exc:
        _start(user, db)

    assert exc.value.status_code == 400
    assert fake.calls == []


def test_start_reports_unavailable_queue(
    db: Session,
    seeded: tuple[User, Problem, list[DbTest]],
    task,
) -> None:
    user, problem, _tests = seeded
    _add_assets(db, problem)
    fake = task()
    fake.error = OperationalError()

    with pytest.raises(HTTPException) as exc:
        _start(user, db)

    assert exc.value.status_code == 503
    # 失败时不留 run 目录
    assert not _testexec_dir(problem.id).exists() or not any(
        _testexec_dir(problem.id).iterdir()
    )


def test_get_run_incomplete_then_ok(
    db: Session,
    seeded: tuple[User, Problem, list[DbTest]],
    task,
) -> None:
    user, problem, _tests = seeded
    _add_assets(db, problem)
    task()

    out = _start(user, db)
    run_id = out.run_id

    # status.json 还没写出来：incomplete
    state = _endpoint(_BATCH + "/{run_id}", "GET")("A", run_id, user, db)
    assert state.status == "incomplete"

    # worker 写出终态后返回结论
    directory = _testexec_run_dir(problem.id, run_id)
    directory.mkdir(parents=True, exist_ok=True)
    directory.joinpath("status.json").write_text(
        json.dumps({"status": "ok", "error": "", "finished_at": "2026-01-01T00:00:00"}),
        encoding="utf-8",
    )
    state = _endpoint(_BATCH + "/{run_id}", "GET")("A", run_id, user, db)
    assert state.status == "ok"
    assert state.finished_at is not None


def test_get_run_rejects_unknown_run(
    db: Session,
    seeded: tuple[User, Problem, list[DbTest]],
    task,
) -> None:
    user, problem, _tests = seeded
    _add_assets(db, problem)
    task()

    with pytest.raises(HTTPException) as exc:
        _endpoint(_BATCH + "/{run_id}", "GET")("A", "z" * 32, user, db)

    assert exc.value.status_code == 404


def test_get_run_rejects_foreign_problem(
    db: Session,
    seeded: tuple[User, Problem, list[DbTest]],
    task,
) -> None:
    user, problem, _tests = seeded
    _add_assets(db, problem)
    other = Problem(user_id=user.id, display_id="B", title="t")
    db.add(other)
    db.commit()
    task()

    out = _start(user, db)
    # 题目 A 的 run，用题目 B 的 display_id 查：404
    with pytest.raises(HTTPException) as exc:
        _endpoint(_BATCH + "/{run_id}", "GET")("B", out.run_id, user, db)

    assert exc.value.status_code == 404
