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

from distributary.api.views import code_assets, generator_runs
from distributary.core.config import settings
from distributary.core.db import Base, _enable_foreign_keys
from distributary.core.models import Generator, Problem, User
from distributary.core.paths import generator_dir, generator_run_dir
from distributary.core.schemas import GeneratorFileOut, GeneratorRunCreate

_RUNS = "/problems/{display_id}/generator/{generator_id}/runs"
_RUN = f"{_RUNS}/{{run_id}}"
_INPUT = f"{_RUNS}/{{run_id}}/cases/{{index}}/input"
_GENERATOR = "/problems/{display_id}/generator/{item_id}"


class _Task:
    """假 run_generator：记录投递的 (args, task_id)，可按需往 run 目录写结果。"""

    def __init__(self, problem_id: int, generator_id: int) -> None:
        self.calls: list[tuple[list, str]] = []
        self.result: dict | None = None  # 投递后立刻写进 run 目录的 result.json
        self.inputs: dict[int, bytes] = {}  # 投递后立刻写进 run 目录的 .in
        self.error: BaseException | None = None
        self._problem_id = problem_id
        self._generator_id = generator_id

    def apply_async(self, args: list, task_id: str) -> None:
        if self.error is not None:
            raise self.error
        self.calls.append((args, task_id))
        directory = generator_run_dir(self._problem_id, self._generator_id, task_id)
        for index, data in self.inputs.items():
            (directory / f"{index}.in").write_bytes(data)
        if self.result is not None:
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
                "index": 1,
                "args": "1",
                "verdict": "ACCEPTED",
                "in_size": 4,
                "time_ms": 2,
                "cpu_time_ms": 1,
                "memory_bytes": 3,
                "exit_code": 0,
                "signal": None,
                "message": "",
                "stderr": "",
            }
        ],
        "total_bytes": 4,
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
def seed(db: Session) -> tuple[User, Problem, Generator]:
    user = User(username="u", password_hash="x")
    db.add(user)
    db.flush()
    problem = Problem(user_id=user.id, display_id="A", title="t")
    db.add(problem)
    db.flush()
    generator = Generator(language="python", code="print(1)", problem_id=problem.id)
    db.add(generator)
    db.commit()
    return user, problem, generator


@pytest.fixture
def task(monkeypatch: pytest.MonkeyPatch):
    def make(problem_id: int, generator_id: int) -> _Task:
        fake = _Task(problem_id, generator_id)
        monkeypatch.setattr(generator_runs, "run_generator", fake)
        return fake

    return make


def _endpoint(path: str, method: str):
    for route in generator_runs.router.routes:
        if route.path == path and method in route.methods:
            return route.endpoint
    raise AssertionError(f"route not found: {method} {path}")


def _start(user: User, db: Session, generator_id: int, *args: str):
    payload = GeneratorRunCreate(cases=[{"args": arg} for arg in args])
    return _endpoint(_RUNS, "POST")("A", generator_id, payload, user, db)


def _make_run(problem_id: int, generator_id: int, run_id: str, **files: Any) -> Path:
    directory = generator_run_dir(problem_id, generator_id, run_id)
    directory.mkdir(parents=True)
    for name, data in files.items():
        (directory / name).write_bytes(data)
    return directory


def test_start_run_returns_the_result(
    db: Session,
    seed: tuple[User, Problem, Generator],
    task,
) -> None:
    user, problem, generator = seed
    fake = task(problem.id, generator.id)
    fake.result = _result()
    fake.inputs = {1: b"one\n"}

    out = _start(user, db, generator.id, "1", "2")

    assert len(out.run_id) == 32
    # 消息体只有 (generator_id, cases)，seed 由用户在命令行里写
    assert fake.calls == [([generator.id, [{"args": "1"}, {"args": "2"}]], out.run_id)]
    assert out.status == "ok"
    assert out.error == ""
    assert [case.verdict for case in out.cases] == ["ACCEPTED"]
    assert out.cases[0].args == "1"
    assert out.files == [GeneratorFileOut(index=1, size=4)]
    assert out.total_bytes == 4
    assert out.finished_at is not None


def test_start_run_times_out(
    monkeypatch: pytest.MonkeyPatch,
    db: Session,
    seed: tuple[User, Problem, Generator],
    task,
) -> None:
    user, problem, generator = seed
    monkeypatch.setattr(settings, "generator_run_timeout_seconds", 0)
    task(problem.id, generator.id)

    with pytest.raises(HTTPException) as exc:
        _start(user, db, generator.id, "1")

    assert exc.value.status_code == 504
    run_id = exc.value.detail["run_id"]
    assert len(run_id) == 32
    # 任务仍在执行：run 目录留着，结果之后出现在里面
    assert generator_run_dir(problem.id, generator.id, run_id).is_dir()


@pytest.mark.parametrize("count", [0, 3])
def test_start_run_rejects_bad_case_count(
    monkeypatch: pytest.MonkeyPatch,
    db: Session,
    seed: tuple[User, Problem, Generator],
    task,
    count: int,
) -> None:
    user, problem, generator = seed
    monkeypatch.setattr(settings, "generator_run_case_limit", 2)
    fake = task(problem.id, generator.id)

    with pytest.raises(HTTPException) as exc:
        _start(user, db, generator.id, *["1"] * count)

    assert exc.value.status_code == 400
    assert fake.calls == []


def test_start_run_rejects_unparsable_command_line(
    db: Session,
    seed: tuple[User, Problem, Generator],
    task,
) -> None:
    user, problem, generator = seed
    fake = task(problem.id, generator.id)

    with pytest.raises(HTTPException) as exc:
        _start(user, db, generator.id, '"unclosed')

    assert exc.value.status_code == 400
    assert fake.calls == []


def test_start_run_reports_broker_unavailable(
    db: Session,
    seed: tuple[User, Problem, Generator],
    task,
) -> None:
    user, problem, generator = seed
    fake = task(problem.id, generator.id)
    fake.error = OperationalError("broker down")

    with pytest.raises(HTTPException) as exc:
        _start(user, db, generator.id, "1")

    assert exc.value.status_code == 503
    assert exc.value.detail == "task queue unavailable"
    # 没投出去就不该留下空的 run 目录
    assert list(generator_dir(problem.id, generator.id).iterdir()) == []


def test_start_run_sweeps_expired_runs(
    monkeypatch: pytest.MonkeyPatch,
    db: Session,
    seed: tuple[User, Problem, Generator],
    task,
) -> None:
    user, problem, generator = seed
    monkeypatch.setattr(settings, "generator_run_keep_seconds", 60)
    fake = task(problem.id, generator.id)
    fake.result = _result()
    old = _make_run(problem.id, generator.id, "a" * 32)
    stale = os.stat(old).st_mtime - 3600
    os.utime(old, (stale, stale))

    out = _start(user, db, generator.id, "1")

    assert not old.exists()
    assert generator_run_dir(problem.id, generator.id, out.run_id).is_dir()


def test_start_run_hides_other_users_problem(
    db: Session,
    seed: tuple[User, Problem, Generator],
    task,
) -> None:
    _, problem, generator = seed
    other = User(username="other", password_hash="x")
    db.add(other)
    db.commit()
    fake = task(problem.id, generator.id)

    with pytest.raises(HTTPException) as exc:
        _endpoint(_RUNS, "POST")(
            "A", generator.id, GeneratorRunCreate(cases=[{"args": "1"}]), other, db
        )

    assert exc.value.status_code == 404
    assert fake.calls == []


def test_list_runs_reads_the_directory(
    db: Session,
    seed: tuple[User, Problem, Generator],
) -> None:
    user, problem, generator = seed
    older = _make_run(problem.id, generator.id, "a" * 32, **{"1.in": b"one\n"})
    newer = _make_run(
        problem.id,
        generator.id,
        "b" * 32,
        **{"2.in": b"two", "result.json": json.dumps(_result()).encode()},
    )
    os.utime(older, (1000, 1000))
    os.utime(newer, (2000, 2000))
    base = generator_dir(problem.id, generator.id)
    (base / "stray.txt").write_text("x", encoding="utf-8")
    (base / "not-a-run-id").mkdir()

    items = _endpoint(_RUNS, "GET")("A", generator.id, user, db)

    assert [item.run_id for item in items] == ["b" * 32, "a" * 32]
    assert items[0].completed is True
    assert items[0].files == [GeneratorFileOut(index=2, size=3)]
    assert items[0].total_bytes == 3
    assert items[1].completed is False
    assert items[1].files == [GeneratorFileOut(index=1, size=4)]


def test_list_runs_is_empty_without_directory(
    db: Session,
    seed: tuple[User, Problem, Generator],
) -> None:
    user, _, generator = seed

    assert _endpoint(_RUNS, "GET")("A", generator.id, user, db) == []


def test_get_run_reports_incomplete(
    db: Session,
    seed: tuple[User, Problem, Generator],
) -> None:
    user, problem, generator = seed
    _make_run(problem.id, generator.id, "a" * 32, **{"1.in": b"one\n"})

    out = _endpoint(_RUN, "GET")("A", generator.id, "a" * 32, user, db)

    assert out.status == "incomplete"
    assert out.cases == []
    assert out.files == [GeneratorFileOut(index=1, size=4)]
    assert out.total_bytes == 4


def test_get_run_reads_result_json(
    db: Session,
    seed: tuple[User, Problem, Generator],
) -> None:
    user, problem, generator = seed
    _make_run(
        problem.id,
        generator.id,
        "a" * 32,
        **{"1.in": b"one\n", "result.json": json.dumps(_result("failed")).encode()},
    )

    out = _endpoint(_RUN, "GET")("A", generator.id, "a" * 32, user, db)

    assert out.status == "failed"
    assert out.cases[0].verdict == "ACCEPTED"
    assert out.build.status is None


@pytest.mark.parametrize("run_id", ["c" * 32, "..", "../" + "a" * 32, "A" * 32])
def test_get_run_unknown_is_404(
    db: Session,
    seed: tuple[User, Problem, Generator],
    run_id: str,
) -> None:
    user, _, generator = seed

    with pytest.raises(HTTPException) as exc:
        _endpoint(_RUN, "GET")("A", generator.id, run_id, user, db)

    assert exc.value.status_code == 404


def test_case_input_is_truncated(
    db: Session,
    seed: tuple[User, Problem, Generator],
) -> None:
    user, problem, generator = seed
    big = b"x" * (64 << 10) + b"tail"
    _make_run(problem.id, generator.id, "a" * 32, **{"1.in": b"abc\n", "2.in": big})

    small = _endpoint(_INPUT, "GET")("A", generator.id, "a" * 32, 1, user, db)
    large = _endpoint(_INPUT, "GET")("A", generator.id, "a" * 32, 2, user, db)

    assert (small.input, small.truncated, small.size) == ("abc\n", False, 4)
    assert large.truncated is True
    assert large.size == len(big)
    assert len(large.input) == 64 << 10


@pytest.mark.parametrize("index", [0, 3, -1])
def test_case_input_missing_is_404(
    db: Session,
    seed: tuple[User, Problem, Generator],
    index: int,
) -> None:
    user, problem, generator = seed
    _make_run(problem.id, generator.id, "a" * 32, **{"1.in": b"abc\n"})

    with pytest.raises(HTTPException) as exc:
        _endpoint(_INPUT, "GET")("A", generator.id, "a" * 32, index, user, db)

    assert exc.value.status_code == 404


def test_delete_run_removes_the_directory(
    db: Session,
    seed: tuple[User, Problem, Generator],
) -> None:
    user, problem, generator = seed
    directory = _make_run(problem.id, generator.id, "a" * 32, **{"1.in": b"one\n"})

    _endpoint(_RUN, "DELETE")("A", generator.id, "a" * 32, user, db)

    assert not directory.exists()
    with pytest.raises(HTTPException) as exc:
        _endpoint(_RUN, "DELETE")("A", generator.id, "a" * 32, user, db)
    assert exc.value.status_code == 404


def test_deleting_generator_removes_run_files(
    db: Session,
    seed: tuple[User, Problem, Generator],
) -> None:
    user, problem, generator = seed
    _make_run(problem.id, generator.id, "a" * 32, **{"1.in": b"one\n"})
    # 用真实的路由装配（含 on_delete 回调），而不是自己再拼一遍
    delete = next(
        route.endpoint
        for included in code_assets.router.routes
        for route in included.original_router.routes
        if route.path == _GENERATOR and "DELETE" in route.methods
    )

    delete("A", generator.id, user, db)

    assert db.scalar(select(Generator).where(Generator.id == generator.id)) is None
    assert not generator_dir(problem.id, generator.id).exists()
