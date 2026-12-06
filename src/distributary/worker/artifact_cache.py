import atexit
import hashlib
import shutil
import tempfile
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

from river import River

from distributary.core.languages import Language
from distributary.worker.runner import BuildFailure, Program, build

# 缓存条目上限（单个产物 ≤ 64 MiB，见 runner.py），超出按 LRU 淘汰未占用的条目
_MAX_ENTRIES = 32
# 启动清扫只删超过这个年龄的残留目录，避免误删并发 worker 的目录
_STALE_SECONDS = 24 * 3600


@dataclass
class _Entry:
    program: Program
    refs: int  # 活跃使用计数：> 0 的条目不会被淘汰删除


_entries: OrderedDict[str, _Entry] = OrderedDict()  # key -> entry，最近使用的在尾部
_dirs: dict[Path, str] = {}  # program.dir -> key，release 按目录反查
_lock = threading.Lock()  # 保护 entries / dirs / per-key locks 的创建
_build_locks: dict[str, threading.Lock] = {}
_cleaned = False


def _sweep_stale() -> None:
    """清扫进程崩溃残留的构建目录（cache 与直接 build 共用同一前缀）。"""
    now = time.time()
    for candidate in Path(tempfile.gettempdir()).glob("distributary-build-*"):
        try:
            if now - candidate.stat().st_mtime > _STALE_SECONDS:
                shutil.rmtree(candidate, ignore_errors=True)
        except OSError:
            pass


def _key(language: Language, code: str) -> str:
    digest = hashlib.sha256()
    digest.update(language.key.encode("utf-8"))
    digest.update(b"\n")
    digest.update(code.encode("utf-8"))
    return digest.hexdigest()


def _evict_overflow() -> None:
    """LRU 淘汰 refs == 0 的条目直到不超上限；没有可淘汰条目时允许暂时超限。"""
    while len(_entries) > _MAX_ENTRIES:
        for key, entry in _entries.items():
            if entry.refs == 0:
                break
        else:
            return
        _drop(key)


def _drop(key: str) -> None:
    entry = _entries.pop(key)
    _dirs.pop(entry.program.dir, None)
    shutil.rmtree(entry.program.dir, ignore_errors=True)


def get_or_build(river: River, language: Language, code: str) -> Program | BuildFailure:
    """按「语言 + 代码内容哈希」复用构建产物；调用方用完必须 release，不删目录。

    产物是只读文件，运行阶段只做 copy_in，并发共享安全；内容哈希做 key，
    代码被编辑后旧产物自动失效。构建失败的语义与 runner.build 一致。
    """
    global _cleaned
    if not _cleaned:
        with _lock:
            if not _cleaned:
                _cleaned = True
                _sweep_stale()
    key = _key(language, code)
    with _lock:
        entry = _entries.get(key)
        if entry is not None:
            _entries.move_to_end(key)
            entry.refs += 1
            return entry.program
        build_lock = _build_locks.setdefault(key, threading.Lock())
    with build_lock:
        # 拿到锁后可能已有别的线程构建完成，再查一次
        with _lock:
            entry = _entries.get(key)
            if entry is not None:
                _entries.move_to_end(key)
                entry.refs += 1
                return entry.program
        outcome = build(river, language, code)
        if isinstance(outcome, BuildFailure):
            return outcome
        with _lock:
            _entries[key] = _Entry(program=outcome, refs=1)
            _dirs[outcome.dir] = key
            _evict_overflow()
        return outcome


def release(program: Program) -> None:
    """归还一个 get_or_build 拿到的 Program；引用归零后条目留在缓存里待复用。"""
    with _lock:
        key = _dirs.get(program.dir)
        if key is None:
            # 不在缓存里（直接 build 出来的）：保持旧语义，删掉
            shutil.rmtree(program.dir, ignore_errors=True)
            return
        entry = _entries[key]
        entry.refs = max(entry.refs - 1, 0)


def clear() -> None:
    """清空缓存并删除全部产物目录（进程退出时调用）。"""
    with _lock:
        while _entries:
            _drop(next(iter(_entries)))


atexit.register(clear)
