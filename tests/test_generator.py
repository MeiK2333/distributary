from collections.abc import Iterator
from pathlib import Path

import pytest
from river import ExecResult
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker

from distributary.core import models
from distributary.core.config import settings
from distributary.core.db import Base, _enable_foreign_keys
from distributary.core.verdict import Verdict
from distributary.worker import generator
from distributary.worker.runner import BuildFailure, Program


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


def _seed(
    db: Session, cases: list[dict]
) -> tuple[models.Problem, models.Generator, models.GeneratorRun]:
    user = models.User(username="u", password_hash="x")
    db.add(user)
    db.flush()
    problem = models.Problem(user_id=user.id, display_id="A", title="t")
    db.add(problem)
    db.flush()
    gen = models.Generator(language="python", code="", problem_id=problem.id)
    db.add(gen)
    db.flush()
    run = models.GeneratorRun(problem_id=problem.id, generator_id=gen.id, cases=cases)
    db.add(run)
    db.commit()
    return problem, gen, run


def _result(
    status: str = "AC", *, stdout: bytes = b"", stderr: bytes = b""
) -> ExecResult:
    return ExecResult(
        status=status,
        exit_code=0 if status == "AC" else 1,
        signal=None,
        error=None,
        stdout=stdout,
        stderr=stderr,
        files={},
        cpu_time_used_ms=0,
        wall_time_used_ms=0,
        memory_used_bytes=0,
    )


def _fake_sandbox(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    build_outcome: BuildFailure | None = None,
    results: list[ExecResult] | None = None,
) -> list[tuple]:
    """把 generator 模块里的 get_river / build / run 换成假实现，返回收到的调用。"""
    calls: list[tuple] = []

    def fake_build(river, language, code):
        if build_outcome is not None:
            return build_outcome
        return Program(language=language, dir=tmp_path / "build", files={})

    def fake_run(river, program, input_path, *, limits, args=()):
        calls.append((input_path, tuple(args)))
        return (results or [_result(stdout=b"1 2\n")])[len(calls) - 1]

    monkeypatch.setattr(generator, "get_river", lambda lang: object())
    monkeypatch.setattr(generator, "build", fake_build)
    monkeypatch.setattr(generator, "run", fake_run)
    return calls


@pytest.mark.parametrize(
    ("args", "argv"),
    [("", ["7"]), ("10 20", ["10", "20", "7"]), ("a 'b c'", ["a", "b c", "7"])],
)
def test_argv_for_appends_seed(args: str, argv: list[str]) -> None:
    assert generator.argv_for({"args": args, "seed": 7}) == argv


def test_limits_for() -> None:
    limits = generator.limits_for()
    assert limits.wall_time_ms == settings.generator_time_limit_ms
    assert limits.cpu_time_ms == settings.generator_time_limit_ms
    assert limits.memory_bytes == settings.generator_memory_limit_kib * 1024
    assert limits.stack_bytes == limits.memory_bytes


def test_execute_creates_test_only_for_accepted(
    db: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, _, run = _seed(db, [{"args": "", "seed": 1}, {"args": "5", "seed": 2}])
    calls = _fake_sandbox(
        monkeypatch,
        tmp_path,
        results=[_result(stdout=b"1 2\n"), _result("RE", stderr=b"boom")],
    )

    generator._execute(db, run)

    assert calls == [(None, ("1",)), (None, ("5", "2"))]
    assert (run.status, run.ok) == ("done", False)
    assert [r["verdict"] for r in run.results] == ["ACCEPTED", "RUNTIME_ERROR"]
    assert run.results[1]["stderr"] == "boom"
    tests = db.scalars(select(models.Test)).all()
    assert [t.id for t in tests] == [run.results[0]["test_id"]]
    test = tests[0]
    assert (test.name, test.source, test.verified) == ("gen-1", "generator", False)
    assert Path(test.in_path).read_bytes() == b"1 2\n"
    assert Path(test.ans_path).read_bytes() == b""
    assert (test.in_size, test.ans_size) == (4, 0)


def test_execute_build_failure_creates_nothing(
    db: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, _, run = _seed(db, [{"args": "", "seed": 1}])
    calls = _fake_sandbox(
        monkeypatch,
        tmp_path,
        build_outcome=BuildFailure(
            status=Verdict.COMPILE_ERROR, log="boom", cpu_time_ms=1, memory_bytes=2
        ),
    )

    generator._execute(db, run)

    assert calls == []
    assert (run.status, run.ok, run.build_status) == ("done", False, "COMPILE_ERROR")
    assert run.build_log == "boom"
    assert db.scalars(select(models.Test)).all() == []


def test_execute_discards_tests_of_previous_attempt(
    db: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """acks_late 重投从头重跑：上一轮已落库的测试点（行与文件）要先删掉。"""
    _, _, run = _seed(db, [{"args": "", "seed": 1}])
    _fake_sandbox(monkeypatch, tmp_path, results=[_result(stdout=b"old\n")])
    generator._execute(db, run)
    old = db.scalars(select(models.Test)).one()
    old_in = Path(old.in_path)

    _fake_sandbox(monkeypatch, tmp_path, results=[_result(stdout=b"new\n")])
    generator._execute(db, run)

    new = db.scalars(select(models.Test)).one()
    assert new.in_path != old.in_path
    assert Path(new.in_path).read_bytes() == b"new\n"
    assert not old_in.exists()
    assert run.results[0]["test_id"] == new.id
