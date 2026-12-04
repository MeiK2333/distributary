import json
from pathlib import Path
from types import SimpleNamespace
from typing import Self

import pytest
from celery.exceptions import Ignore
from river import ExecResult, RiverError, RootfsError

from distributary.core.config import settings
from distributary.core.languages import LANGUAGES
from distributary.core.models import Generator
from distributary.core.paths import generator_run_dir
from distributary.core.verdict import Verdict
from distributary.worker import generator
from distributary.worker.runner import BuildFailure, Program

_PROBLEM_ID = 1
_GENERATOR_ID = 2
_RUN_ID = "a" * 32


class _Session:
    """假 SessionLocal：get(Generator, id) 返回预设的行。"""

    def __init__(self, row: object) -> None:
        self._row = row

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc: object) -> bool:
        return False

    def get(self, model: type, _pk: int) -> object:
        assert model is Generator
        return self._row


def _row(language: str = "python") -> SimpleNamespace:
    return SimpleNamespace(
        id=_GENERATOR_ID, problem_id=_PROBLEM_ID, language=language, code="print(1)"
    )


def _program(tmp_path: Path) -> Program:
    directory = tmp_path / "build"
    directory.mkdir(exist_ok=True)
    return Program(language=LANGUAGES["python"], dir=directory, files={})


def _result(
    status: str = "AC", *, stdout: bytes = b"", stderr: bytes = b""
) -> ExecResult:
    return ExecResult(
        status=status,
        exit_code=0 if status == "AC" else 1,
        signal=None,
        cpu_time_used_ms=1,
        wall_time_used_ms=2,
        memory_used_bytes=3,
        stdout=stdout,
        stderr=stderr,
    )


def _install(
    monkeypatch: pytest.MonkeyPatch,
    *,
    row: object = None,
    build: object = None,
    run: object = None,
) -> list[list[str]]:
    """把 SessionLocal / get_river / build / run 换成假实现，返回 run 收到的 argv 列表。

    build / run 可以是返回值、异常实例或以 argv 为参数的函数；None 用默认的成功结果。
    """
    monkeypatch.setattr(generator, "SessionLocal", lambda: _Session(row or _row()))
    monkeypatch.setattr(generator, "get_river", lambda key: object())
    calls: list[list[str]] = []

    def fake_build(_river: object, _spec: object, _code: str) -> object:
        if isinstance(build, BaseException):
            raise build
        return build

    def fake_run(
        _river: object,
        _program: object,
        _input_path: object,
        *,
        limits: object,
        args: tuple[str, ...] = (),
    ) -> ExecResult:
        calls.append(list(args))
        if isinstance(run, BaseException):
            raise run
        if callable(run):
            return run(list(args))
        return run if isinstance(run, ExecResult) else _result(stdout=b"data\n")

    monkeypatch.setattr(generator, "build", fake_build)
    monkeypatch.setattr(generator, "run", fake_run)
    return calls


def _read_result(run_dir: Path) -> dict:
    return json.loads((run_dir / "result.json").read_text(encoding="utf-8"))


@pytest.fixture
def run_dir() -> Path:
    """API 触发时建好的 run 目录（testdata_dir 已由 conftest 隔离到 tmp_path）。"""
    directory = generator_run_dir(_PROBLEM_ID, _GENERATOR_ID, _RUN_ID)
    directory.mkdir(parents=True)
    return directory


def test_limits_for_follow_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "generator_time_limit_ms", 1234)
    monkeypatch.setattr(settings, "generator_memory_limit_kib", 64)
    monkeypatch.setattr(settings, "testdata_file_size_limit_bytes", 4096)

    limits = generator.limits_for()

    assert limits.wall_time_ms == 1234
    assert limits.cpu_time_ms == 1234
    assert limits.memory_bytes == 64 << 10
    assert limits.stack_bytes == 64 << 10
    # 输出上限 = 测试点文件上限：超限即 OLE，不落盘
    assert limits.stdout_bytes == 4096


def test_execute_writes_inputs_and_result(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, run_dir: Path
) -> None:
    outputs = {"1": b"one\n", "2": b"two\n"}
    calls = _install(
        monkeypatch,
        build=_program(tmp_path),
        run=lambda args: _result(stdout=outputs[args[0]]),
    )

    generator.execute(_RUN_ID, _GENERATOR_ID, [{"args": "1"}, {"args": "2"}])

    assert calls == [["1"], ["2"]]
    assert (run_dir / "1.in").read_bytes() == b"one\n"
    assert (run_dir / "2.in").read_bytes() == b"two\n"
    assert (run_dir / ".lock").exists()
    result = _read_result(run_dir)
    assert result["status"] == "ok"
    assert result["error"] == ""
    assert result["total_bytes"] == 8
    assert [case["index"] for case in result["cases"]] == [1, 2]
    assert [case["verdict"] for case in result["cases"]] == ["ACCEPTED", "ACCEPTED"]
    assert [case["in_size"] for case in result["cases"]] == [4, 4]
    assert result["finished_at"]
    # 构建产物用完即删
    assert not (tmp_path / "build").exists()


def test_argv_is_split_with_shlex(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, run_dir: Path
) -> None:
    calls = _install(monkeypatch, build=_program(tmp_path), run=_result())

    generator.execute(
        _RUN_ID, _GENERATOR_ID, [{"args": '3 --name "two words"'}, {"args": ""}]
    )

    assert calls == [["3", "--name", "two words"], []]


def test_failed_case_writes_no_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, run_dir: Path
) -> None:
    _install(
        monkeypatch,
        build=_program(tmp_path),
        run=lambda args: (
            _result("TLE", stdout=b"partial", stderr=b"boom")
            if args == ["2"]
            else _result(stdout=b"ok\n")
        ),
    )

    generator.execute(_RUN_ID, _GENERATOR_ID, [{"args": "1"}, {"args": "2"}])

    result = _read_result(run_dir)
    assert result["status"] == "failed"
    assert result["cases"][1]["verdict"] == "TIME_LIMIT_EXCEEDED"
    assert result["cases"][1]["stderr"] == "boom"
    assert result["cases"][1]["in_size"] == 0
    assert (run_dir / "1.in").read_bytes() == b"ok\n"
    assert not (run_dir / "2.in").exists()


def test_stderr_is_truncated(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, run_dir: Path
) -> None:
    _install(
        monkeypatch,
        build=_program(tmp_path),
        run=_result("RE", stderr=b"x" * (20 << 10)),
    )

    generator.execute(_RUN_ID, _GENERATOR_ID, [{"args": ""}])

    assert len(_read_result(run_dir)["cases"][0]["stderr"]) == 8 << 10


def test_build_failure_is_reported(
    monkeypatch: pytest.MonkeyPatch, run_dir: Path
) -> None:
    _install(
        monkeypatch,
        build=BuildFailure(
            status=Verdict.COMPILE_ERROR, log="boom", cpu_time_ms=1, memory_bytes=2
        ),
    )

    generator.execute(_RUN_ID, _GENERATOR_ID, [{"args": "1"}])

    result = _read_result(run_dir)
    assert result["status"] == "failed"
    assert result["build"] == {
        "status": "COMPILE_ERROR",
        "log": "boom",
        "time_ms": 1,
        "memory_bytes": 2,
    }
    assert result["cases"] == []
    assert not (run_dir / "1.in").exists()


def test_environment_error_is_reported(
    monkeypatch: pytest.MonkeyPatch, run_dir: Path
) -> None:
    _install(monkeypatch, build=FileNotFoundError("rootfs 不存在"))

    generator.execute(_RUN_ID, _GENERATOR_ID, [{"args": "1"}])

    result = _read_result(run_dir)
    assert result["status"] == "error"
    assert "FileNotFoundError" in result["error"]
    assert "rootfs" in result["error"]


def test_unknown_language_is_reported(
    monkeypatch: pytest.MonkeyPatch, run_dir: Path
) -> None:
    _install(monkeypatch, row=_row("rust"))

    generator.execute(_RUN_ID, _GENERATOR_ID, [{"args": "1"}])

    result = _read_result(run_dir)
    assert result["status"] == "error"
    assert "rust" in result["error"]


def test_total_bytes_limit_stops_the_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, run_dir: Path
) -> None:
    monkeypatch.setattr(settings, "generator_run_total_bytes_limit", 3)
    _install(monkeypatch, build=_program(tmp_path), run=_result(stdout=b"ab"))

    generator.execute(_RUN_ID, _GENERATOR_ID, [{"args": "1"}, {"args": "2"}])

    result = _read_result(run_dir)
    assert result["status"] == "error"
    assert "总量" in result["error"]
    # 越线的那一组不落盘
    assert [case["index"] for case in result["cases"]] == [1]
    assert (run_dir / "1.in").exists()
    assert not (run_dir / "2.in").exists()


def test_case_river_error_is_system_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, run_dir: Path
) -> None:
    attempts = {"n": 0}

    def run(_args: list[str]) -> ExecResult:
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise RiverError("boom")
        return _result(stdout=b"ok\n")

    _install(monkeypatch, build=_program(tmp_path), run=run)

    generator.execute(_RUN_ID, _GENERATOR_ID, [{"args": "1"}, {"args": "2"}])

    result = _read_result(run_dir)
    assert result["status"] == "failed"
    assert result["cases"][0]["verdict"] == "SYSTEM_ERROR"
    assert result["cases"][0]["message"] == "boom"
    assert result["cases"][1]["verdict"] == "ACCEPTED"
    assert (run_dir / "2.in").read_bytes() == b"ok\n"


def test_fatal_river_error_aborts_the_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, run_dir: Path
) -> None:
    calls = _install(monkeypatch, build=_program(tmp_path), run=RootfsError("bad"))

    generator.execute(_RUN_ID, _GENERATOR_ID, [{"args": "1"}, {"args": "2"}])

    result = _read_result(run_dir)
    assert result["status"] == "error"
    assert "RootfsError" in result["error"]
    # 评测机故障不逐组重试
    assert calls == [["1"]]
    assert result["cases"] == []


def test_unexpected_error_writes_error_result_and_reraises(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, run_dir: Path
) -> None:
    _install(monkeypatch, build=_program(tmp_path), run=RuntimeError("bug"))

    with pytest.raises(RuntimeError):
        generator.execute(_RUN_ID, _GENERATOR_ID, [{"args": "1"}])

    result = _read_result(run_dir)
    assert result["status"] == "error"
    assert result["error"] == "RuntimeError: bug"


def test_duplicate_run_is_ignored(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, run_dir: Path
) -> None:
    calls = _install(monkeypatch, build=_program(tmp_path))
    (run_dir / ".lock").touch()

    with pytest.raises(Ignore):
        generator.execute(_RUN_ID, _GENERATOR_ID, [{"args": "1"}])

    assert calls == []
    assert not (run_dir / "result.json").exists()


def test_deleted_generator_is_skipped(
    monkeypatch: pytest.MonkeyPatch, run_dir: Path
) -> None:
    monkeypatch.setattr(generator, "SessionLocal", lambda: _Session(None))

    generator.execute(_RUN_ID, _GENERATOR_ID, [{"args": "1"}])

    assert not (run_dir / "result.json").exists()


def test_missing_run_dir_is_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch)

    generator.execute("b" * 32, _GENERATOR_ID, [{"args": "1"}])

    assert not generator_run_dir(_PROBLEM_ID, _GENERATOR_ID, "b" * 32).exists()
