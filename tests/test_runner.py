import pytest
from river import ExecResult

from distributary.core.languages import LANGUAGES
from distributary.core.verdict import Verdict
from distributary.worker.runner import Limits, judge, run_command
from distributary.worker.sandbox import verdict_of

_JAVA = LANGUAGES["java"]
_PYTHON = LANGUAGES["python"]
_CPP = LANGUAGES["cpp"]


def _limits(memory_mb: int) -> Limits:
    return Limits(wall_time_ms=3000, memory_bytes=memory_mb << 20)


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


def test_java_heap_and_stack_from_memory_limit() -> None:
    command = run_command(_JAVA, _limits(256))
    assert "-Xss256m" in command
    assert "-Xmx160m" in command  # 256 × 3 / 4 - 32


def test_java_heap_has_floor() -> None:
    command = run_command(_JAVA, _limits(64))
    assert "-Xss64m" in command
    assert "-Xmx32m" in command  # max(48 - 32, 32)


def test_commands_without_placeholders_are_unchanged() -> None:
    assert run_command(_PYTHON, _limits(256)) == _PYTHON.run
    assert run_command(_CPP, _limits(256)) == _CPP.run


def test_limits_defaults() -> None:
    limits = Limits(wall_time_ms=1, memory_bytes=2)
    assert limits.cpu_time_ms is None
    assert limits.stack_bytes is None
    assert limits.stdout_bytes == 64 << 20
    assert limits.stderr_bytes == 8 << 20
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
    assert judge(_result("AC"), _PYTHON) is Verdict.ACCEPTED


def test_judge_maps_java_oom_to_mle() -> None:
    result = _result(
        "RE", stderr=b'Exception in thread "main" java.lang.OutOfMemoryError\n'
    )
    assert judge(result, _JAVA) is Verdict.MEMORY_LIMIT_EXCEEDED
    assert judge(result, _PYTHON) is Verdict.RUNTIME_ERROR


def test_judge_keeps_stack_overflow_as_re() -> None:
    result = _result("RE", stderr=b"java.lang.StackOverflowError")
    assert judge(result, _JAVA) is Verdict.RUNTIME_ERROR
