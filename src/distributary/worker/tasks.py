from celery import shared_task

from distributary.worker.app import app  # noqa: F401  (确保 broker/backend 初始化)
from distributary.worker.solver import execute_run


@shared_task(name="distributary.ping")
def ping() -> str:
    return "pong"


@shared_task(name="distributary.solver.run")
def run_solver(run_id: int) -> None:
    execute_run(run_id)
