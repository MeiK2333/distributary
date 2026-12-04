import json
from pathlib import Path
from types import SimpleNamespace
from typing import Self

import pytest

from distributary.core.config import settings
from distributary.core.paths import validator_run_dir
from distributary.worker import validator

_PROBLEM_ID = 7
_VALIDATOR_ID = 9

# scripts/seed/A/validator.cpp 同款：testlib 版代码靠 rootfs 里的 /usr/include/testlib.h
TESTLIB_VALIDATOR = (
    "#include <testlib.h>\n"
    "int main(int argc, char* argv[]) {\n"
    "    registerValidation(argc, argv);\n"
    '    inf.readLong(0LL, 1000000000LL, "a");\n'
    "    inf.readSpace();\n"
    '    inf.readLong(0LL, 1000000000LL, "b");\n'
    "    inf.readEoln();\n"
    "    inf.readEof();\n"
    "}\n"
)


class _Session:
    def __init__(self, language: str, code: str, tests: list[SimpleNamespace]) -> None:
        self._row = SimpleNamespace(
            id=_VALIDATOR_ID,
            problem_id=_PROBLEM_ID,
            language=language,
            code=code,
        )
        self._tests = tests

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc: object) -> bool:
        return False

    def get(self, _model: type, _pk: int) -> object:
        return self._row

    def scalars(self, _stmt: object) -> SimpleNamespace:
        return SimpleNamespace(all=lambda: self._tests)


def _execute(
    monkeypatch: pytest.MonkeyPatch,
    rootfs_dir: Path,
    tmp_path: Path,
    run_id: str,
    language: str,
    code: str,
    *inputs: bytes,
) -> dict:
    if not (rootfs_dir / language).is_dir():
        pytest.skip(f"rootfs 未构建：{rootfs_dir / language}")
    tests: list[SimpleNamespace] = []
    for index, data in enumerate(inputs, start=1):
        path = tmp_path / f"{index}.in"
        path.write_bytes(data)
        tests.append(SimpleNamespace(id=index, name=str(index), in_path=str(path)))
    monkeypatch.setattr(
        validator, "SessionLocal", lambda: _Session(language, code, tests)
    )
    directory = validator_run_dir(_PROBLEM_ID, _VALIDATOR_ID, run_id)
    directory.mkdir(parents=True)
    validator.execute(run_id, _VALIDATOR_ID, [test.id for test in tests])

    return json.loads((directory / "result.json").read_text(encoding="utf-8"))


@pytest.mark.sandbox
def test_testlib_validator_accepts_valid_input(
    monkeypatch: pytest.MonkeyPatch, rootfs_dir: Path, tmp_path: Path
) -> None:
    result = _execute(
        monkeypatch,
        rootfs_dir,
        tmp_path,
        "c" * 32,
        "cpp",
        TESTLIB_VALIDATOR,
        b"1 2\n",
        b"0 1000000000\n",
    )

    assert result["status"] == "ok", result
    assert [case["verdict"] for case in result["cases"]] == ["ACCEPTED", "ACCEPTED"]


@pytest.mark.sandbox
def test_testlib_validator_rejects_invalid_input(
    monkeypatch: pytest.MonkeyPatch, rootfs_dir: Path, tmp_path: Path
) -> None:
    result = _execute(
        monkeypatch,
        rootfs_dir,
        tmp_path,
        "c" * 32,
        "cpp",
        TESTLIB_VALIDATOR,
        b"1 2\n",
        b"x\n",
        b"1\n",
    )

    assert result["status"] == "failed", result
    assert [case["verdict"] for case in result["cases"]] == [
        "ACCEPTED",
        "WRONG_ANSWER",
        "WRONG_ANSWER",
    ]
    # testlib 的 validator 经 inf 报错一律是 _fail（退出码 3），原因打在 stderr
    for case in result["cases"][1:]:
        assert case["exit_code"] == 3
        assert case["stderr"].strip()


@pytest.mark.sandbox
def test_time_limit_is_enforced(
    monkeypatch: pytest.MonkeyPatch, rootfs_dir: Path, tmp_path: Path
) -> None:
    monkeypatch.setattr(settings, "validator_time_limit_ms", 1000)

    result = _execute(
        monkeypatch,
        rootfs_dir,
        tmp_path,
        "c" * 32,
        "python",
        "while True:\n    pass\n",
        b"1 2\n",
    )

    assert result["status"] == "failed"
    assert result["cases"][0]["verdict"] == "TIME_LIMIT_EXCEEDED"
