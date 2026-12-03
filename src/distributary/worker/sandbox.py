"""river 沙盒封装：rootfs 定位、启动前检查与 River 实例缓存。

worker 进程必须运行在 delegated cgroup 中（如
`systemd-run --user --scope -p Delegate=yes -- ...`），
否则 `ensure_ready()` 会抛出 river 的 `CgroupNotDelegatedError`。
"""

import os
from functools import cache
from pathlib import Path

import river
from river import River

_DEFAULT_ROOTFS_DIR = Path.home() / ".local" / "share" / "distributary" / "rootfs"


def rootfs_dir() -> Path:
    return Path(os.environ.get("DISTRIBUTUTARY_ROOTFS_DIR", _DEFAULT_ROOTFS_DIR))


def ensure_ready() -> None:
    """调用 river.doctor() 做 fail-fast 检查，失败时原样抛出 river 的异常。"""
    river.doctor()


@cache
def get_river(lang: str) -> River:
    """按 `<rootfs_dir>/<lang>` 构造并缓存 River，每个 rootfs 每进程一个实例。"""
    path = rootfs_dir() / lang
    if not path.is_dir():
        raise FileNotFoundError(
            f"rootfs 不存在: {path}，请先用 scripts/build-rootfs.sh 构建"
        )
    return River(rootfs=path)
