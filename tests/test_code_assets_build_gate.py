from collections.abc import Iterator
from dataclasses import dataclass, field
from types import SimpleNamespace

import pytest
from celery.exceptions import TimeoutError as CeleryTimeoutError
from fastapi import HTTPException
from kombu.exceptions import OperationalError
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import Session, sessionmaker

from distributary.api.views import code_assets
from distributary.core.config import settings
from distributary.core.db import Base, _enable_foreign_keys
from distributary.core.models import (
    Checker,
    Generator,
    Problem,
    Solver,
    SolverRun,
    User,
    Validator,
)
from distributary.core.schemas import (
    CodeAssetCreate,
    CodeAssetUpdate,
    GeneratorOut,
    GeneratorPage,
    SolverCreate,
    SolverOut,
    SolverPage,
    SolverRunBrief,
    SolverUpdate,
)

_KINDS = ("generator", "validator", "checker", "solver")

_MODELS = {
    "generator": Generator,
    "validator": Validator,
    "checker": Checker,
    "solver": Solver,
}

_ROUTERS = {
    "generator": code_assets._make_router(
        "generator", Generator, out_schema=GeneratorOut, page_schema=GeneratorPage
    ),
    "validator": code_assets._make_router("validator", Validator),
    "checker": code_assets._make_router("checker", Checker),
    "solver": code_assets._make_router(
        "solver",
        Solver,
        out_schema=SolverOut,
        page_schema=SolverPage,
        create_schema=SolverCreate,
        update_schema=SolverUpdate,
        run_model=SolverRun,
        run_brief=SolverRunBrief,
    ),
}


@dataclass
class _Builds:
    """假 check_build：记录投递与等待超时，按 outcome / delay_error 决定结果。"""

    calls: list[tuple[str, str]] = field(default_factory=list)
    timeouts: list[float | None] = field(default_factory=list)
    # .get() 的返回值，或要抛出的异常
    outcome: dict | BaseException = field(default_factory=lambda: {"status": "ok"})
    # delay() 要抛出的异常（broker 不可达）
    delay_error: BaseException | None = None


class _FakeResult:
    def __init__(self, builds: _Builds) -> None:
        self._builds = builds

    def get(self, timeout: float | None = None):
        self._builds.timeouts.append(timeout)
        if isinstance(self._builds.outcome, BaseException):
            raise self._builds.outcome
        return self._builds.outcome


@pytest.fixture
def builds(monkeypatch: pytest.MonkeyPatch) -> _Builds:
    """拦下 check_build.delay，不碰 broker / worker。"""
    state = _Builds()

    def delay(language: str, code: str):
        state.calls.append((language, code))
        if state.delay_error is not None:
            raise state.delay_error
        return _FakeResult(state)

    monkeypatch.setattr(code_assets, "check_build", SimpleNamespace(delay=delay))
    return state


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


def _seed(db: Session) -> tuple[User, Problem]:
    user = User(username="u", password_hash="x")
    db.add(user)
    db.flush()
    problem = Problem(user_id=user.id, display_id="A", title="t")
    db.add(problem)
    db.commit()
    return user, problem


def _endpoint(kind: str, path: str, method: str):
    for route in _ROUTERS[kind].routes:
        if route.path == path and method in route.methods:
            return route.endpoint
    raise AssertionError(f"route not found: {method} {path}")


def _create(kind: str, db: Session, user: User, **payload):
    schema = SolverCreate if kind == "solver" else CodeAssetCreate
    return _endpoint(kind, f"/problems/{{display_id}}/{kind}", "POST")(
        "A", schema(**payload), user, db
    )


def _update(kind: str, db: Session, user: User, item_id: int, **payload):
    schema = SolverUpdate if kind == "solver" else CodeAssetUpdate
    return _endpoint(kind, f"/problems/{{display_id}}/{kind}/{{item_id}}", "PATCH")(
        "A", item_id, schema(**payload), user, db
    )


def _add_asset(db: Session, kind: str, problem: Problem):
    item = _MODELS[kind](language="python", code="print(1)", problem_id=problem.id)
    db.add(item)
    db.commit()
    return item


def _count(db: Session, kind: str) -> int:
    return db.scalar(select(func.count()).select_from(_MODELS[kind])) or 0


@pytest.mark.parametrize("kind", _KINDS)
def test_create_persists_after_build(kind: str, db: Session, builds: _Builds) -> None:
    user, _ = _seed(db)

    item = _create(kind, db, user, language="python", code="print(1)")

    assert item.id is not None
    assert _count(db, kind) == 1
    assert builds.calls == [("python", "print(1)")]
    assert builds.timeouts == [settings.build_check_timeout_seconds]


@pytest.mark.parametrize("kind", _KINDS)
def test_create_rejects_build_failure(kind: str, db: Session, builds: _Builds) -> None:
    user, _ = _seed(db)
    builds.outcome = {"status": "failed", "log": "boom"}

    with pytest.raises(HTTPException) as exc:
        _create(kind, db, user, language="python", code="print(1)")

    assert exc.value.status_code == 400
    assert exc.value.detail == {"message": "build failed", "build_log": "boom"}
    assert _count(db, kind) == 0


@pytest.mark.parametrize("kind", _KINDS)
def test_create_rejects_environment_error(
    kind: str, db: Session, builds: _Builds
) -> None:
    user, _ = _seed(db)
    builds.outcome = {"status": "error", "error": "RootfsError: rootfs 不存在"}

    with pytest.raises(HTTPException) as exc:
        _create(kind, db, user, language="python", code="print(1)")

    assert exc.value.status_code == 503
    assert "RootfsError" in exc.value.detail
    assert _count(db, kind) == 0


def test_create_rejects_broker_unavailable(db: Session, builds: _Builds) -> None:
    user, _ = _seed(db)
    builds.delay_error = OperationalError("broker down")

    with pytest.raises(HTTPException) as exc:
        _create("generator", db, user, language="python", code="print(1)")

    assert exc.value.status_code == 503
    assert exc.value.detail == "task queue unavailable"
    assert _count(db, "generator") == 0


def test_create_rejects_wait_timeout(db: Session, builds: _Builds) -> None:
    user, _ = _seed(db)
    builds.outcome = CeleryTimeoutError("timed out")

    with pytest.raises(HTTPException) as exc:
        _create("generator", db, user, language="python", code="print(1)")

    assert exc.value.status_code == 503
    assert "build check unavailable" in exc.value.detail
    assert _count(db, "generator") == 0


def test_create_checks_language_before_building(db: Session, builds: _Builds) -> None:
    user, _ = _seed(db)

    with pytest.raises(HTTPException) as exc:
        _create("generator", db, user, language="rust", code="fn main() {}")

    assert exc.value.status_code == 400
    # 语言没注册就不该浪费一次构建
    assert builds.calls == []


def test_update_persists_after_build(db: Session, builds: _Builds) -> None:
    user, problem = _seed(db)
    item = _add_asset(db, "generator", problem)

    _update("generator", db, user, item.id, code="print(2)")

    db.refresh(item)
    assert item.code == "print(2)"
    assert builds.calls == [("python", "print(2)")]


def test_update_rejects_build_failure_and_keeps_old_code(
    db: Session, builds: _Builds
) -> None:
    user, problem = _seed(db)
    item = _add_asset(db, "generator", problem)
    builds.outcome = {"status": "failed", "log": "boom"}

    with pytest.raises(HTTPException) as exc:
        _update("generator", db, user, item.id, code="print(2)")

    assert exc.value.status_code == 400
    db.refresh(item)
    assert item.code == "print(1)"


def test_update_language_only_still_builds(db: Session, builds: _Builds) -> None:
    user, problem = _seed(db)
    item = _add_asset(db, "generator", problem)

    _update("generator", db, user, item.id, language="cpp")

    db.refresh(item)
    assert item.language == "cpp"
    # 代码没变但语言变了：必须按新语言构建
    assert builds.calls == [("cpp", "print(1)")]


def test_update_unchanged_code_skips_build(db: Session, builds: _Builds) -> None:
    user, problem = _seed(db)
    item = _add_asset(db, "generator", problem)

    _update("generator", db, user, item.id, language="python", code="print(1)")

    assert builds.calls == []


def test_solver_standard_toggle_skips_build(db: Session, builds: _Builds) -> None:
    user, problem = _seed(db)
    item = _add_asset(db, "solver", problem)

    _update("solver", db, user, item.id, standard=True)

    db.refresh(item)
    assert item.standard is True
    assert builds.calls == []


def test_solver_expected_change_skips_build(db: Session, builds: _Builds) -> None:
    user, problem = _seed(db)
    item = _add_asset(db, "solver", problem)

    _update("solver", db, user, item.id, expected="WRONG_ANSWER")

    db.refresh(item)
    assert item.expected == "WRONG_ANSWER"
    assert builds.calls == []
