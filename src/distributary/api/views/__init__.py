from fastapi import APIRouter

from distributary.api.views import (
    attachments,
    auth,
    code_assets,
    export,
    generator_runs,
    problems,
    tasks,
    test_executions,
    validator_runs,
)

api_router = APIRouter(prefix="/api")
api_router.include_router(auth.router)
api_router.include_router(problems.router)
api_router.include_router(attachments.router)
api_router.include_router(export.router)
api_router.include_router(code_assets.router)
api_router.include_router(generator_runs.router)
api_router.include_router(validator_runs.router)
api_router.include_router(test_executions.router)
api_router.include_router(test_executions.batch_router)
api_router.include_router(tasks.router)
