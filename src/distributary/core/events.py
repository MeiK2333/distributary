import json

import redis
from loguru import logger

from distributary.core.config import settings

# 事件只是瞬态信号（即发即失），终态以库 / result.json 为准；
# 断线重连由 API 侧「先订阅、再读库快照」兜底，不要求回放。
CHANNEL_PREFIX = "distributary:task"

# redis-py 的连接池线程安全，worker 的 threads pool 里多个任务可共用一个客户端
_client: redis.Redis | None = None


def task_channel(resource_type: str, resource_id: int | str) -> str:
    return f"{CHANNEL_PREFIX}:{resource_type}:{resource_id}"


def _get_client() -> redis.Redis:
    global _client
    if _client is None:
        _client = redis.Redis.from_url(settings.broker_url)
    return _client


def publish(resource_type: str, resource_id: int | str, event: str, data: dict) -> None:
    """发布一条任务进度事件；失败只记日志，不能影响任务本身的执行。"""
    try:
        _get_client().publish(
            task_channel(resource_type, resource_id),
            json.dumps({"event": event, "data": data}, ensure_ascii=False),
        )
    except redis.RedisError as exc:
        logger.warning(f"发布任务事件失败（{resource_type}:{resource_id}）：{exc}")
