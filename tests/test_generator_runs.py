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
from distributary.core.models import Generator, GeneratorRunCase, Problem, User
from distributary.core.schemas import (
    GeneratorCase,
    GeneratorOut,
    GeneratorPage,
    GeneratorRunCreate,
)
from distributary.core.verdict import Verdict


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
def dispatched(monkeypatch: pytest.MonkeyPatch) -> list[tuple[int, int]]:
    """拦下 run_generator.delay，记录投递的 (generator_id, batch)。"""
    sent: list[tuple[int, int]] = []
    monkeypatch.setattr(
        code_assets,
        "run_generator",
        SimpleNamespace(delay=lambda *args: sent.append(args)),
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
    router = code_assets._make_router(
        "generator", Generator, out_schema=GeneratorOut, page_schema=GeneratorPage
    )
    for route in router.routes:
        if route.path == path and method in route.methods:
            return route.endpoint
    raise AssertionError(f"route not found: {method} {path}")


def _count(db: Session, model: type) -> int:
    return db.scalar(select(func.count()).select_from(model)) or 0


def _cases(db: Session, generator: Generator) -> list[GeneratorRunCase]:
    return list(
        db.scalars(
            select(GeneratorRunCase)
            .where(GeneratorRunCase.generator_id == generator.id)
            .order_by(GeneratorRunCase.batch, GeneratorRunCase.index)
        ).all()
    )


def _start(db: Session, user: User, generator: Generator, *cases: GeneratorCase):
    return code_assets.create_generator_run(
        "A", generator.id, GeneratorRunCreate(cases=list(cases)), user, db
    )


def test_create_run_creates_case_rows_and_dispatches(
    db: Session, dispatched: list[tuple[int, int]]
) -> None:
    user, _, generator = _seed(db)

    out = _start(db, user, generator, GeneratorCase(args="1 2"), GeneratorCase(seed=7))

    assert (out.batch, out.status, out.ok, out.results) == (1, "pending", None, [])
    assert [c.args for c in out.cases] == ["1 2", ""]
    assert 0 <= out.cases[0].seed < 1 << 31
    assert out.cases[1].seed == 7
    # 请求本身就是 case 行，verdict 为空表示还没跑到
    assert [
        (r.batch, r.index, r.args, r.seed, r.verdict) for r in _cases(db, generator)
    ] == [(1, 0, "1 2", out.cases[0].seed, None), (1, 1, "", 7, None)]
    db.refresh(generator)
    assert (generator.run_batch, generator.run_status) == (1, "pending")
    assert dispatched == [(generator.id, 1)]


def test_create_run_rejects_unregistered_language(
    db: Session, dispatched: list[tuple[int, int]]
) -> None:
    user, _, generator = _seed(db)
    generator.language = "rust"
    db.commit()

    with pytest.raises(HTTPException) as exc:
        _start(db, user, generator, GeneratorCase())

    assert exc.value.status_code == 400
    assert _cases(db, generator) == []
    assert dispatched == []


def test_create_run_rejects_unbalanced_quotes(
    db: Session, dispatched: list[tuple[int, int]]
) -> None:
    user, _, generator = _seed(db)

    with pytest.raises(HTTPException) as exc:
        _start(db, user, generator, GeneratorCase(args="a 'b"))

    assert exc.value.status_code == 400
    assert _cases(db, generator) == []
    assert dispatched == []


def test_second_run_conflicts_until_stale(
    db: Session, dispatched: list[tuple[int, int]]
) -> None:
    user, _, generator = _seed(db)
    first = _start(db, user, generator, GeneratorCase(seed=1))

    with pytest.raises(HTTPException) as exc:
        _start(db, user, generator, GeneratorCase(seed=1))
    assert exc.value.status_code == 409

    stale = code_assets.stale_seconds("running", settings.generator_time_limit_ms)
    generator.run_status = "running"
    generator.run_updated_at = datetime.now(UTC) - timedelta(seconds=stale + 1)
    db.commit()
    code_assets._ensure_generator_idle(
        db, generator, 1, detail="generator already has a run in progress"
    )
    db.refresh(generator)
    assert (generator.run_status, generator.run_error) == ("error", "stale")

    second = _start(db, user, generator, GeneratorCase(seed=1))
    assert (first.batch, second.batch) == (1, 2)
    db.refresh(generator)
    assert (generator.run_batch, generator.run_status) == (2, "pending")
    assert dispatched == [(generator.id, 1), (generator.id, 2)]


def test_broker_unavailable_marks_run_error(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    user, _, generator = _seed(db)

    def unavailable(*_args: int) -> None:
        raise OperationalError("broker down")

    monkeypatch.setattr(
        code_assets, "run_generator", SimpleNamespace(delay=unavailable)
    )
    with pytest.raises(HTTPException) as exc:
        _start(db, user, generator, GeneratorCase())

    assert exc.value.status_code == 503
    db.refresh(generator)
    assert (generator.run_batch, generator.run_status) == (1, "error")
    assert "broker unavailable" in generator.run_error


def test_delete_generator_blocked_by_active_run(
    db: Session, dispatched: list[tuple[int, int]]
) -> None:
    user, _, generator = _seed(db)
    _start(db, user, generator, GeneratorCase())
    delete = _endpoint("/problems/{display_id}/generator/{item_id}", "DELETE")

    with pytest.raises(HTTPException) as exc:
        delete("A", generator.id, user, db)
    assert exc.value.status_code == 409

    generator.run_status = "done"
    db.commit()
    delete("A", generator.id, user, db)
    assert _count(db, Generator) == 0
    # case 行由外键级联删除
    assert _count(db, GeneratorRunCase) == 0


def test_generator_list_reports_last_run(
    db: Session, dispatched: list[tuple[int, int]]
) -> None:
    user, _, generator = _seed(db)
    list_items = _endpoint("/problems/{display_id}/generator", "GET")
    assert list_items("A", user, db, 1, 20).items[0].last_run is None

    _start(db, user, generator, GeneratorCase(seed=1))
    generator.run_status = "done"
    generator.run_ok = True
    db.commit()

    last_run = list_items("A", user, db, 1, 20).items[0].last_run
    assert (last_run.batch, last_run.status, last_run.ok) == (1, "done", True)


def test_get_run_404_when_never_run(db: Session) -> None:
    user, _, generator = _seed(db)

    with pytest.raises(HTTPException) as exc:
        code_assets.get_generator_run("A", generator.id, user, db)

    assert exc.value.status_code == 404


def test_get_run_lists_current_batch_without_input(
    db: Session, dispatched: list[tuple[int, int]]
) -> None:
    user, _, generator = _seed(db)
    _start(db, user, generator, GeneratorCase(seed=1), GeneratorCase(seed=2))
    rows = _cases(db, generator)
    # 只回填 index 1
    rows[1].verdict = "ACCEPTED"
    rows[1].input = "second\n"
    rows[1].in_size = 7
    db.commit()

    out = code_assets.get_generator_run("A", generator.id, user, db)

    assert [c.seed for c in out.cases] == [1, 2]
    # 还没跑到的 case 不进 results
    assert [(r.index, r.seed, r.verdict) for r in out.results] == [
        (1, 2, Verdict.ACCEPTED)
    ]
    assert not hasattr(out.results[0], "input")


def test_get_run_follows_current_batch(
    db: Session, dispatched: list[tuple[int, int]]
) -> None:
    user, _, generator = _seed(db)
    _start(db, user, generator, GeneratorCase(seed=1))
    generator.run_status = "done"
    generator.run_ok = True
    db.commit()

    second = _start(db, user, generator, GeneratorCase(seed=2))
    out = code_assets.get_generator_run("A", generator.id, user, db)

    assert (out.batch, second.batch) == (2, 2)
    assert [c.seed for c in out.cases] == [2]


def test_get_case_input_returns_generated_input(
    db: Session, dispatched: list[tuple[int, int]]
) -> None:
    user, _, generator = _seed(db)
    _start(db, user, generator, GeneratorCase(seed=1))
    row = _cases(db, generator)[0]
    row.verdict = "ACCEPTED"
    row.input = "1 2\n"
    db.commit()

    out = code_assets.get_generator_case_input("A", generator.id, 0, user, db)

    assert out.input == "1 2\n"


def test_get_case_input_404_when_missing(
    db: Session, dispatched: list[tuple[int, int]]
) -> None:
    """从未执行 / case 不存在 / 失败的 case 没有输入，都返回 404。"""
    user, _, generator = _seed(db)

    with pytest.raises(HTTPException) as exc:
        code_assets.get_generator_case_input("A", generator.id, 0, user, db)
    assert exc.value.status_code == 404

    _start(db, user, generator, GeneratorCase(seed=1))
    _cases(db, generator)[0].verdict = "RUNTIME_ERROR"
    db.commit()
    for index in (0, 1):
        with pytest.raises(HTTPException) as exc:
            code_assets.get_generator_case_input("A", generator.id, index, user, db)
        assert exc.value.status_code == 404
