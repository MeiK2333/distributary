import os
from pathlib import Path

import pytest

from distributary.core.config import settings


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


@pytest.fixture(autouse=True)
def isolate_testdata_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """把 settings.testdata_dir 指到临时目录，测试里调用视图函数不会碰到真实测试数据。

    视图函数按该目录删文件（delete_problem / delete_test），而临时库里的题目 id 可能
    与真实题目重合，不隔离就会删掉真实数据。
    """
    monkeypatch.setattr(settings, "testdata_dir", str(tmp_path))
