from fastapi import APIRouter

from distributary.api.views import auth, code_assets, generator_runs, problems

api_router = APIRouter(prefix="/api")
api_router.include_router(auth.router)
api_router.include_router(problems.router)
api_router.include_router(code_assets.router)
api_router.include_router(generator_runs.router)
