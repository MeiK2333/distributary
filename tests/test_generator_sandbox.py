import json
from pathlib import Path
from typing import Self

import pytest

from distributary.core.config import settings
from distributary.core.paths import generator_run_dir
from distributary.worker import generator

_PROBLEM_ID = 7
_GENERATOR_ID = 9

# scripts/seed/A/generator.cpp 同款：testlib 版代码靠 rootfs 里的 /usr/include/testlib.h
TESTLIB_GEN = (
    "#include <testlib.h>\n"
    "int main(int argc, char* argv[]) {\n"
    "    registerGen(argc, argv, 1);\n"
    '    std::cout << rnd.next(0LL, 1000000000LL) << " " << rnd.next(0LL, 1000000000LL) << "\\n";\n'
    "}\n"
)


class _Session:
    def __init__(self, language: str, code: str) -> None:
        self._row = type(
            "Row",
            (),
            {
                "id": _GENERATOR_ID,
                "problem_id": _PROBLEM_ID,
                "language": language,
                "code": code,
            },
        )

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc: object) -> bool:
        return False

    def get(self, _model: type, _pk: int) -> object:
        return self._row


def _execute(
    monkeypatch: pytest.MonkeyPatch,
    rootfs_dir: Path,
    run_id: str,
    language: str,
    code: str,
    *args: str,
) -> tuple[Path, dict]:
    if not (rootfs_dir / language).is_dir():
        pytest.skip(f"rootfs 未构建：{rootfs_dir / language}")
    monkeypatch.setattr(generator, "SessionLocal", lambda: _Session(language, code))
    directory = generator_run_dir(_PROBLEM_ID, _GENERATOR_ID, run_id)
    directory.mkdir(parents=True)
    generator.execute(run_id, _GENERATOR_ID, [{"args": arg} for arg in args])

    result = json.loads((directory / "result.json").read_text(encoding="utf-8"))
    return directory, result


@pytest.mark.sandbox
def test_testlib_generator_runs_each_case(
    monkeypatch: pytest.MonkeyPatch, rootfs_dir: Path
) -> None:
    directory, result = _execute(
        monkeypatch, rootfs_dir, "c" * 32, "cpp", TESTLIB_GEN, "1", "2", "3"
    )

    assert result["status"] == "ok", result
    assert [case["verdict"] for case in result["cases"]] == ["ACCEPTED"] * 3
    for index in (1, 2, 3):
        data = (directory / f"{index}.in").read_text(encoding="utf-8")
        assert len(data.split()) == 2
    # 同一命令行再跑一次，输出逐字节一致
    again, _ = _execute(
        monkeypatch, rootfs_dir, "d" * 32, "cpp", TESTLIB_GEN, "1", "2", "3"
    )
    for index in (1, 2, 3):
        assert (again / f"{index}.in").read_bytes() == (
            directory / f"{index}.in"
        ).read_bytes()


@pytest.mark.sandbox
def test_time_limit_is_enforced(
    monkeypatch: pytest.MonkeyPatch, rootfs_dir: Path
) -> None:
    monkeypatch.setattr(settings, "generator_time_limit_ms", 1000)

    directory, result = _execute(
        monkeypatch, rootfs_dir, "c" * 32, "python", "while True:\n    pass\n", "1"
    )

    assert result["status"] == "failed"
    assert result["cases"][0]["verdict"] == "TIME_LIMIT_EXCEEDED"
    assert not (directory / "1.in").exists()


@pytest.mark.sandbox
def test_output_limit_is_enforced(
    monkeypatch: pytest.MonkeyPatch, rootfs_dir: Path
) -> None:
    monkeypatch.setattr(settings, "testdata_file_size_limit_bytes", 1024)

    directory, result = _execute(
        monkeypatch, rootfs_dir, "c" * 32, "python", 'print("x" * 100000)\n', "1"
    )

    assert result["status"] == "failed"
    assert result["cases"][0]["verdict"] == "OUTPUT_LIMIT_EXCEEDED"
    assert not (directory / "1.in").exists()
