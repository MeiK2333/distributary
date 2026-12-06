from types import SimpleNamespace
from typing import Any, Self

import pytest

from distributary.core.models import Problem

# 别名导入：testexec_run_dir 会被 pytest 当成测试函数收集
from distributary.core.paths import (
    testexec_run_dir as _testexec_run_dir,
)
from distributary.worker import testexec

_PROBLEM_ID = 11
_RUN_ID = "b" * 32

# validator：输入必须是纯数字，否则非 0 退出（输入不合法）；solver：输出固定 "1"
VALIDATOR_CODE = "import sys\ndata = sys.stdin.read().strip()\nassert data.isdigit()\n"
SOLVER_CODE = 'print("1")\n'
# SPJ 的 checker：读 out.txt 与 ans.txt，相等才退出 0（testlib 不参与，纯 python 检查）
CHECKER_CODE = (
    "import sys\n"
    "out = open('out.txt').read()\n"
    "ans = open('ans.txt').read()\n"
    "sys.exit(0 if out == ans else 1)\n"
)


class _Session:
    """假库会话：execute_all 的读路径 + _write_result 的逐行回写路径。"""

    def __init__(
        self,
        tests: list[SimpleNamespace],
        mode: str = "standard",
        no_validator: bool = False,
    ) -> None:
        self._problem = SimpleNamespace(
            id=_PROBLEM_ID,
            mode=mode,
            time_limit=1000,
            memory_limit=262144,
        )
        checker = (
            None
            if mode == "standard"
            else SimpleNamespace(id=3, language="python", code=CHECKER_CODE)
        )
        self._assets = (
            []
            if no_validator
            else [SimpleNamespace(id=1, language="python", code=VALIDATOR_CODE)]
        )
        self._assets.append(SimpleNamespace(id=2, language="python", code=SOLVER_CODE))
        # 标准赛制的 checker 读出来就是 None，也要占一次 scalar 调用
        self._assets.append(checker)
        self._tests_by_id = {test.id: test for test in tests}
        self._no_validator = no_validator
        self._scalar_calls = 0

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc: object) -> bool:
        return False

    def get(self, model: type, pk: int) -> Any:
        if model is Problem:
            return self._problem
        return self._tests_by_id.get(pk)

    def scalar(self, _stmt: object) -> Any:
        # 调用顺序固定：validator → solver → checker；无 validator 时第一次返回 None
        self._scalar_calls += 1
        if self._no_validator and self._scalar_calls == 1:
            return None
        return self._assets.pop(0)

    def scalars(self, _stmt: object) -> SimpleNamespace:
        return SimpleNamespace(all=lambda: list(self._tests_by_id.values()))

    def commit(self) -> None:
        pass


def _make_tests(tmp_path: Any) -> list[SimpleNamespace]:
    rows = []
    for index, (in_data, ans_data) in enumerate(
        [(b"1\n", b"1\n"), (b"garbage\n", b"1\n")], start=1
    ):
        in_path = tmp_path / f"{index}.in"
        ans_path = tmp_path / f"{index}.ans"
        in_path.write_bytes(in_data)
        ans_path.write_bytes(ans_data)
        rows.append(
            SimpleNamespace(
                id=index,
                in_path=str(in_path),
                ans_path=str(ans_path),
                validated=None,
                validator_id=None,
                solved=None,
                solver_id=None,
                checked=None,
                checker_id=None,
            )
        )
    return rows


def _run_batch(
    monkeypatch: pytest.MonkeyPatch,
    rootfs_dir,
    tests: list[SimpleNamespace],
    mode: str = "standard",
    no_validator: bool = False,
) -> None:
    if not (rootfs_dir / "python").is_dir():
        pytest.skip("rootfs 未构建：python")
    monkeypatch.setattr(
        testexec, "SessionLocal", lambda: _Session(tests, mode, no_validator)
    )
    directory = _testexec_run_dir(_PROBLEM_ID, _RUN_ID)
    directory.mkdir(parents=True)
    testexec.execute_all(_RUN_ID, _PROBLEM_ID, [test.id for test in tests])
    status = directory / "status.json"
    assert status.is_file(), "worker 应写出批次终态"
    assert '"status": "ok"' in status.read_text(encoding="utf-8")


@pytest.mark.sandbox
def test_execute_all_standard_mode_short_circuits(
    monkeypatch: pytest.MonkeyPatch, rootfs_dir, tmp_path
) -> None:
    tests = _make_tests(tmp_path)
    _run_batch(monkeypatch, rootfs_dir, tests)

    # 测试点 1：三阶段全通过
    first = tests[0]
    assert first.validated is True
    assert first.solved is True
    assert first.checked is True
    # 测试点 2：validator 判不合法后短路，solved / checked 保持 NULL
    second = tests[1]
    assert second.validated is False
    assert second.solved is None
    assert second.checked is None


@pytest.mark.sandbox
def test_execute_all_special_mode_checks_via_checker(
    monkeypatch: pytest.MonkeyPatch, rootfs_dir, tmp_path
) -> None:
    """SPJ 批量执行：判定阶段必须在求解输出的临时目录存活期内跑完（回归：临时目录先删导致全失败）。"""
    tests = _make_tests(tmp_path)
    _run_batch(monkeypatch, rootfs_dir, tests, mode="special")

    first = tests[0]
    assert first.validated is True
    assert first.solved is True
    assert first.checked is True
    assert first.checker_id == 3
    second = tests[1]
    assert second.validated is False
    assert second.checked is None


@pytest.mark.sandbox
def test_execute_all_without_validator_skips_validation(
    monkeypatch: pytest.MonkeyPatch, rootfs_dir, tmp_path
) -> None:
    """无 validator 的批量执行：跳过校验阶段（validated 保持 NULL），仍求解 / 判定。"""
    tests = _make_tests(tmp_path)
    _run_batch(monkeypatch, rootfs_dir, tests, no_validator=True)

    first = tests[0]
    assert first.validated is None
    assert first.validator_id is None
    assert first.solved is True
    assert first.checked is True
    second = tests[1]
    assert second.validated is None
    assert second.solved is True
    assert second.checked is True
