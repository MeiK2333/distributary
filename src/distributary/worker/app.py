import os

from celery import Celery
from celery.signals import setup_logging as celery_setup_logging
from celery.signals import worker_ready

from distributary.core.config import settings
from distributary.core.logs import setup_logging
from distributary.worker.sandbox import ensure_ready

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

# Celery 5.7 只把 app 设为「当前线程」的 current_app；FastAPI 的同步端点跑在线程池里，
# 那些线程没有 current_app，shared_task 代理会落到 Celery 自建的 amqp 默认 app 上
app.set_default()


@celery_setup_logging.connect
def _setup_celery_logging(**_: object) -> None:
    """接管 Celery 自带的日志初始化，worker 与任务的日志统一走 loguru。"""
    setup_logging(settings.log_level)


@worker_ready.connect
def _ensure_sandbox_ready(**_: object) -> None:
    """worker 启动时 fail-fast 检查沙盒前提，失败原样抛出 river 的异常。

    threads pool 不发 worker_process_init；worker_ready 在主进程、开始消费任务前触发。
    """
    ensure_ready()
