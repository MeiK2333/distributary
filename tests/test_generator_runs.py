import json
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi import HTTPException
from kombu.exceptions import OperationalError
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from distributary.api.views import generator_runs
from distributary.core.config import settings
from distributary.core.db import Base, _enable_foreign_keys
from distributary.core.models import Checker, Generator, Problem, Solver, User

# 别名导入：Test 开头的名字会被 pytest 当成测试类去收集
from distributary.core.models import Test as DbTest
from distributary.core.paths import generator_run_dir as _run_dir


class _Task:
    """假 run_generator：记录投递的 (args, task_id)。"""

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
def seeded(db: Session) -> tuple[User, Problem, Generator]:
    user = User(username="u", password_hash="x")
    db.add(user)
    db.flush()
    problem = Problem(user_id=user.id, display_id="A", title="t")
    db.add(problem)
    db.flush()
    generator = Generator(
        language="python", code="print(1)", problem_id=problem.id, compiled=True
    )
    db.add(generator)
    db.commit()
    return user, problem, generator


def _add_solver(db: Session, problem: Problem, *, compiled: bool = True) -> None:
    db.add(
        Solver(
            language="python",
            code="print(1)",
            problem_id=problem.id,
            standard=True,
            compiled=compiled,
        )
    )
    db.commit()


@pytest.fixture
def task(monkeypatch: pytest.MonkeyPatch):
    def make(error: BaseException | None = None) -> _Task:
        fake = _Task()
        fake.error = error
        monkeypatch.setattr(generator_runs, "run_generator", fake)
        return fake

    return make


def _endpoint(path: str, method: str):
    for route in generator_runs.router.routes:
        if route.path == path and method in route.methods:
            return route.endpoint
    raise AssertionError(f"route not found: {method} {path}")


def _start(user: User, db: Session, **kwargs: Any):
    kwargs.setdefault("generator_id", 0)
    endpoint = _endpoint("/problems/{display_id}/generator/{generator_id}/runs", "POST")
    return endpoint(
        display_id="A",
        payload=generator_runs.GeneratorRunCreate(
            cases=[
                {"name": "1", "args": "1"},
                {"name": "2", "args": "2"},
            ][: kwargs.pop("case_count", 2)]
        ),
        user=user,
        db=db,
        **kwargs,
    )


def _cases(count: int) -> list[dict]:
    return [{"name": str(index), "args": str(index)} for index in range(1, count + 1)]


def test_start_creates_dir_params_and_dispatches(
    seeded: tuple[User, Problem, Generator],
    db: Session,
    task,
) -> None:
    user, problem, generator = seeded
    _add_solver(db, problem)
    fake = task()

    result = _endpoint("/problems/{display_id}/generator/{generator_id}/runs", "POST")(
        display_id="A",
        payload=generator_runs.GeneratorRunCreate(cases=_cases(3)),
        user=user,
        db=db,
        generator_id=generator.id,
    )

    assert result.run_id
    assert len(result.cases) == 3
    args, task_id = fake.calls[0]
    assert args == [generator.id, result.run_id]
    assert task_id == result.run_id
    directory = _run_dir(problem.id, generator.id, result.run_id)
    assert directory.is_dir()
    params = json.loads((directory / "params.json").read_text(encoding="utf-8"))
    assert [case["args"] for case in params["cases"]] == ["1", "2", "3"]


def test_start_rejects_missing_generator(
    seeded: tuple[User, Problem, Generator], db: Session
) -> None:
    user, _problem, _generator = seeded
    with pytest.raises(HTTPException) as exc:
        _endpoint("/problems/{display_id}/generator/{generator_id}/runs", "POST")(
            display_id="A",
            payload=generator_runs.GeneratorRunCreate(cases=_cases(1)),
            user=user,
            db=db,
            generator_id=999,
        )
    assert exc.value.status_code == 404


def test_start_rejects_uncompiled_generator(
    seeded: tuple[User, Problem, Generator], db: Session
) -> None:
    user, problem, generator = seeded
    generator.compiled = False
    db.commit()
    _add_solver(db, problem)
    with pytest.raises(HTTPException) as exc:
        _start(user, db, generator_id=generator.id)
    assert exc.value.status_code == 400


def test_start_requires_compiled_standard_solver(
    seeded: tuple[User, Problem, Generator], db: Session
) -> None:
    user, problem, generator = seeded
    # 没有任何 solver
    with pytest.raises(HTTPException) as exc:
        _start(user, db, generator_id=generator.id)
    assert exc.value.status_code == 400
    # solver 存在但未编译
    _add_solver(db, problem, compiled=False)
    with pytest.raises(HTTPException) as exc:
        _start(user, db, generator_id=generator.id)
    assert exc.value.status_code == 400


def test_start_requires_checker_for_special(
    seeded: tuple[User, Problem, Generator],
    db: Session,
    task,
) -> None:
    user, problem, generator = seeded
    problem.mode = "special"
    _add_solver(db, problem)
    db.commit()
    fake = task()
    with pytest.raises(HTTPException) as exc:
        _start(user, db, generator_id=generator.id)
    assert exc.value.status_code == 400
    db.add(
        Checker(
            language="python", code="print(1)", problem_id=problem.id, compiled=True
        )
    )
    db.commit()
    result = _start(user, db, generator_id=generator.id)
    assert result.run_id
    assert len(fake.calls) == 1


def test_start_rejects_empty_and_oversized_cases(
    seeded: tuple[User, Problem, Generator],
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user, problem, generator = seeded
    _add_solver(db, problem)

    def _post(count: int):
        return _endpoint(
            "/problems/{display_id}/generator/{generator_id}/runs", "POST"
        )(
            display_id="A",
            payload=generator_runs.GeneratorRunCreate(cases=_cases(count)),
            user=user,
            db=db,
            generator_id=generator.id,
        )

    with pytest.raises(HTTPException) as exc:
        _post(0)
    assert exc.value.status_code == 400
    monkeypatch.setattr(settings, "generator_run_case_limit", 2)
    with pytest.raises(HTTPException) as exc:
        _post(3)
    assert exc.value.status_code == 400


def test_start_rejects_name_conflicts(
    seeded: tuple[User, Problem, Generator], db: Session
) -> None:
    user, problem, generator = seeded
    _add_solver(db, problem)
    db.add(
        DbTest(
            name="2",
            in_path="/data/2.in",
            ans_path="/data/2.ans",
            problem_id=problem.id,
        )
    )
    db.commit()
    with pytest.raises(HTTPException) as exc:
        _start(user, db, generator_id=generator.id)
    assert exc.value.status_code == 400
    assert "2" in exc.value.detail


def test_start_rejects_duplicate_names_in_batch(
    seeded: tuple[User, Problem, Generator], db: Session
) -> None:
    user, problem, generator = seeded
    _add_solver(db, problem)
    with pytest.raises(HTTPException) as exc:
        _endpoint("/problems/{display_id}/generator/{generator_id}/runs", "POST")(
            display_id="A",
            payload=generator_runs.GeneratorRunCreate(
                cases=[
                    {"name": "data1", "args": "1"},
                    {"name": "data1", "args": "2"},
                ]
            ),
            user=user,
            db=db,
            generator_id=generator.id,
        )
    assert exc.value.status_code == 400


def test_start_rejects_count_limit_exceeded(
    seeded: tuple[User, Problem, Generator],
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user, problem, generator = seeded
    _add_solver(db, problem)
    monkeypatch.setattr(settings, "testdata_count_limit", 1)
    with pytest.raises(HTTPException) as exc:
        _start(user, db, generator_id=generator.id)
    assert exc.value.status_code == 400


def test_start_rejects_invalid_command_line(
    seeded: tuple[User, Problem, Generator], db: Session
) -> None:
    user, problem, generator = seeded
    _add_solver(db, problem)
    with pytest.raises(HTTPException) as exc:
        _endpoint("/problems/{display_id}/generator/{generator_id}/runs", "POST")(
            display_id="A",
            payload=generator_runs.GeneratorRunCreate(
                cases=[{"name": "1", "args": '"unclosed'}]
            ),
            user=user,
            db=db,
            generator_id=generator.id,
        )
    assert exc.value.status_code == 400


def test_start_broker_unavailable_removes_dir(
    seeded: tuple[User, Problem, Generator], db: Session, task
) -> None:
    user, problem, generator = seeded
    _add_solver(db, problem)
    task(error=OperationalError())
    with pytest.raises(HTTPException) as exc:
        _start(user, db, generator_id=generator.id)
    assert exc.value.status_code == 503
    # 目录被清掉，不留空壳
    assert not any(_run_dir(problem.id, generator.id, "").iterdir())


def test_get_run_incomplete_then_final(
    seeded: tuple[User, Problem, Generator], db: Session, task
) -> None:
    user, problem, generator = seeded
    _add_solver(db, problem)
    task()
    started = _start(user, db, generator_id=generator.id)
    get_endpoint = _endpoint(
        "/problems/{display_id}/generator/{generator_id}/runs/{run_id}", "GET"
    )
    result = get_endpoint(
        display_id="A",
        generator_id=generator.id,
        run_id=started.run_id,
        user=user,
        db=db,
    )
    assert result.status == "incomplete"

    directory = _run_dir(problem.id, generator.id, started.run_id)
    (directory / "status.json").write_text(
        json.dumps(
            {
                "status": "ok",
                "error": "",
                "build": None,
                "cases": [
                    {
                        "index": 1,
                        "args": "1",
                        "name": "1",
                        "test_id": 7,
                        "verdict": "ACCEPTED",
                    }
                ],
                "finished_at": "2026-12-06T00:00:00+00:00",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    result = get_endpoint(
        display_id="A",
        generator_id=generator.id,
        run_id=started.run_id,
        user=user,
        db=db,
    )
    assert result.status == "ok"
    assert result.cases[0].test_id == 7


def test_get_run_unknown_id_404(
    seeded: tuple[User, Problem, Generator], db: Session
) -> None:
    user, _problem, generator = seeded
    with pytest.raises(HTTPException) as exc:
        _endpoint(
            "/problems/{display_id}/generator/{generator_id}/runs/{run_id}", "GET"
        )(
            display_id="A",
            generator_id=generator.id,
            run_id="0" * 32,
            user=user,
            db=db,
        )
    assert exc.value.status_code == 404
    with pytest.raises(HTTPException) as exc:
        _endpoint(
            "/problems/{display_id}/generator/{generator_id}/runs/{run_id}", "GET"
        )(
            display_id="A",
            generator_id=generator.id,
            run_id="../evil",
            user=user,
            db=db,
        )
    assert exc.value.status_code == 404
