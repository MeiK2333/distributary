from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from distributary.api.views import api_router
from distributary.api.views.attachments import short_router as attachments_short_router
from distributary.core.config import settings
from distributary.core.db import create_all
from distributary.core.logs import setup_logging

# 命令行 `uvicorn distributary.api.main:app` 在 import 时就初始化日志，
# 保证 uvicorn 自身的启动日志也走 loguru
setup_logging(settings.log_level)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    create_all()
    yield


app = FastAPI(title="distributary", lifespan=lifespan, debug=settings.debug)
app.include_router(api_router)
app.include_router(attachments_short_router)


@app.get("/healthz", tags=["meta"])
def healthz() -> dict[str, str]:
    return {"status": "ok"}
