from dataclasses import asdict, dataclass
from typing import Literal

from river import RiverError
from sqlalchemy import select

from distributary.core import events
from distributary.core.db import SessionLocal
from distributary.core.languages import LANGUAGES
from distributary.core.models import Checker, Generator, Solver, Validator
from distributary.worker.artifact_cache import get_or_build, release
from distributary.worker.runner import BuildFailure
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
        # 产物进进程内缓存，供后续 Validator / Tests 执行复用
        outcome = get_or_build(get_river(spec.key), spec, code)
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
    # 编译检查本身就是一次「预热」：产物留在缓存里，release 后引用归零、待复用
    release(outcome)
    return asdict(BuildCheck(status="ok"))


_ASSET_MODELS = {
    "generator": Generator,
    "validator": Validator,
    "solver": Solver,
    "checker": Checker,
}


def check_asset(kind: str, asset_id: int) -> str:
    """按主键构建一条代码资源记录，编译结果直接回写数据库。

    消息体只带 (kind, asset_id)，状态都在库里；记录已被删除时静默跳过。
    返回结果 status 供 result backend 观测，业务不依赖。
    """
    model = _ASSET_MODELS.get(kind)
    if model is None:
        return "error"
    with SessionLocal() as db:
        item = db.scalar(select(model).where(model.id == asset_id))
        if item is None:
            return "missing"
        events.publish("code_asset", asset_id, "progress", {"stage": "compiling"})
        result = check(item.language, item.code)
        item.compiled = result["status"] == "ok"
        # log 是编译器 stderr，error 是环境问题描述，都落到 stderr 供前端展示
        item.stderr = result.get("log") or result.get("error") or ""
        item.stdout = ""
        db.commit()
    events.publish(
        "code_asset",
        asset_id,
        "done",
        {"compiled": item.compiled, "stderr": item.stderr},
    )
    return result["status"]
