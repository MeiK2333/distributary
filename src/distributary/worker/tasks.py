from celery import shared_task

from distributary.worker import buildcheck
from distributary.worker.app import app  # noqa: F401  (确保 broker/backend 初始化)
from distributary.worker.generator import execute_run as execute_generator_run
from distributary.worker.solver import execute_run


@shared_task(name="distributary.ping")
def ping() -> str:
    return "pong"


@shared_task(name="distributary.solver.run")
def run_solver(run_id: int) -> None:
    execute_run(run_id)


@shared_task(name="distributary.generator.run")
def run_generator(generator_id: int, batch: int) -> None:
    execute_generator_run(generator_id, batch)


@shared_task(name="distributary.build.check")
def check_build(language: str, code: str) -> dict:
    return buildcheck.check(language, code)
