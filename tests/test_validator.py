import json
from pathlib import Path
from types import SimpleNamespace
from typing import Self

import pytest
from celery.exceptions import Ignore
from river import ExecResult, RiverError, RootfsError

from distributary.core.config import settings
from distributary.core.languages import LANGUAGES
from distributary.core.models import Validator
from distributary.core.paths import validator_run_dir
from distributary.core.verdict import Verdict
from distributary.worker import validator
from distributary.worker.runner import BuildFailure, Program

_PROBLEM_ID = 1
_VALIDATOR_ID = 2
_RUN_ID = "a" * 32


class _Session:
    """假 SessionLocal：get(Validator, id) 返回预设的行，scalars(...) 返回预设的测试点。"""

    def __init__(self, row: object, tests: list[object]) -> None:
        self._row = row
        self._tests = tests

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc: object) -> bool:
        return False

    def get(self, model: type, _pk: int) -> object:
        assert model is Validator
        return self._row

    def scalars(self, _stmt: object) -> SimpleNamespace:
        return SimpleNamespace(all=lambda: self._tests)

    def execute(self, _stmt: object) -> None:
        # validator._run_case 会把 validator_stderr 落库，假会话记成空操作
        self.executed = _stmt

    def commit(self) -> None:
        pass


def _row(language: str = "python") -> SimpleNamespace:
    return SimpleNamespace(
        id=_VALIDATOR_ID, problem_id=_PROBLEM_ID, language=language, code="print(1)"
    )


def _test(test_id: int) -> SimpleNamespace:
    return SimpleNamespace(
        id=test_id, name=f"case{test_id}", in_path=f"/data/{test_id}.in"
    )


def _program(tmp_path: Path) -> Program:
    directory = tmp_path / "build"
    directory.mkdir(exist_ok=True)
    return Program(language=LANGUAGES["python"], dir=directory, files={})


def _result(
    status: str = "AC",
    *,
    exit_code: int | None = 0,
    signal: int | None = None,
    stderr: bytes = b"",
) -> ExecResult:
    return ExecResult(
        status=status,
        exit_code=exit_code,
        signal=signal,
        cpu_time_used_ms=1,
        wall_time_used_ms=2,
        memory_used_bytes=3,
        stdout=b"",
        stderr=stderr,
    )


def _install(
    monkeypatch: pytest.MonkeyPatch,
    *,
    row: object = None,
    tests: list[object] | None = None,
    build: object = None,
    run: object = None,
) -> list[Path]:
    """把 SessionLocal / get_river / build / run 换成假实现，返回 run 收到的输入路径。

    build / run 可以是返回值、异常实例或以输入路径为参数的函数；None 用默认的成功结果。
    """
    monkeypatch.setattr(
        validator,
        "SessionLocal",
        lambda: _Session(
            row or _row(), [_test(1), _test(2)] if tests is None else tests
        ),
    )
    monkeypatch.setattr(validator, "get_river", lambda key: object())
    inputs: list[Path] = []

    def fake_get_or_build(_river: object, _spec: object, _code: str) -> object:
        if isinstance(build, BaseException):
            raise build
        return build

    def fake_release(_program: object) -> None:
        pass

    def fake_run(
        _river: object,
        _program: object,
        input_path: Path,
        *,
        limits: object,
        args: tuple[str, ...] = (),
    ) -> ExecResult:
        assert args == ()
        inputs.append(input_path)
        if isinstance(run, BaseException):
            raise run
        if callable(run):
            return run(input_path)
        return run if isinstance(run, ExecResult) else _result()

    monkeypatch.setattr(validator, "get_or_build", fake_get_or_build)
    monkeypatch.setattr(validator, "release", fake_release)
    monkeypatch.setattr(validator, "run", fake_run)
    return inputs


def _read_result(run_dir: Path) -> dict:
    return json.loads((run_dir / "result.json").read_text(encoding="utf-8"))


@pytest.fixture
def run_dir() -> Path:
    """API 触发时建好的 run 目录（testdata_dir 已由 conftest 隔离到 tmp_path）。"""
    directory = validator_run_dir(_PROBLEM_ID, _VALIDATOR_ID, _RUN_ID)
    directory.mkdir(parents=True)
    return directory


def test_limits_for_follow_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "validator_time_limit_ms", 1234)
    monkeypatch.setattr(settings, "validator_memory_limit_kib", 64)

    limits = validator.limits_for()

    assert limits.wall_time_ms == 1234
    assert limits.cpu_time_ms == 1234
    assert limits.memory_bytes == 64 << 10
    assert limits.stack_bytes == 64 << 10
    # validator 不该有输出
    assert limits.stdout_bytes == 1 << 20


def test_execute_validates_each_test(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, run_dir: Path
) -> None:
    inputs = _install(monkeypatch, build=_program(tmp_path))

    validator.execute(_RUN_ID, _VALIDATOR_ID, [1, 2])

    # 输入按宿主路径 copy_in，不传 argv
    assert inputs == [Path("/data/1.in"), Path("/data/2.in")]
    assert (run_dir / ".lock").exists()
    result = _read_result(run_dir)
    assert result["status"] == "ok"
    assert result["error"] == ""
    assert [case["test_id"] for case in result["cases"]] == [1, 2]
    assert [case["name"] for case in result["cases"]] == ["case1", "case2"]
    assert [case["verdict"] for case in result["cases"]] == ["ACCEPTED", "ACCEPTED"]
    assert result["finished_at"]
    # 产物归还缓存（fake release 是空操作，目录不再由调用方删除）
    assert (tmp_path / "build").exists()


def test_cases_follow_the_requested_order(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, run_dir: Path
) -> None:
    _install(monkeypatch, build=_program(tmp_path))

    validator.execute(_RUN_ID, _VALIDATOR_ID, [2, 1])

    assert [case["test_id"] for case in _read_result(run_dir)["cases"]] == [2, 1]


@pytest.mark.parametrize("exit_code", [1, 2, 3, 8])
def test_testlib_exit_codes_mean_invalid_input(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, run_dir: Path, exit_code: int
) -> None:
    _install(
        monkeypatch,
        build=_program(tmp_path),
        run=_result("RE", exit_code=exit_code, stderr=b"Expected integer"),
    )

    validator.execute(_RUN_ID, _VALIDATOR_ID, [1])

    result = _read_result(run_dir)
    assert result["status"] == "failed"
    assert result["cases"][0]["verdict"] == "WRONG_ANSWER"
    assert result["cases"][0]["exit_code"] == exit_code
    assert result["cases"][0]["stderr"] == "Expected integer"


@pytest.mark.parametrize(
    ("exit_code", "signal"), [(42, None), (127, None), (None, 11), (0, 9)]
)
def test_other_failures_are_validator_errors(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    run_dir: Path,
    exit_code: int | None,
    signal: int | None,
) -> None:
    _install(
        monkeypatch,
        build=_program(tmp_path),
        run=_result("RE", exit_code=exit_code, signal=signal),
    )

    validator.execute(_RUN_ID, _VALIDATOR_ID, [1])

    result = _read_result(run_dir)
    assert result["status"] == "failed"
    assert result["cases"][0]["verdict"] == "RUNTIME_ERROR"


def test_time_limit_is_reported(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, run_dir: Path
) -> None:
    _install(monkeypatch, build=_program(tmp_path), run=_result("TLE"))

    validator.execute(_RUN_ID, _VALIDATOR_ID, [1])

    result = _read_result(run_dir)
    assert result["status"] == "failed"
    assert result["cases"][0]["verdict"] == "TIME_LIMIT_EXCEEDED"


def test_stderr_is_truncated(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, run_dir: Path
) -> None:
    _install(
        monkeypatch,
        build=_program(tmp_path),
        run=_result("RE", exit_code=3, stderr=b"x" * (20 << 10)),
    )

    validator.execute(_RUN_ID, _VALIDATOR_ID, [1])

    assert len(_read_result(run_dir)["cases"][0]["stderr"]) == 8 << 10


def test_deleted_test_has_no_verdict(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, run_dir: Path
) -> None:
    inputs = _install(monkeypatch, build=_program(tmp_path), tests=[_test(1)])

    validator.execute(_RUN_ID, _VALIDATOR_ID, [1, 2])

    result = _read_result(run_dir)
    assert inputs == [Path("/data/1.in")]
    assert result["status"] == "failed"
    assert result["cases"][1]["test_id"] == 2
    assert result["cases"][1]["verdict"] is None
    assert result["cases"][1]["message"] == "测试点已删除"


def test_missing_input_is_system_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, run_dir: Path
) -> None:
    def run(input_path: Path) -> ExecResult:
        if input_path.name == "1.in":
            raise FileNotFoundError("no such file")
        return _result()

    _install(monkeypatch, build=_program(tmp_path), run=run)

    validator.execute(_RUN_ID, _VALIDATOR_ID, [1, 2])

    result = _read_result(run_dir)
    assert result["status"] == "failed"
    assert result["cases"][0]["verdict"] == "SYSTEM_ERROR"
    assert result["cases"][0]["message"] == "no such file"
    assert result["cases"][1]["verdict"] == "ACCEPTED"


def test_case_river_error_is_system_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, run_dir: Path
) -> None:
    def run(input_path: Path) -> ExecResult:
        if input_path.name == "1.in":
            raise RiverError("boom")
        return _result()

    _install(monkeypatch, build=_program(tmp_path), run=run)

    validator.execute(_RUN_ID, _VALIDATOR_ID, [1, 2])

    result = _read_result(run_dir)
    assert result["status"] == "failed"
    assert result["cases"][0]["verdict"] == "SYSTEM_ERROR"
    assert result["cases"][1]["verdict"] == "ACCEPTED"


def test_build_failure_is_reported(
    monkeypatch: pytest.MonkeyPatch, run_dir: Path
) -> None:
    _install(
        monkeypatch,
        build=BuildFailure(
            status=Verdict.COMPILE_ERROR, log="boom", cpu_time_ms=1, memory_bytes=2
        ),
    )

    validator.execute(_RUN_ID, _VALIDATOR_ID, [1])

    result = _read_result(run_dir)
    assert result["status"] == "failed"
    assert result["build"] == {
        "status": "COMPILE_ERROR",
        "log": "boom",
        "time_ms": 1,
        "memory_bytes": 2,
    }
    assert result["cases"] == []


def test_environment_error_is_reported(
    monkeypatch: pytest.MonkeyPatch, run_dir: Path
) -> None:
    _install(monkeypatch, build=FileNotFoundError("rootfs 不存在"))

    validator.execute(_RUN_ID, _VALIDATOR_ID, [1])

    result = _read_result(run_dir)
    assert result["status"] == "error"
    assert "FileNotFoundError" in result["error"]
    assert "rootfs" in result["error"]


def test_unknown_language_is_reported(
    monkeypatch: pytest.MonkeyPatch, run_dir: Path
) -> None:
    _install(monkeypatch, row=_row("rust"))

    validator.execute(_RUN_ID, _VALIDATOR_ID, [1])

    result = _read_result(run_dir)
    assert result["status"] == "error"
    assert "rust" in result["error"]


def test_fatal_river_error_aborts_the_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, run_dir: Path
) -> None:
    inputs = _install(monkeypatch, build=_program(tmp_path), run=RootfsError("bad"))

    validator.execute(_RUN_ID, _VALIDATOR_ID, [1, 2])

    result = _read_result(run_dir)
    assert result["status"] == "error"
    assert "RootfsError" in result["error"]
    # 评测机故障不逐个重试
    assert inputs == [Path("/data/1.in")]
    assert result["cases"] == []


def test_unexpected_error_writes_error_result_and_reraises(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, run_dir: Path
) -> None:
    _install(monkeypatch, build=_program(tmp_path), run=RuntimeError("bug"))

    with pytest.raises(RuntimeError):
        validator.execute(_RUN_ID, _VALIDATOR_ID, [1])

    result = _read_result(run_dir)
    assert result["status"] == "error"
    assert result["error"] == "RuntimeError: bug"


def test_duplicate_run_is_ignored(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, run_dir: Path
) -> None:
    inputs = _install(monkeypatch, build=_program(tmp_path))
    (run_dir / ".lock").touch()

    with pytest.raises(Ignore):
        validator.execute(_RUN_ID, _VALIDATOR_ID, [1])

    assert inputs == []
    assert not (run_dir / "result.json").exists()


def test_deleted_validator_is_skipped(
    monkeypatch: pytest.MonkeyPatch, run_dir: Path
) -> None:
    monkeypatch.setattr(validator, "SessionLocal", lambda: _Session(None, []))

    validator.execute(_RUN_ID, _VALIDATOR_ID, [1])

    assert not (run_dir / "result.json").exists()


def test_missing_run_dir_is_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch)

    validator.execute("b" * 32, _VALIDATOR_ID, [1])

    assert not validator_run_dir(_PROBLEM_ID, _VALIDATOR_ID, "b" * 32).exists()
