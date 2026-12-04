from celery import shared_task

from distributary.worker import buildcheck
from distributary.worker.app import app  # noqa: F401  (确保 broker/backend 初始化)


@shared_task(name="distributary.ping")
def ping() -> str:
    return "pong"


@shared_task(name="distributary.build.check")
def check_build(language: str, code: str) -> dict:
    return buildcheck.check(language, code)
