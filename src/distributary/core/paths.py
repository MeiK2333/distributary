import re
from pathlib import Path

from distributary.core.config import settings

# run_id 是 uuid4().hex；用 fullmatch 挡住 ".." 之类的路径穿越
RUN_ID_PATTERN = re.compile(r"[0-9a-f]{32}")


def validator_dir(problem_id: int, validator_id: int) -> Path:
    """某个 validator 的全部校验结果：<testdata_dir>/<problem_id>/validator/<validator_id>/。"""
    return (
        Path(settings.testdata_dir).expanduser()
        / str(problem_id)
        / "validator"
        / str(validator_id)
    )


def validator_run_dir(problem_id: int, validator_id: int, run_id: str) -> Path:
    """一次校验的结果目录，run_id 必须是 uuid4().hex。"""
    return validator_dir(problem_id, validator_id) / run_id


def generator_dir(problem_id: int, generator_id: int) -> Path:
    """某个 generator 的全部生成结果：<testdata_dir>/<problem_id>/generator/<generator_id>/。"""
    return (
        Path(settings.testdata_dir).expanduser()
        / str(problem_id)
        / "generator"
        / str(generator_id)
    )


def generator_run_dir(problem_id: int, generator_id: int, run_id: str) -> Path:
    """一次生成的结果目录，run_id 必须是 uuid4().hex。"""
    return generator_dir(problem_id, generator_id) / run_id


def attachments_dir(problem_id: int) -> Path:
    """某个题目的全部附件：<testdata_dir>/<problem_id>/attachments/。"""
    return Path(settings.testdata_dir).expanduser() / str(problem_id) / "attachments"


def attachment_dir(problem_id: int, attachment_id: int) -> Path:
    """单个附件的存放目录：<testdata_dir>/<problem_id>/attachments/<attachment_id>/。"""
    return attachments_dir(problem_id) / str(attachment_id)


def testexec_dir(problem_id: int) -> Path:
    """某个题目的全部批量执行结果：<testdata_dir>/<problem_id>/testexec/。"""
    return Path(settings.testdata_dir).expanduser() / str(problem_id) / "testexec"


def testexec_run_dir(problem_id: int, run_id: str) -> Path:
    """一次批量执行的结果目录，run_id 必须是 uuid4().hex。"""
    return testexec_dir(problem_id) / run_id
