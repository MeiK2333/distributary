from celery import shared_task

from distributary.worker import buildcheck, generator, testexec, validator
from distributary.worker.app import app  # noqa: F401  (确保 broker/backend 初始化)


@shared_task(name="distributary.ping")
def ping() -> str:
    return "pong"


@shared_task(name="distributary.build.check")
def check_build(language: str, code: str) -> dict:
    return buildcheck.check(language, code)


@shared_task(name="distributary.build.check_asset", ignore_result=True)
def check_asset(kind: str, asset_id: int) -> str:
    return buildcheck.check_asset(kind, asset_id)


@shared_task(bind=True, name="distributary.validator.run", ignore_result=True)
def run_validator(self, validator_id: int, test_ids: list[int]) -> None:
    # 结果写进 run 目录的 result.json，不经 result backend 回传
    validator.execute(self.request.id, validator_id, test_ids)


@shared_task(bind=True, name="distributary.generator.run", ignore_result=True)
def run_generator(self, generator_id: int, run_id: str) -> None:
    # 产出直接入库成 tests 行，批次终态写 run 目录的 status.json，不经 result backend
    generator.execute(run_id, generator_id)


@shared_task(name="distributary.test.execute", ignore_result=True)
def execute_test(test_id: int) -> None:
    # 唯一产物是 tests 表的 validated / solved / checked 三个字段
    testexec.execute(test_id)


@shared_task(bind=True, name="distributary.test.execute_all", ignore_result=True)
def execute_all_tests(self, problem_id: int, test_ids: list[int]) -> None:
    # 逐行结论进 tests 表，批次终态写 run 目录的 status.json，不经 result backend
    testexec.execute_all(self.request.id, problem_id, test_ids)
