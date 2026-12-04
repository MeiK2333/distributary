import pytest
from river import ExecResult

from distributary.core.languages import LANGUAGES
from distributary.core.verdict import Verdict
from distributary.worker.sandbox import verdict_of
from distributary.worker.solver import judge, limits_for, run_ok


def _result(status: str, *, stderr: bytes = b"") -> ExecResult:
    return ExecResult(
        status=status,
        exit_code=0 if status == "AC" else 1,
        signal=None,
        error=None,
        stdout=b"",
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
