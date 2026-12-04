import re
from pathlib import Path

from distributary.core.config import settings

# run_id 是 uuid4().hex；用 fullmatch 挡住 ".." 之类的路径穿越
RUN_ID_PATTERN = re.compile(r"[0-9a-f]{32}")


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
