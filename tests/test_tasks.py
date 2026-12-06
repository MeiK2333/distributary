import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from distributary.api.views import tasks
from distributary.core.db import Base, _enable_foreign_keys
from distributary.core.models import Problem, User, Validator

# Test 模型换别名导入：以 Test 开头的名字会被 pytest 当成测试类去收集
from distributary.core.models import Test as DbTest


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


def _test_lookup(db: Session, user: User, test_id: int, display_id: str = "A") -> dict:
    return tasks._test_snapshot(db, user, display_id, test_id)


def test_test_snapshot_unfinished(
    db: Session, seeded: tuple[User, Problem, DbTest]
) -> None:
    user, _problem, test = seeded

    out = _test_lookup(db, user, test.id)

    assert out["finished"] is False
    assert out["snapshot"]["validated"] is None


def test_test_snapshot_finished_semantics(
    db: Session, seeded: tuple[User, Problem, DbTest]
) -> None:
    user, _problem, test = seeded

    # 短路语义：validated=false 即结束；validated+solved 走到 false 结束；三段全有结论结束
    test.validated = False
    out = _test_lookup(db, user, test.id)
    assert out["finished"] is True

    test.validated, test.solved = True, False
    out = _test_lookup(db, user, test.id)
    assert out["finished"] is True

    test.validated, test.solved, test.checked = True, True, True
    out = _test_lookup(db, user, test.id)
    assert out["finished"] is True

    test.checked = None
    out = _test_lookup(db, user, test.id)
    assert out["finished"] is False


def test_test_snapshot_rejects_foreign_test(
    db: Session, seeded: tuple[User, Problem, DbTest]
) -> None:
    user, _problem, test = seeded

    with pytest.raises(HTTPException) as exc:
        _test_lookup(db, user, test.id, display_id="B")

    assert exc.value.status_code == 404


def test_test_snapshot_rejects_missing_test(
    db: Session, seeded: tuple[User, Problem, DbTest]
) -> None:
    user, _problem, _test = seeded

    with pytest.raises(HTTPException) as exc:
        _test_lookup(db, user, 999)

    assert exc.value.status_code == 404


def test_asset_snapshot_rejects_unknown_kind(
    db: Session, seeded: tuple[User, Problem, DbTest]
) -> None:
    user, _problem, _test = seeded

    with pytest.raises(HTTPException) as exc:
        tasks._asset_snapshot(db, user, "A", "widget", 1)

    assert exc.value.status_code == 404


def test_asset_snapshot_unfinished_when_idle(
    db: Session, seeded: tuple[User, Problem, DbTest]
) -> None:
    """从未编译过（compiled=False、无 stderr）的旧数据不算已结束，客户端可继续等编译。"""
    from distributary.core.models import Solver

    user, problem, _test = seeded
    solver = Solver(language="python", code="print(1)", problem_id=problem.id)
    db.add(solver)
    db.commit()

    out = tasks._asset_snapshot(db, user, "A", "solver", solver.id)

    assert out == {"snapshot": {"compiled": False, "stderr": ""}, "finished": False}


def test_run_snapshot_incomplete_then_result(
    db: Session, seeded: tuple[User, Problem, DbTest], tmp_path: Path
) -> None:
    from distributary.core.models import Validator
    from distributary.core.paths import validator_run_dir

    user, problem, _test = seeded
    validator = Validator(language="python", code="print(1)", problem_id=problem.id)
    db.add(validator)
    db.commit()
    run_id = "a" * 32
    directory = validator_run_dir(problem.id, validator.id, run_id)
    directory.mkdir(parents=True)

    out = tasks._run_snapshot(db, user, "A", validator.id, run_id)
    assert out["finished"] is False
    assert out["snapshot"]["status"] == "incomplete"

    (directory / "result.json").write_text(
        json.dumps({"status": "ok", "cases": []}), encoding="utf-8"
    )
    out = tasks._run_snapshot(db, user, "A", validator.id, run_id)
    assert out["finished"] is True
    assert out["snapshot"]["status"] == "ok"


def test_run_snapshot_rejects_bad_run_id(
    db: Session, seeded: tuple[User, Problem, DbTest]
) -> None:
    from distributary.core.models import Validator

    user, problem, _test = seeded
    validator = Validator(language="python", code="print(1)", problem_id=problem.id)
    db.add(validator)
    db.commit()

    with pytest.raises(HTTPException) as exc:
        tasks._run_snapshot(db, user, "A", validator.id, "../escape")

    assert exc.value.status_code == 404
