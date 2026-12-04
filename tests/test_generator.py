from collections.abc import Callable, Iterator
from datetime import UTC, datetime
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


def _new_batch(db: Session, gen: models.Generator, cases: list[dict]) -> int:
    """按请求建一批 case 行，并把 generator 置为该批次的活动 run；返回批次号。"""
    batch = gen.run_batch + 1
    for index, case in enumerate(cases):
        db.add(
            models.GeneratorRunCase(
                generator_id=gen.id,
                batch=batch,
                index=index,
                args=case["args"],
                seed=case["seed"],
            )
        )
    gen.run_batch = batch
    gen.run_status = "pending"
    gen.run_updated_at = datetime.now(UTC)
    db.commit()
    return batch


def _seed(
    db: Session, cases: list[dict]
) -> tuple[models.Problem, models.Generator, int]:
    problem, gen = _seed_base(db)
    return problem, gen, _new_batch(db, gen, cases)


def _finished_batch(db: Session, gen: models.Generator, *, input_: str) -> int:
    """给指定 generator 落一批已成功的历史 case 行；返回批次号。"""
    batch = gen.run_batch + 1
    db.add(
        models.GeneratorRunCase(
            generator_id=gen.id,
            batch=batch,
            index=0,
            args="",
            seed=1,
            verdict="ACCEPTED",
            input=input_,
            in_size=len(input_),
        )
    )
    gen.run_batch = batch
    gen.run_status = "done"
    gen.run_ok = True
    db.commit()
    return batch


def _cases(
    db: Session, gen: models.Generator, batch: int
) -> list[models.GeneratorRunCase]:
    return list(
        db.scalars(
            select(models.GeneratorRunCase)
            .where(
                models.GeneratorRunCase.generator_id == gen.id,
                models.GeneratorRunCase.batch == batch,
            )
            .order_by(models.GeneratorRunCase.index)
        ).all()
    )


def _batch_exists(db: Session, gen: models.Generator, batch: int) -> bool:
    return bool(
        db.scalar(
            select(func.count())
            .select_from(models.GeneratorRunCase)
            .where(
                models.GeneratorRunCase.generator_id == gen.id,
                models.GeneratorRunCase.batch == batch,
            )
        )
    )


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
    on_run: Callable[[int], None] | None = None,
) -> list[tuple]:
    """把 generator 模块里的 get_river / build / run 换成假实现，返回收到的调用。

    on_run 在每次 run() 之前调用（参数是第几次），用来模拟运行中途的崩溃或外部变化。
    """
    calls: list[tuple] = []

    def fake_build(river, language, code):
        if build_outcome is not None:
            return build_outcome
        return Program(language=language, dir=tmp_path / "build", files={})

    def fake_run(river, program, input_path, *, limits, args=()):
        calls.append((input_path, tuple(args)))
        if on_run is not None:
            on_run(len(calls))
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
    assert generator.argv_for(args, 7) == argv


def test_limits_for() -> None:
    limits = generator.limits_for()
    assert limits.wall_time_ms == settings.generator_time_limit_ms
    assert limits.cpu_time_ms == settings.generator_time_limit_ms
    assert limits.memory_bytes == settings.generator_memory_limit_kib * 1024
    assert limits.stack_bytes == limits.memory_bytes


def test_execute_stores_input_only_for_accepted(
    db: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, gen, batch = _seed(db, [{"args": "", "seed": 1}, {"args": "5", "seed": 2}])
    calls = _fake_sandbox(
        monkeypatch,
        tmp_path,
        results=[_result(stdout=b"1 2\n"), _result("RE", stderr=b"boom")],
    )

    generator._execute(db, gen, batch)

    assert calls == [(None, ("1",)), (None, ("5", "2"))]
    db.refresh(gen)
    assert (gen.run_status, gen.run_ok) == ("done", False)
    cases = _cases(db, gen, batch)
    assert [(c.index, c.args, c.seed, c.verdict) for c in cases] == [
        (0, "", 1, "ACCEPTED"),
        (1, "5", 2, "RUNTIME_ERROR"),
    ]
    assert (cases[0].input, cases[0].in_size) == ("1 2\n", 4)
    assert (cases[1].input, cases[1].in_size) == (None, 0)
    assert cases[1].stderr == "boom"
    # 生成的数据只落在 case 行里：不建测试点，也不写文件
    assert db.scalars(select(models.Test)).all() == []
    assert list(Path(settings.testdata_dir).iterdir()) == []


def test_execute_build_failure_leaves_cases_unrun(
    db: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, gen, batch = _seed(db, [{"args": "", "seed": 1}])
    calls = _fake_sandbox(
        monkeypatch,
        tmp_path,
        build_outcome=BuildFailure(
            status=Verdict.COMPILE_ERROR, log="boom", cpu_time_ms=1, memory_bytes=2
        ),
    )

    generator._execute(db, gen, batch)

    assert calls == []
    db.refresh(gen)
    assert (gen.run_status, gen.run_ok, gen.run_build_status) == (
        "done",
        False,
        "COMPILE_ERROR",
    )
    assert gen.run_build_log == "boom"
    assert [c.verdict for c in _cases(db, gen, batch)] == [None]


def test_execute_resets_results_of_previous_attempt(
    db: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """acks_late 重投从头重跑：本批次上一轮已写入的结果先清回未执行。"""
    _, gen, batch = _seed(db, [{"args": "", "seed": 1}, {"args": "", "seed": 2}])

    def die_on_second(call_no: int) -> None:
        if call_no == 2:
            raise RuntimeError("worker died")

    _fake_sandbox(
        monkeypatch,
        tmp_path,
        results=[_result(stdout=b"old\n"), _result(stdout=b"old2\n")],
        on_run=die_on_second,
    )
    with pytest.raises(RuntimeError):
        generator._execute(db, gen, batch)
    db.refresh(gen)
    assert gen.run_status == "running"
    assert [c.input for c in _cases(db, gen, batch)] == ["old\n", None]

    _fake_sandbox(
        monkeypatch,
        tmp_path,
        results=[_result(stdout=b"new\n"), _result(stdout=b"new2\n")],
    )
    generator._execute(db, gen, batch)

    db.refresh(gen)
    assert (gen.run_status, gen.run_ok) == ("done", True)
    assert [c.input for c in _cases(db, gen, batch)] == ["new\n", "new2\n"]


def test_execute_keeps_committed_cases_when_inputs_too_large(
    db: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """输入总量超上限：已落库的 case 保留，超限的 case 不落库；整轮由 execute_run 置 error。"""
    _, gen, batch = _seed(db, [{"args": "", "seed": 1}, {"args": "", "seed": 2}])
    _fake_sandbox(
        monkeypatch,
        tmp_path,
        results=[_result(stdout=b"12345"), _result(stdout=b"123456")],
    )
    monkeypatch.setattr(generator, "_MAX_RUN_INPUT_BYTES", 8)

    with pytest.raises(generator._InputTooLarge):
        generator._execute(db, gen, batch)

    db.refresh(gen)
    assert [c.input for c in _cases(db, gen, batch)] == ["12345", None]
    assert gen.run_status == "running"


def test_execute_clears_earlier_batches_after_success(
    db: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """全部 case 成功后删掉同一 generator 更早批次的 case 行；其他 generator 不受影响。"""
    problem, gen = _seed_base(db)
    old = _finished_batch(db, gen, input_="old\n")
    other_gen = models.Generator(language="python", code="", problem_id=problem.id)
    db.add(other_gen)
    db.flush()
    other = _finished_batch(db, other_gen, input_="other\n")
    batch = _new_batch(db, gen, [{"args": "", "seed": 1}])
    _fake_sandbox(monkeypatch, tmp_path, results=[_result(stdout=b"new\n")])

    generator._execute(db, gen, batch)

    db.refresh(gen)
    assert (gen.run_status, gen.run_ok) == ("done", True)
    assert [c.input for c in _cases(db, gen, batch)] == ["new\n"]
    assert not _batch_exists(db, gen, old)
    assert [c.input for c in _cases(db, other_gen, other)] == ["other\n"]


def test_execute_keeps_earlier_batches_when_not_ok(
    db: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """有 case 失败（ok=False）时不动历史。"""
    _, gen = _seed_base(db)
    old = _finished_batch(db, gen, input_="old\n")
    batch = _new_batch(db, gen, [{"args": "", "seed": 1}])
    _fake_sandbox(monkeypatch, tmp_path, results=[_result("RE", stderr=b"boom")])

    generator._execute(db, gen, batch)

    db.refresh(gen)
    assert (gen.run_status, gen.run_ok) == ("done", False)
    assert [c.input for c in _cases(db, gen, old)] == ["old\n"]


def test_execute_does_nothing_when_superseded_mid_run(
    db: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """运行期间 API 又建了更新的批次：本次 run 不再写状态、不落结果。"""
    _, gen = _seed_base(db)
    batch = _new_batch(db, gen, [{"args": "", "seed": 1}])

    def supersede(call_no: int) -> None:
        gen.run_batch = batch + 1
        gen.run_status = "pending"
        db.commit()

    _fake_sandbox(
        monkeypatch, tmp_path, results=[_result(stdout=b"late\n")], on_run=supersede
    )
    generator._execute(db, gen, batch)

    db.refresh(gen)
    assert (gen.run_batch, gen.run_status) == (batch + 1, "pending")
    assert [c.verdict for c in _cases(db, gen, batch)] == [None]


def test_clear_earlier_batches_keeps_newer(db: Session) -> None:
    _, gen = _seed_base(db)
    old = _finished_batch(db, gen, input_="old\n")
    batch = _new_batch(db, gen, [{"args": "", "seed": 1}])
    newer = _new_batch(db, gen, [{"args": "", "seed": 2}])

    generator._clear_earlier_batches(db, gen.id, batch)

    assert not _batch_exists(db, gen, old)
    assert _batch_exists(db, gen, batch)
    assert _batch_exists(db, gen, newer)
