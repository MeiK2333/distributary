from distributary.core.languages import LANGUAGES
from distributary.worker.runner import Limits, run_command

_JAVA = LANGUAGES["java"]
_PYTHON = LANGUAGES["python"]
_CPP = LANGUAGES["cpp"]


def _limits(memory_mb: int) -> Limits:
    return Limits(wall_time_ms=3000, memory_bytes=memory_mb << 20)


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
