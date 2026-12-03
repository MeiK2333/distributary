"""Web 后端入口：``uv run uvicorn distributary.api.main:app``。

配置经 pydantic-settings 读取环境变量 / ``.env``（前缀 ``DISTRIBUTUTARY_``），
数据库默认 SQLite（``sqlite:///./db.sqlite3``），启动时建表。
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from distributary.api.views import api_router
from distributary.core.config import settings
from distributary.core.db import create_all


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    create_all()
    yield


app = FastAPI(title="distributary", lifespan=lifespan, debug=settings.debug)
app.include_router(api_router)


@app.get("/healthz", tags=["meta"])
def healthz() -> dict[str, str]:
    return {"status": "ok"}
