"""Celery 任务定义。

评测任务的消息结构尚未定稿（与 api 侧一起设计），当前只有冒烟用的 ping。
"""

from celery import shared_task

from distributary.worker.app import app  # noqa: F401  (确保 broker/backend 初始化)


@shared_task(name="distributary.ping")
def ping() -> str:
    return "pong"
