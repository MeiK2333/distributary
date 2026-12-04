import os
from pathlib import Path

import pytest


def _delegated() -> bool:
    """当前进程是否在 river 可用的 delegated cgroup 中。"""
    try:
        import river

        river.doctor()
    except Exception:  # noqa: BLE001 - 只是探测，任何失败都算环境不满足
        return False
    return True


@pytest.fixture(scope="session")
def rootfs_dir() -> Path:
    """真沙盒的 rootfs 根目录；不在 delegated cgroup 中时 skip。"""
    if not _delegated():
        pytest.skip(
            "不在 delegated cgroup 中，需用 "
            "systemd-run --user --scope -p Delegate=yes 运行"
        )
    return Path(
        os.environ.get(
            "DISTRIBUTUTARY_ROOTFS_DIR",
            Path.home() / ".local" / "share" / "distributary" / "rootfs",
        )
    )
