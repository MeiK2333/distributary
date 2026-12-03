"""Celery 应用入口。

broker / result backend 默认使用 WSL 内已运行的 redis-server，
broker 用 db 0、backend 用 db 1，可用环境变量覆盖：

- ``DISTRIBUTUTARY_BROKER_URL``（默认 ``redis://127.0.0.1:6379/0``）
- ``DISTRIBUTUTARY_RESULT_BACKEND``（默认 ``redis://127.0.0.1:6379/1``）

启动（必须在 delegated cgroup 内，见 sandbox.py）：

.. code-block:: sh

    systemd-run --user --scope -p Delegate=yes -- \\
        uv run celery -A distributary.worker.app worker --pool=threads -c <N>
"""

import os

from celery import Celery

_DEFAULT_BROKER_URL = "redis://127.0.0.1:6379/0"
_DEFAULT_RESULT_BACKEND = "redis://127.0.0.1:6379/1"

app = Celery(
    "distributary",
    broker=os.environ.get("DISTRIBUTUTARY_BROKER_URL", _DEFAULT_BROKER_URL),
    backend=os.environ.get("DISTRIBUTUTARY_RESULT_BACKEND", _DEFAULT_RESULT_BACKEND),
    include=["distributary.worker.tasks"],
)

app.conf.update(
    # 单次运行时限由 river 的 wall_time_limit_ms 控制，threads pool 下 soft_time_limit 不生效
    task_soft_time_limit=None,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
)

app.autodiscover_tasks(["distributary.worker"])
