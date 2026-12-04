from collections.abc import Iterator
from pathlib import Path

import pytest
from river import ExecResult
from sqlalchemy import create_engine, event, func, select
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


def _seed_base(db: Session) -> tuple[models.Problem, models.Generator]:
    user = models.User(username="u", password_hash="x")
    db.add(user)
    db.flush()
    problem = models.Problem(user_id=user.id, display_id="A", title="t")
    db.add(problem)
    db.flush()
    gen = models.Generator(language="python", code="", problem_id=problem.id)
    db.add(gen)
    db.commit()
    return problem, gen


def _new_run(
    db: Session, problem: models.Problem, gen: models.Generator, cases: list[dict]
) -> models.GeneratorRun:
    run = models.GeneratorRun(problem_id=problem.id, generator_id=gen.id, cases=cases)
    db.add(run)
    db.commit()
    return run


def _seed(
    db: Session, cases: list[dict]
) -> tuple[models.Problem, models.Generator, models.GeneratorRun]:
    problem, gen = _seed_base(db)
    return problem, gen, _new_run(db, problem, gen, cases)


def _cases(db: Session, run: models.GeneratorRun) -> list[models.GeneratorRunCase]:
    return list(
        db.scalars(
            select(models.GeneratorRunCase)
            .where(models.GeneratorRunCase.run_id == run.id)
            .order_by(models.GeneratorRunCase.index)
        ).all()
    )


def _seed_finished_run(
    db: Session, problem: models.Problem, gen: models.Generator, *, input_: str
) -> models.GeneratorRun:
    """给指定 generator 加一条已结束的 run 和一行 case。"""
    run = models.GeneratorRun(
        problem_id=problem.id, generator_id=gen.id, cases=[], status="done", ok=True
    )
    db.add(run)
    db.flush()
    db.add(
        models.GeneratorRunCase(
            run_id=run.id, index=0, args="", seed=1, verdict="ACCEPTED", input=input_
        )
    )
    db.commit()
    return run


def _run_exists(db: Session, run: models.GeneratorRun) -> bool:
    """按库里的行判断；批量 delete 不同步会话，db.get 可能命中过期的 identity map。"""
    return bool(
        db.scalar(
            select(func.count())
            .select_from(models.GeneratorRun)
            .where(models.GeneratorRun.id == run.id)
        )
    )


def _seed_with_earlier_run(
    db: Session, cases: list[dict]
) -> tuple[models.Problem, models.Generator, models.GeneratorRun, models.GeneratorRun]:
    """历史 run 先落库（id 更小），再新建本次 run；返回 (problem, generator, run, earlier)。"""
    problem, gen = _seed_base(db)
    earlier = _seed_finished_run(db, problem, gen, input_="old\n")
    return problem, gen, _new_run(db, problem, gen, cases), earlier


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


def test_execute_stores_input_only_for_accepted(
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
    cases = _cases(db, run)
    assert [(c.index, c.args, c.seed, c.verdict) for c in cases] == [
        (0, "", 1, "ACCEPTED"),
        (1, "5", 2, "RUNTIME_ERROR"),
    ]
    assert (cases[0].input, cases[0].in_size) == ("1 2\n", 4)
    assert (cases[1].input, cases[1].in_size) == (None, 0)
    assert cases[1].stderr == "boom"
    # 生成的数据只落在 run 的 case 行里：不建测试点，也不写文件
    assert db.scalars(select(models.Test)).all() == []
    assert list(Path(settings.testdata_dir).iterdir()) == []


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
    assert _cases(db, run) == []


def test_execute_discards_cases_of_previous_attempt(
    db: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """acks_late 重投从头重跑：上一轮已落库的 case 行要先删掉。"""
    _, _, run = _seed(db, [{"args": "", "seed": 1}])
    _fake_sandbox(monkeypatch, tmp_path, results=[_result(stdout=b"old\n")])
    generator._execute(db, run)
    assert [c.input for c in _cases(db, run)] == ["old\n"]

    _fake_sandbox(monkeypatch, tmp_path, results=[_result(stdout=b"new\n")])
    generator._execute(db, run)

    assert (run.status, run.ok) == ("done", True)
    # (run_id, index) 唯一：旧行没删掉的话这里会撞唯一约束
    cases = _cases(db, run)
    assert [c.input for c in cases] == ["new\n"]


def test_execute_keeps_committed_cases_when_inputs_too_large(
    db: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """输入总量超上限：已落库的 case 保留，超限的 case 不落库；整轮由 execute_run 置 error。"""
    _, _, run = _seed(db, [{"args": "", "seed": 1}, {"args": "", "seed": 2}])
    _fake_sandbox(
        monkeypatch,
        tmp_path,
        results=[_result(stdout=b"12345"), _result(stdout=b"123456")],
    )
    monkeypatch.setattr(generator, "_MAX_RUN_INPUT_BYTES", 8)

    with pytest.raises(generator._InputTooLarge):
        generator._execute(db, run)

    assert [c.input for c in _cases(db, run)] == ["12345"]
    assert run.status == "running"


def test_execute_clears_earlier_runs_after_success(
    db: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """全部 case 成功后删掉同一 generator 更早的 run 及其 case 行；其他 generator 不受影响。"""
    problem, gen, run, old = _seed_with_earlier_run(db, [{"args": "", "seed": 1}])
    other_gen = models.Generator(language="python", code="", problem_id=problem.id)
    db.add(other_gen)
    db.flush()
    other = _seed_finished_run(db, problem, other_gen, input_="other\n")
    _fake_sandbox(monkeypatch, tmp_path, results=[_result(stdout=b"new\n")])

    generator._execute(db, run)

    assert (run.status, run.ok) == ("done", True)
    assert [c.input for c in _cases(db, run)] == ["new\n"]
    assert not _run_exists(db, old)
    assert _cases(db, old) == []
    assert _run_exists(db, other)
    assert [c.input for c in _cases(db, other)] == ["other\n"]


def test_execute_keeps_earlier_runs_when_not_ok(
    db: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """有 case 失败（ok=False）时不动历史。"""
    _, _, run, old = _seed_with_earlier_run(db, [{"args": "", "seed": 1}])
    _fake_sandbox(monkeypatch, tmp_path, results=[_result("RE", stderr=b"boom")])

    generator._execute(db, run)

    assert (run.status, run.ok) == ("done", False)
    assert _run_exists(db, old)
    assert [c.input for c in _cases(db, old)] == ["old\n"]


def test_execute_keeps_newer_run_of_same_generator(
    db: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """迟到的旧 worker 跑完时只删 id 更小的 run，更新的 run 不动。"""
    problem, gen, run = _seed(db, [{"args": "", "seed": 1}])
    newer = _seed_finished_run(db, problem, gen, input_="newer\n")
    _fake_sandbox(monkeypatch, tmp_path, results=[_result(stdout=b"late\n")])

    generator._execute(db, run)

    assert (run.status, run.ok) == ("done", True)
    assert _run_exists(db, newer)
    assert [c.input for c in _cases(db, newer)] == ["newer\n"]
