from pathlib import Path
from types import SimpleNamespace

import pytest
from river import ExecResult

from distributary.core.languages import LANGUAGES
from distributary.core.verdict import Verdict
from distributary.worker.runner import judge
from distributary.worker.sandbox import verdict_of
from distributary.worker.solver import _evaluate, limits_for, run_ok


def _result(status: str, *, stdout: bytes = b"", stderr: bytes = b"") -> ExecResult:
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


def test_limits_for() -> None:
    limits = limits_for(1000, 65536)
    assert limits.cpu_time_ms == 1000
    assert limits.wall_time_ms == 3000
    assert limits.memory_bytes == 65536 * 1024
    assert limits.stack_bytes == limits.memory_bytes
    assert limits.proc_limit == 64


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        ("TLE", Verdict.TIME_LIMIT_EXCEEDED),
        ("MLE", Verdict.MEMORY_LIMIT_EXCEEDED),
        ("OLE", Verdict.OUTPUT_LIMIT_EXCEEDED),
        ("RE", Verdict.RUNTIME_ERROR),
        ("AC", None),
        ("XX", Verdict.SYSTEM_ERROR),
    ],
)
def test_verdict_of(status: str, expected: Verdict | None) -> None:
    assert verdict_of(_result(status)) is expected


def test_judge_accepts_exit_zero() -> None:
    assert judge(_result("AC"), LANGUAGES["python"]) is Verdict.ACCEPTED


def test_judge_maps_java_oom_to_mle() -> None:
    result = _result(
        "RE", stderr=b'Exception in thread "main" java.lang.OutOfMemoryError\n'
    )
    assert judge(result, LANGUAGES["java"]) is Verdict.MEMORY_LIMIT_EXCEEDED
    assert judge(result, LANGUAGES["python"]) is Verdict.RUNTIME_ERROR


def test_judge_keeps_stack_overflow_as_re() -> None:
    result = _result("RE", stderr=b"java.lang.StackOverflowError")
    assert judge(result, LANGUAGES["java"]) is Verdict.RUNTIME_ERROR


@pytest.mark.parametrize(
    ("expected", "matched", "ok"),
    [
        ("ACCEPTED", [True, True], True),
        ("ACCEPTED", [True, False], False),
        ("ACCEPTED", [], True),
        ("WRONG_ANSWER", [False, True], True),
        ("WRONG_ANSWER", [False, False], False),
        ("WRONG_ANSWER", [], False),
        ("TIME_LIMIT_EXCEEDED", [True, False], True),
    ],
)
def test_run_ok(expected: str, matched: list[bool], ok: bool) -> None:
    assert run_ok(expected, matched) is ok


@pytest.mark.parametrize("standard", [True, False])
@pytest.mark.parametrize(
    ("answer", "stdout", "expected"),
    [
        (b"same\n", b"same\n", Verdict.ACCEPTED),
        (b"old\n", b"new\n", Verdict.WRONG_ANSWER),
    ],
)
def test_evaluate_never_changes_answer_or_test(
    tmp_path: Path,
    standard: bool,
    answer: bytes,
    stdout: bytes,
    expected: Verdict,
) -> None:
    ans_path = tmp_path / "test.ans"
    ans_path.write_bytes(answer)
    test = SimpleNamespace(
        id=1, name="test", ans_path=str(ans_path), ans_size=123, verified=False
    )
    solver = SimpleNamespace(standard=standard, expected=Verdict.ACCEPTED.value)
    problem = SimpleNamespace(mode="standard")

    evaluated = _evaluate(
        solver, problem, LANGUAGES["python"], test, _result("AC", stdout=stdout)
    )

    assert evaluated.verdict is expected
    assert evaluated.compared
    assert ans_path.read_bytes() == answer
    assert test.ans_size == 123
    assert test.verified is False


@pytest.mark.parametrize("answer", [None, b""])
def test_evaluate_does_not_generate_missing_or_empty_answer(
    tmp_path: Path, answer: bytes | None
) -> None:
    ans_path = tmp_path / "test.ans"
    if answer is not None:
        ans_path.write_bytes(answer)
    test = SimpleNamespace(
        id=1, name="test", ans_path=str(ans_path), ans_size=0, verified=False
    )
    solver = SimpleNamespace(standard=True, expected=Verdict.ACCEPTED.value)
    problem = SimpleNamespace(mode="standard")

    evaluated = _evaluate(
        solver, problem, LANGUAGES["python"], test, _result("AC", stdout=b"new\n")
    )

    assert evaluated.verdict is Verdict.ACCEPTED
    assert not evaluated.compared
    assert (ans_path.read_bytes() if ans_path.exists() else None) == answer
    assert test.ans_size == 0
    assert test.verified is False


def test_special_standard_skips_compare_without_overwriting(tmp_path: Path) -> None:
    ans_path = tmp_path / "test.ans"
    ans_path.write_bytes(b"old\n")
    test = SimpleNamespace(
        id=1, name="test", ans_path=str(ans_path), ans_size=4, verified=False
    )
    solver = SimpleNamespace(standard=True, expected=Verdict.ACCEPTED.value)
    problem = SimpleNamespace(mode="special")

    evaluated = _evaluate(
        solver, problem, LANGUAGES["python"], test, _result("AC", stdout=b"new\n")
    )

    assert evaluated.verdict is Verdict.ACCEPTED
    assert not evaluated.compared
    assert ans_path.read_bytes() == b"old\n"
    assert test.ans_size == 4
    assert test.verified is False
