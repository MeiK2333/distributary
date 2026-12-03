"""API 路由汇总，在 main.py 中一次性 include。"""

from fastapi import APIRouter

from distributary.api.views import problems

api_router = APIRouter(prefix="/api")
api_router.include_router(problems.router)
