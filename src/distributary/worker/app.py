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
