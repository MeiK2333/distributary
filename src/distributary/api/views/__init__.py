from fastapi import APIRouter

from distributary.api.views import auth, problems

api_router = APIRouter(prefix="/api")
api_router.include_router(auth.router)
api_router.include_router(problems.router)
