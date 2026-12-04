import shutil
from dataclasses import asdict, dataclass
from typing import Literal

from river import RiverError

from distributary.core.languages import LANGUAGES
from distributary.worker.runner import BuildFailure, build
from distributary.worker.sandbox import get_river


@dataclass(frozen=True)
class BuildCheck:
    status: Literal["ok", "failed", "error"]
    log: str = ""  # failed：编译器 stderr，runner 已截断到 64 KiB
    error: str = ""  # error：环境问题描述
    time_ms: int = 0
    memory_bytes: int = 0


def check(language: str, code: str) -> dict:
    """只构建不运行；结果用 dict 返回（要经 Celery result backend 回传），不写库。

    业务结果不抛异常：构建失败 -> failed，环境问题 -> error；其它异常照常抛出，任务记 FAILURE。
    """
    spec = LANGUAGES.get(language)
    if spec is None:
        return asdict(BuildCheck(status="error", error=f"语言未注册：{language}"))
    try:
        outcome = build(get_river(spec.key), spec, code)
    except (RiverError, OSError) as exc:
        # 未 delegated / rootfs 缺失 / 评测机故障：算环境问题，不算代码问题
        return asdict(BuildCheck(status="error", error=f"{type(exc).__name__}: {exc}"))
    if isinstance(outcome, BuildFailure):
        return asdict(
            BuildCheck(
                status="failed",
                log=outcome.log,
                time_ms=outcome.cpu_time_ms,
                memory_bytes=outcome.memory_bytes,
            )
        )
    # 产物只在构建期用一次，随即删掉
    shutil.rmtree(outcome.dir, ignore_errors=True)
    return asdict(BuildCheck(status="ok"))
