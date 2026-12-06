import json
from collections.abc import AsyncIterator
from typing import Annotated

import redis.asyncio as redis_async
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from distributary.api.security import get_current_user
from distributary.core.config import settings
from distributary.core.db import get_db
from distributary.core.events import task_channel
from distributary.core.models import (
    Checker,
    Generator,
    Problem,
    Solver,
    User,
    Validator,
)
from distributary.core.models import Test as DbTest
from distributary.core.paths import (
    RUN_ID_PATTERN,
    generator_run_dir,
    testexec_run_dir,
    validator_run_dir,
)

router = APIRouter(prefix="/problems/{display_id}", tags=["tasks"])

# 收不到消息时每隔这么多秒发一次 SSE 心跳注释，防代理断连
_HEARTBEAT_SECONDS = 15

_ASSET_MODELS = {
    "generator": Generator,
    "validator": Validator,
    "solver": Solver,
    "checker": Checker,
}


def _problem_or_404(db: Session, user: User, display_id: str) -> Problem:
    problem = db.scalar(
        select(Problem).where(
            Problem.user_id == user.id, Problem.display_id == display_id
        )
    )
    if problem is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="problem not found")
    return problem


def _test_snapshot(db: Session, user: User, display_id: str, test_id: int) -> dict:
    """tests 行的当前字段快照 + 是否已到终态（与前端相同的短路语义）。"""
    problem = _problem_or_404(db, user, display_id)
    test = db.scalar(
        select(DbTest).where(DbTest.problem_id == problem.id, DbTest.id == test_id)
    )
    if test is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="test not found")
    snapshot = {
        "test_id": test.id,
        "validated": test.validated,
        "validator_id": test.validator_id,
        "solved": test.solved,
        "solver_id": test.solver_id,
        "checked": test.checked,
        "checker_id": test.checker_id,
    }
    finished = test.validated is not None and (
        not test.validated
        or test.solved is not None
        and (not test.solved or test.checked is not None)
    )
    return {"snapshot": snapshot, "finished": finished}


def _asset_snapshot(
    db: Session, user: User, display_id: str, kind: str, asset_id: int
) -> dict:
    """代码资源的编译状态快照；compiled 且有结论即视为已结束。"""
    model = _ASSET_MODELS.get(kind)
    if model is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="unknown kind")
    problem = _problem_or_404(db, user, display_id)
    item = db.scalar(
        select(model).where(model.problem_id == problem.id, model.id == asset_id)
    )
    if item is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="asset not found")
    snapshot = {"compiled": item.compiled, "stderr": item.stderr}
    return {"snapshot": snapshot, "finished": item.compiled or bool(item.stderr)}


def _run_snapshot(
    db: Session, user: User, display_id: str, validator_id: int, run_id: str
) -> dict:
    """一次校验的 result.json 快照；还没写出来时 status=incomplete，继续等。"""
    problem = _problem_or_404(db, user, display_id)
    validator = db.scalar(
        select(Validator).where(
            Validator.problem_id == problem.id, Validator.id == validator_id
        )
    )
    if validator is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="validator not found")
    if not RUN_ID_PATTERN.fullmatch(run_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="run not found")
    path = validator_run_dir(problem.id, validator.id, run_id) / "result.json"
    try:
        snapshot = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        snapshot = {"status": "incomplete", "run_id": run_id}
    return {
        "snapshot": snapshot,
        "finished": "status" in snapshot and snapshot["status"] != "incomplete",
    }


def _batch_snapshot(db: Session, user: User, display_id: str, run_id: str) -> dict:
    """一次批量执行的快照：status.json 已写出即终态；否则带全部测试点的当前行字段。"""
    problem = _problem_or_404(db, user, display_id)
    if (
        not RUN_ID_PATTERN.fullmatch(run_id)
        or not testexec_run_dir(problem.id, run_id).is_dir()
    ):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="run not found")
    path = testexec_run_dir(problem.id, run_id) / "status.json"
    try:
        snapshot = json.loads(path.read_text(encoding="utf-8"))
        return {"snapshot": snapshot, "finished": True}
    except FileNotFoundError:
        pass
    rows = db.scalars(select(DbTest).where(DbTest.problem_id == problem.id)).all()
    snapshot = {
        "run_id": run_id,
        "status": "incomplete",
        "tests": [
            {
                "test_id": row.id,
                "validated": row.validated,
                "validator_id": row.validator_id,
                "solved": row.solved,
                "solver_id": row.solver_id,
                "checked": row.checked,
                "checker_id": row.checker_id,
            }
            for row in rows
        ],
    }
    return {"snapshot": snapshot, "finished": False}


def _generator_run_snapshot(
    db: Session, user: User, display_id: str, generator_id: int, run_id: str
) -> dict:
    """一次生成的快照：status.json 已写出即终态；未完成时只带 incomplete。"""
    problem = _problem_or_404(db, user, display_id)
    generator = db.scalar(
        select(Generator).where(
            Generator.problem_id == problem.id, Generator.id == generator_id
        )
    )
    if generator is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="generator not found")
    if (
        not RUN_ID_PATTERN.fullmatch(run_id)
        or not generator_run_dir(problem.id, generator.id, run_id).is_dir()
    ):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="run not found")
    path = generator_run_dir(problem.id, generator.id, run_id) / "status.json"
    try:
        snapshot = json.loads(path.read_text(encoding="utf-8"))
        return {"snapshot": snapshot, "finished": True}
    except FileNotFoundError:
        return {
            "snapshot": {"run_id": run_id, "status": "incomplete"},
            "finished": False,
        }


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


async def _stream(
    resource_type: str, resource_id: int | str, lookup: dict
) -> AsyncIterator[str]:
    """订阅进度事件并转发为 SSE；先订阅再发快照，保证事件不丢（最多重复，幂等可合并）。"""
    client = redis_async.from_url(settings.broker_url)
    pubsub = client.pubsub()
    try:
        await pubsub.subscribe(task_channel(resource_type, resource_id))
        state = await run_in_threadpool(_load_snapshot, lookup)
        yield _sse("snapshot", state["snapshot"])
        if state["finished"]:
            return
        while True:
            message = await pubsub.get_message(
                ignore_subscribe_messages=True, timeout=_HEARTBEAT_SECONDS
            )
            if message is None:
                # 超时无消息：发一次心跳注释
                yield ": ping\n\n"
                continue
            payload = json.loads(message["data"])
            event = payload["event"]
            if event == "done":
                yield _sse("done", payload["data"])
                return
            yield _sse(event, payload["data"])
    finally:
        await pubsub.aclose()
        await client.aclose()


def _load_snapshot(lookup: dict) -> dict:
    """把「读库 / 读文件的闭包」放进线程池执行，避免阻塞事件循环。"""
    return lookup["fn"](*lookup["args"])


@router.get("/tests/{test_id}/events")
def stream_test_events(
    display_id: str,
    test_id: int,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> StreamingResponse:
    lookup = {"fn": _test_snapshot, "args": (db, user, display_id, test_id)}
    return StreamingResponse(
        _stream("test", test_id, lookup),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/{kind}/{asset_id}/events")
def stream_asset_events(
    display_id: str,
    kind: str,
    asset_id: int,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> StreamingResponse:
    lookup = {"fn": _asset_snapshot, "args": (db, user, display_id, kind, asset_id)}
    return StreamingResponse(
        _stream("code_asset", asset_id, lookup),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/validator/{validator_id}/runs/{run_id}/events")
def stream_run_events(
    display_id: str,
    validator_id: int,
    run_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> StreamingResponse:
    lookup = {
        "fn": _run_snapshot,
        "args": (db, user, display_id, validator_id, run_id),
    }
    return StreamingResponse(
        _stream("validator_run", run_id, lookup),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/generator/{generator_id}/runs/{run_id}/events")
def stream_generator_run_events(
    display_id: str,
    generator_id: int,
    run_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> StreamingResponse:
    lookup = {
        "fn": _generator_run_snapshot,
        "args": (db, user, display_id, generator_id, run_id),
    }
    return StreamingResponse(
        _stream("generator_run", run_id, lookup),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/tests/execute-all/{run_id}/events")
def stream_batch_events(
    display_id: str,
    run_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> StreamingResponse:
    lookup = {"fn": _batch_snapshot, "args": (db, user, display_id, run_id)}
    return StreamingResponse(
        _stream("test_batch", run_id, lookup),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
