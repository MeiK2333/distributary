from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from kombu.exceptions import OperationalError
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import Session, sessionmaker

from distributary.api.views import code_assets
from distributary.core.config import settings
from distributary.core.db import Base, _enable_foreign_keys
from distributary.core.models import Generator, GeneratorRun, Problem, User
from distributary.core.schemas import GeneratorCase, GeneratorRunCreate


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
def dispatched(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """拦下 run_generator.delay，记录投递的 run_id。"""
    sent: list[int] = []
    monkeypatch.setattr(
        code_assets, "run_generator", SimpleNamespace(delay=sent.append)
    )
    return sent


def _seed(db: Session) -> tuple[User, Problem, Generator]:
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


def _endpoint(path: str, method: str):
    router = code_assets._make_router("generator", Generator)
    for route in router.routes:
        if route.path == path and method in route.methods:
            return route.endpoint
    raise AssertionError(f"route not found: {method} {path}")


def _count(db: Session, model: type) -> int:
    return db.scalar(select(func.count()).select_from(model)) or 0


def test_create_run_fills_seed_and_dispatches(
    db: Session, dispatched: list[int]
) -> None:
    user, _, generator = _seed(db)
    payload = GeneratorRunCreate(
        cases=[GeneratorCase(args="1 2"), GeneratorCase(seed=7)]
    )

    run = code_assets.create_generator_run("A", generator.id, payload, user, db)

    assert run.status == "pending"
    assert run.cases[0]["args"] == "1 2"
    assert 0 <= run.cases[0]["seed"] < 1 << 31
    assert run.cases[1] == {"args": "", "seed": 7}
    assert generator.last_run_id == run.id
    assert dispatched == [run.id]


def test_create_run_rejects_unregistered_language(
    db: Session, dispatched: list[int]
) -> None:
    user, _, generator = _seed(db)
    generator.language = "rust"
    db.commit()

    with pytest.raises(HTTPException) as exc:
        code_assets.create_generator_run(
            "A", generator.id, GeneratorRunCreate(cases=[GeneratorCase()]), user, db
        )

    assert exc.value.status_code == 400
    assert dispatched == []


def test_create_run_rejects_unbalanced_quotes(
    db: Session, dispatched: list[int]
) -> None:
    user, _, generator = _seed(db)
    payload = GeneratorRunCreate(cases=[GeneratorCase(args="a 'b")])

    with pytest.raises(HTTPException) as exc:
        code_assets.create_generator_run("A", generator.id, payload, user, db)

    assert exc.value.status_code == 400
    assert dispatched == []


def test_second_run_conflicts_until_stale(db: Session, dispatched: list[int]) -> None:
    user, _, generator = _seed(db)
    payload = GeneratorRunCreate(cases=[GeneratorCase(seed=1)])
    first = code_assets.create_generator_run("A", generator.id, payload, user, db)

    with pytest.raises(HTTPException) as exc:
        code_assets.create_generator_run("A", generator.id, payload, user, db)
    assert exc.value.status_code == 409

    stale = code_assets.stale_seconds("running", settings.generator_time_limit_ms)
    first.status = "running"
    first.updated_at = datetime.now(UTC) - timedelta(seconds=stale + 1)
    db.commit()

    second = code_assets.create_generator_run("A", generator.id, payload, user, db)
    assert (first.status, first.error) == ("error", "stale")
    assert second.id != first.id
    assert generator.last_run_id == second.id
    assert dispatched == [first.id, second.id]


def test_broker_unavailable_marks_run_error(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    user, _, generator = _seed(db)

    def unavailable(run_id: int) -> None:
        raise OperationalError("broker down")

    monkeypatch.setattr(
        code_assets, "run_generator", SimpleNamespace(delay=unavailable)
    )
    with pytest.raises(HTTPException) as exc:
        code_assets.create_generator_run(
            "A", generator.id, GeneratorRunCreate(cases=[GeneratorCase()]), user, db
        )

    assert exc.value.status_code == 503
    run = db.scalars(select(GeneratorRun)).one()
    assert run.status == "error"
    assert "broker unavailable" in run.error


def test_delete_generator_blocked_by_active_run(
    db: Session, dispatched: list[int]
) -> None:
    user, _, generator = _seed(db)
    run = code_assets.create_generator_run(
        "A", generator.id, GeneratorRunCreate(cases=[GeneratorCase()]), user, db
    )
    delete = _endpoint("/problems/{display_id}/generator/{item_id}", "DELETE")

    with pytest.raises(HTTPException) as exc:
        delete("A", generator.id, user, db)
    assert exc.value.status_code == 409

    run.status = "done"
    db.commit()
    delete("A", generator.id, user, db)
    assert _count(db, Generator) == 0
    # GeneratorRun 由外键级联删除
    assert _count(db, GeneratorRun) == 0


def test_get_run_is_scoped_to_its_generator(db: Session, dispatched: list[int]) -> None:
    user, problem, generator = _seed(db)
    other = Generator(language="python", code="", problem_id=problem.id)
    db.add(other)
    db.commit()
    run = code_assets.create_generator_run(
        "A", generator.id, GeneratorRunCreate(cases=[GeneratorCase()]), user, db
    )

    assert code_assets.get_generator_run("A", generator.id, run.id, user, db) is run
    with pytest.raises(HTTPException) as exc:
        code_assets.get_generator_run("A", other.id, run.id, user, db)
    assert exc.value.status_code == 404
