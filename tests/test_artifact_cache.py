from pathlib import Path

import pytest

from distributary.core.languages import LANGUAGES
from distributary.worker import artifact_cache
from distributary.worker.runner import Program


@pytest.fixture(autouse=True)
def _reset_cache(monkeypatch: pytest.MonkeyPatch):
    """每个用例用干净的缓存状态（不跑真实构建与清扫）。"""
    monkeypatch.setattr(artifact_cache, "_entries", artifact_cache.OrderedDict())
    monkeypatch.setattr(artifact_cache, "_dirs", {})
    monkeypatch.setattr(artifact_cache, "_build_locks", {})
    monkeypatch.setattr(artifact_cache, "_cleaned", True)
    yield
    artifact_cache.clear()


class _FakeBuilder:
    """记录 build 调用的假构建器：同代码第二次不再真构建。"""

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self, _river: object, _language: object, _code: str) -> Program:
        self.calls += 1
        directory = artifact_cache.Path(
            artifact_cache.tempfile.mkdtemp(prefix="distributary-build-")
        )
        return Program(language=LANGUAGES["python"], dir=directory, files={})


def test_same_code_reuses_program(monkeypatch: pytest.MonkeyPatch) -> None:
    builder = _FakeBuilder()
    monkeypatch.setattr(artifact_cache, "build", builder)
    spec = LANGUAGES["python"]
    first = artifact_cache.get_or_build(None, spec, "print(1)")
    artifact_cache.release(first)
    second = artifact_cache.get_or_build(None, spec, "print(1)")

    assert builder.calls == 1
    assert second is first
    artifact_cache.release(second)
    assert first.dir.is_dir()


def test_changed_code_rebuilds(monkeypatch: pytest.MonkeyPatch) -> None:
    builder = _FakeBuilder()
    monkeypatch.setattr(artifact_cache, "build", builder)
    spec = LANGUAGES["python"]
    first = artifact_cache.get_or_build(None, spec, "print(1)")
    artifact_cache.release(first)
    second = artifact_cache.get_or_build(None, spec, "print(2)")

    assert builder.calls == 2
    assert second is not first
    artifact_cache.release(second)


def test_active_entry_is_not_evicted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(artifact_cache, "_MAX_ENTRIES", 1)
    monkeypatch.setattr(artifact_cache, "build", _FakeBuilder())
    spec = LANGUAGES["python"]
    first = artifact_cache.get_or_build(None, spec, "print(1)")
    # first 仍被占用：超限时不淘汰它，缓存暂时超限
    second = artifact_cache.get_or_build(None, spec, "print(2)")

    assert first.dir.is_dir()
    artifact_cache.release(second)
    artifact_cache.release(first)
    # 归还后再放入新条目，first 作为最久未使用被淘汰
    third = artifact_cache.get_or_build(None, spec, "print(3)")
    artifact_cache.release(third)

    assert not first.dir.exists()
    assert third.dir.is_dir()


def test_release_unknown_program_deletes_dir(tmp_path: Path) -> None:
    directory = tmp_path / "build"
    directory.mkdir()
    program = Program(language=LANGUAGES["python"], dir=directory, files={})

    artifact_cache.release(program)

    # 不在缓存里的 Program 保持旧语义：当场删除
    assert not directory.exists()


def test_clear_removes_all_dirs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(artifact_cache, "build", _FakeBuilder())
    spec = LANGUAGES["python"]
    program = artifact_cache.get_or_build(None, spec, "print(1)")

    artifact_cache.clear()

    assert not program.dir.exists()


def test_clear_drops_entries(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(artifact_cache, "build", _FakeBuilder())
    spec = LANGUAGES["python"]
    first = artifact_cache.get_or_build(None, spec, "print(1)")
    artifact_cache.release(first)

    artifact_cache.clear()
    second = artifact_cache.get_or_build(None, spec, "print(1)")

    # 清空后重新构建，不命中旧条目
    assert second is not first
