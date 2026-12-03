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
