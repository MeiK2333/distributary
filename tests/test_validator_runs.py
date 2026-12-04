import json
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import HTTPException
from kombu.exceptions import OperationalError
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker

from distributary.api.views import code_assets, validator_runs
from distributary.core.config import settings
from distributary.core.db import Base, _enable_foreign_keys
from distributary.core.models import Problem, User, Validator

# Test 模型换别名导入：以 Test 开头的名字会被 pytest 当成测试类去收集
from distributary.core.models import Test as DbTest
from distributary.core.paths import validator_dir, validator_run_dir
from distributary.core.schemas import ValidatorRunCreate

_RUNS = "/problems/{display_id}/validator/{validator_id}/runs"
_RUN = f"{_RUNS}/{{run_id}}"
_VALIDATOR = "/problems/{display_id}/validator/{item_id}"


class _Task:
    """假 run_validator：记录投递的 (args, task_id)，可按需往 run 目录写结果。"""

    def __init__(self, problem_id: int, validator_id: int) -> None:
        self.calls: list[tuple[list, str]] = []
        self.result: dict | None = None  # 投递后立刻写进 run 目录的 result.json
        self.error: BaseException | None = None
        self._problem_id = problem_id
        self._validator_id = validator_id

    def apply_async(self, args: list, task_id: str) -> None:
        if self.error is not None:
            raise self.error
        self.calls.append((args, task_id))
        if self.result is not None:
            directory = validator_run_dir(self._problem_id, self._validator_id, task_id)
            (directory / "result.json").write_text(
                json.dumps(self.result), encoding="utf-8"
            )


def _result(status: str = "ok") -> dict:
    return {
        "status": status,
        "error": "",
        "build": {"status": None, "log": "", "time_ms": 0, "memory_bytes": 0},
        "cases": [
            {
                "test_id": 1,
                "name": "1",
                "verdict": "ACCEPTED",
                "time_ms": 2,
                "cpu_time_ms": 1,
                "memory_bytes": 3,
                "exit_code": 0,
                "signal": None,
                "message": "",
                "stderr": "",
            }
        ],
        "finished_at": "2026-12-04T22:00:00+00:00",
    }


@pytest.fixture
def db() -> Iterator[Session]:
    """临时内存库；连接与 core.db 的生产连接一样开启 foreign_keys。"""
    engine = create_engine("sqlite://")
    event.listen(engine, "connect", _enable_foreign_keys)
    Base.metadata.create_all(engine)
    with sessionmaker(
        bind=engine, autoflush=False, expire_on_commit=False
    )() as session:
        yield session


@pytest.fixture
def seed(db: Session) -> tuple[User, Problem, Validator, list[DbTest]]:
    user = User(username="u", password_hash="x")
    db.add(user)
    db.flush()
    problem = Problem(user_id=user.id, display_id="A", title="t")
    db.add(problem)
    db.flush()
    validator = Validator(language="python", code="print(1)", problem_id=problem.id)
    db.add(validator)
    tests = [
        DbTest(
            name=str(index),
            in_path=f"/data/{index}.in",
            ans_path=f"/data/{index}.ans",
            problem_id=problem.id,
        )
        for index in (1, 2)
    ]
    db.add_all(tests)
    db.commit()
    return user, problem, validator, tests


@pytest.fixture
def task(monkeypatch: pytest.MonkeyPatch):
    def make(problem_id: int, validator_id: int) -> _Task:
        fake = _Task(problem_id, validator_id)
        monkeypatch.setattr(validator_runs, "run_validator", fake)
        return fake

    return make


def _endpoint(path: str, method: str):
    for route in validator_runs.router.routes:
        if route.path == path and method in route.methods:
            return route.endpoint
    raise AssertionError(f"route not found: {method} {path}")


def _start(user: User, db: Session, validator_id: int, *test_ids: int):
    payload = ValidatorRunCreate(test_ids=list(test_ids))
    return _endpoint(_RUNS, "POST")("A", validator_id, payload, user, db)


def _make_run(problem_id: int, validator_id: int, run_id: str, **files: Any) -> Path:
    directory = validator_run_dir(problem_id, validator_id, run_id)
    directory.mkdir(parents=True)
    for name, data in files.items():
        (directory / name).write_bytes(data)
    return directory


def test_start_run_returns_the_result(
    db: Session,
    seed: tuple[User, Problem, Validator, list[DbTest]],
    task,
) -> None:
    user, problem, validator, tests = seed
    fake = task(problem.id, validator.id)
    fake.result = _result()

    out = _start(user, db, validator.id, tests[0].id, tests[1].id)

    assert len(out.run_id) == 32
    # 消息体只有 (validator_id, test_ids)，测试点内容由 worker 自己从库里读
    assert fake.calls == [([validator.id, [tests[0].id, tests[1].id]], out.run_id)]
    assert out.status == "ok"
    assert out.error == ""
    assert [case.test_id for case in out.cases] == [1]
    assert out.cases[0].verdict == "ACCEPTED"
    assert out.finished_at is not None


def test_start_run_keeps_order_and_drops_duplicates(
    db: Session,
    seed: tuple[User, Problem, Validator, list[DbTest]],
    task,
) -> None:
    user, problem, validator, tests = seed
    fake = task(problem.id, validator.id)
    fake.result = _result()

    _start(user, db, validator.id, tests[1].id, tests[0].id, tests[1].id)

    assert fake.calls[0][0] == [validator.id, [tests[1].id, tests[0].id]]


def test_start_run_times_out(
    monkeypatch: pytest.MonkeyPatch,
    db: Session,
    seed: tuple[User, Problem, Validator, list[DbTest]],
    task,
) -> None:
    user, problem, validator, tests = seed
    monkeypatch.setattr(settings, "validator_run_timeout_seconds", 0)
    task(problem.id, validator.id)

    with pytest.raises(HTTPException) as exc:
        _start(user, db, validator.id, tests[0].id)

    assert exc.value.status_code == 504
    run_id = exc.value.detail["run_id"]
    assert len(run_id) == 32
    # 任务仍在执行：run 目录留着，结果之后出现在里面
    assert validator_run_dir(problem.id, validator.id, run_id).is_dir()


def test_start_run_rejects_empty_test_ids(
    db: Session,
    seed: tuple[User, Problem, Validator, list[DbTest]],
    task,
) -> None:
    user, problem, validator, _ = seed
    fake = task(problem.id, validator.id)

    with pytest.raises(HTTPException) as exc:
        _start(user, db, validator.id)

    assert exc.value.status_code == 400
    assert fake.calls == []
    assert not validator_dir(problem.id, validator.id).exists()


def test_start_run_rejects_foreign_test_ids(
    db: Session,
    seed: tuple[User, Problem, Validator, list[DbTest]],
    task,
) -> None:
    user, problem, validator, tests = seed
    other = Problem(user_id=user.id, display_id="B", title="t")
    db.add(other)
    db.flush()
    foreign = DbTest(
        name="1", in_path="/data/b.in", ans_path="/data/b.ans", problem_id=other.id
    )
    db.add(foreign)
    db.commit()
    fake = task(problem.id, validator.id)

    with pytest.raises(HTTPException) as exc:
        _start(user, db, validator.id, tests[0].id, foreign.id)

    assert exc.value.status_code == 400
    assert fake.calls == []


def test_start_run_rejects_too_many_tests(
    monkeypatch: pytest.MonkeyPatch,
    db: Session,
    seed: tuple[User, Problem, Validator, list[DbTest]],
    task,
) -> None:
    user, problem, validator, tests = seed
    monkeypatch.setattr(settings, "testdata_count_limit", 1)
    fake = task(problem.id, validator.id)

    with pytest.raises(HTTPException) as exc:
        _start(user, db, validator.id, tests[0].id, tests[1].id)

    assert exc.value.status_code == 400
    assert fake.calls == []


def test_start_run_reports_broker_unavailable(
    db: Session,
    seed: tuple[User, Problem, Validator, list[DbTest]],
    task,
) -> None:
    user, problem, validator, tests = seed
    fake = task(problem.id, validator.id)
    fake.error = OperationalError("broker down")

    with pytest.raises(HTTPException) as exc:
        _start(user, db, validator.id, tests[0].id)

    assert exc.value.status_code == 503
    assert exc.value.detail == "task queue unavailable"
    # 没投出去就不该留下空的 run 目录
    assert list(validator_dir(problem.id, validator.id).iterdir()) == []


def test_start_run_sweeps_expired_runs(
    monkeypatch: pytest.MonkeyPatch,
    db: Session,
    seed: tuple[User, Problem, Validator, list[DbTest]],
    task,
) -> None:
    user, problem, validator, tests = seed
    monkeypatch.setattr(settings, "validator_run_keep_seconds", 60)
    fake = task(problem.id, validator.id)
    fake.result = _result()
    old = _make_run(problem.id, validator.id, "a" * 32)
    stale = os.stat(old).st_mtime - 3600
    os.utime(old, (stale, stale))

    out = _start(user, db, validator.id, tests[0].id)

    assert not old.exists()
    assert validator_run_dir(problem.id, validator.id, out.run_id).is_dir()


def test_start_run_hides_other_users_problem(
    db: Session,
    seed: tuple[User, Problem, Validator, list[DbTest]],
    task,
) -> None:
    _, problem, validator, tests = seed
    other = User(username="other", password_hash="x")
    db.add(other)
    db.commit()
    fake = task(problem.id, validator.id)

    with pytest.raises(HTTPException) as exc:
        _endpoint(_RUNS, "POST")(
            "A", validator.id, ValidatorRunCreate(test_ids=[tests[0].id]), other, db
        )

    assert exc.value.status_code == 404
    assert fake.calls == []


def test_start_run_unknown_validator_is_404(
    db: Session,
    seed: tuple[User, Problem, Validator, list[DbTest]],
    task,
) -> None:
    user, problem, _, tests = seed
    fake = task(problem.id, 999)

    with pytest.raises(HTTPException) as exc:
        _start(user, db, 999, tests[0].id)

    assert exc.value.status_code == 404
    assert fake.calls == []


def test_get_run_reports_incomplete(
    db: Session,
    seed: tuple[User, Problem, Validator, list[DbTest]],
) -> None:
    user, problem, validator, _ = seed
    _make_run(problem.id, validator.id, "a" * 32)

    out = _endpoint(_RUN, "GET")("A", validator.id, "a" * 32, user, db)

    assert out.status == "incomplete"
    assert out.cases == []
    assert out.finished_at is None


def test_get_run_reads_result_json(
    db: Session,
    seed: tuple[User, Problem, Validator, list[DbTest]],
) -> None:
    user, problem, validator, _ = seed
    _make_run(
        problem.id,
        validator.id,
        "a" * 32,
        **{"result.json": json.dumps(_result("failed")).encode()},
    )

    out = _endpoint(_RUN, "GET")("A", validator.id, "a" * 32, user, db)

    assert out.status == "failed"
    assert out.cases[0].verdict == "ACCEPTED"
    assert out.build.status is None


@pytest.mark.parametrize("run_id", ["c" * 32, "..", "../" + "a" * 32, "A" * 32])
def test_get_run_unknown_is_404(
    db: Session,
    seed: tuple[User, Problem, Validator, list[DbTest]],
    run_id: str,
) -> None:
    user, _, validator, _ = seed

    with pytest.raises(HTTPException) as exc:
        _endpoint(_RUN, "GET")("A", validator.id, run_id, user, db)

    assert exc.value.status_code == 404


def test_deleting_validator_removes_run_files(
    db: Session,
    seed: tuple[User, Problem, Validator, list[DbTest]],
) -> None:
    user, problem, validator, _ = seed
    _make_run(problem.id, validator.id, "a" * 32, **{"result.json": b"{}"})
    # 用真实的路由装配（含 on_delete 回调），而不是自己再拼一遍
    delete = next(
        route.endpoint
        for included in code_assets.router.routes
        for route in included.original_router.routes
        if route.path == _VALIDATOR and "DELETE" in route.methods
    )

    delete("A", validator.id, user, db)

    assert db.scalar(select(Validator).where(Validator.id == validator.id)) is None
    assert not validator_dir(problem.id, validator.id).exists()
