from celery import shared_task

from distributary.worker import buildcheck, generator, validator
from distributary.worker.app import app  # noqa: F401  (确保 broker/backend 初始化)


@shared_task(name="distributary.ping")
def ping() -> str:
    return "pong"


@shared_task(name="distributary.build.check")
def check_build(language: str, code: str) -> dict:
    return buildcheck.check(language, code)


@shared_task(bind=True, name="distributary.generator.run", ignore_result=True)
def run_generator(self, generator_id: int, cases: list[dict]) -> None:
    # 结果写进 run 目录的 result.json，不经 result backend 回传
    generator.execute(self.request.id, generator_id, cases)


@shared_task(bind=True, name="distributary.validator.run", ignore_result=True)
def run_validator(self, validator_id: int, test_ids: list[int]) -> None:
    # 结果写进 run 目录的 result.json，不经 result backend 回传
    validator.execute(self.request.id, validator_id, test_ids)
