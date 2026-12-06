from collections.abc import Iterator

import pytest

from distributary.worker import testexec


@pytest.fixture
def published(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[tuple]]:
    """捕获 _write_result 发出的事件，不真连 Redis。"""
    calls: list[tuple] = []
    monkeypatch.setattr(testexec.events, "publish", lambda *args: calls.append(args))

    # 不真写库：db 访问替换成空操作
    class _FakeTest:
        """随便赋值的假 Test 行。"""

    class _FakeDb:
        def __enter__(self):  # noqa: ANN202
            return self

        def __exit__(self, *_args: object) -> None:
            pass

        def get(self, _model, _pk):  # noqa: ANN202
            # 返回可赋值的假行，否则 _write_result 会按已删除提前返回
            return _FakeTest()

        def commit(self) -> None:
            pass

    monkeypatch.setattr(testexec, "SessionLocal", _FakeDb)
    return calls


def test_write_result_emits_progress_for_partial(published: list[tuple]) -> None:
    """validator 失败的中途结论是 progress，不是 done。"""
    testexec._write_result(1, testexec._conclusion(False, 1, None, None, None, None))

    assert published == [
        ("test", 1, "progress", {"validated": False, "validator_id": 1})
    ]


def test_write_result_emits_progress_for_two_stages(published: list[tuple]) -> None:
    testexec._write_result(1, testexec._conclusion(True, 1, True, 2, None, None))

    assert published[0][2] == "progress"


def test_write_result_emits_done_when_checked(published: list[tuple]) -> None:
    """checked 出现非空结论（含 False，即判定未通过）才发 done。"""
    testexec._write_result(1, testexec._conclusion(None, None, None, None, False, 3))

    assert published == [("test", 1, "done", {"checked": False, "checker_id": 3})]
