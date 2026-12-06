import json
import shlex
import shutil
import time
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, status
from kombu.exceptions import OperationalError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from distributary.api.security import get_current_user
from distributary.core.config import settings
from distributary.core.db import get_db
from distributary.core.models import Checker, Generator, Problem, Solver, Test, User
from distributary.core.paths import RUN_ID_PATTERN, generator_run_dir
from distributary.core.schemas import (
    GeneratorBuildOut,
    GeneratorRunCaseOut,
    GeneratorRunCreate,
    GeneratorRunStartOut,
    GeneratorRunStatusOut,
)
from distributary.worker.generator import sweep_expired
from distributary.worker.tasks import run_generator

router = APIRouter(
    prefix="/problems/{display_id}/generator/{generator_id}/runs", tags=["generator"]
)

_STATUS_NAME = "status.json"


def _get_generator_or_404(
    db: Session, user: User, display_id: str, generator_id: int
) -> tuple[Problem, Generator]:
    problem = db.scalar(
        select(Problem).where(
            Problem.user_id == user.id, Problem.display_id == display_id
        )
    )
    if problem is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="problem not found")
    generator = db.scalar(
        select(Generator).where(
            Generator.problem_id == problem.id, Generator.id == generator_id
        )
    )
    if generator is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="generator not found")
    return problem, generator


def _ensure_compiled(item, label: str) -> None:
    if item is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail=f"{label} not configured"
        )
    if not item.compiled:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail=f"{label} is not compiled"
        )


def _status_out(run_id: str, directory, result: dict | None) -> GeneratorRunStatusOut:
    if result is None:
        return GeneratorRunStatusOut(run_id=run_id, status="incomplete")
    return GeneratorRunStatusOut(
        run_id=run_id,
        status=result["status"],
        error=result.get("error", ""),
        build=GeneratorBuildOut.model_validate(result.get("build") or {}),
        cases=[
            GeneratorRunCaseOut.model_validate(case) for case in result.get("cases", [])
        ],
        finished_at=result.get("finished_at"),
    )


@router.post(
    "", response_model=GeneratorRunStartOut, status_code=status.HTTP_202_ACCEPTED
)
def start_run(
    display_id: str,
    generator_id: int,
    payload: GeneratorRunCreate,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> GeneratorRunStartOut:
    """提交一次生成：202 + run_id，产出直接入库成 tests 行，前端订阅 SSE 或轮询。"""
    problem, generator = _get_generator_or_404(db, user, display_id, generator_id)
    cases = payload.cases
    if not 1 <= len(cases) <= settings.generator_run_case_limit:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail=f"cases must be between 1 and {settings.generator_run_case_limit}",
        )
    for case in cases:
        try:
            shlex.split(case.args)
        except ValueError as exc:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, detail=f"invalid command line: {exc}"
            ) from exc

    # 生成行名字来自请求的显式 name：批内不许重复，也不许与已有测试点重名
    names = [case.name for case in cases]
    if len(set(names)) != len(names):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail="duplicate test names in cases"
        )
    existing_names = set(
        db.scalars(select(Test.name).where(Test.problem_id == problem.id))
    )
    conflicts = sorted(name for name in names if name in existing_names)
    if conflicts:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail=f"test name already exists: {', '.join(conflicts)}",
        )
    existing_count = (
        db.scalar(
            select(func.count()).select_from(Test).where(Test.problem_id == problem.id)
        )
        or 0
    )
    if existing_count + len(cases) > settings.testdata_count_limit:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail=f"testdata count limit exceeded ({settings.testdata_count_limit})",
        )

    # generator 自身要编译通过；标程要顺手产出 .ans；SPJ 还需要 checker 参与流水线判定。
    # validator 可缺（跳过校验）
    _ensure_compiled(generator, "generator")
    solver = db.scalar(
        select(Solver).where(Solver.problem_id == problem.id, Solver.standard.is_(True))
    )
    _ensure_compiled(solver, "standard solver")
    if problem.mode == "special":
        _ensure_compiled(
            db.scalar(select(Checker).where(Checker.problem_id == problem.id)),
            "checker",
        )

    run_id = uuid4().hex
    sweep_expired(problem.id, generator.id)
    directory = generator_run_dir(problem.id, generator.id, run_id)
    directory.mkdir(parents=True, exist_ok=True)
    try:
        (directory / "params.json").write_text(
            json.dumps(
                {"cases": [case.model_dump() for case in cases]}, ensure_ascii=False
            ),
            encoding="utf-8",
        )
        run_generator.apply_async(args=[generator.id, run_id], task_id=run_id)
    except OperationalError:
        shutil.rmtree(directory, ignore_errors=True)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail="task queue unavailable"
        )
    return GeneratorRunStartOut(run_id=run_id, cases=cases)


@router.get("/{run_id}", response_model=GeneratorRunStatusOut)
def get_run(
    display_id: str,
    generator_id: int,
    run_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    wait_ms: Annotated[int, Query(ge=0, le=5000)] = 0,
) -> GeneratorRunStatusOut:
    """读一次生成的结果；status.json 还没写出来时 status 为 incomplete。

    wait_ms > 0 时在同请求内短暂等待（毫秒），省掉前几轮轮询。
    """
    problem, generator = _get_generator_or_404(db, user, display_id, generator_id)
    if not RUN_ID_PATTERN.fullmatch(run_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="run not found")
    directory = generator_run_dir(problem.id, generator.id, run_id)
    if not directory.is_dir():
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="run not found")
    deadline = time.monotonic() + wait_ms / 1000
    while True:
        try:
            result = json.loads((directory / _STATUS_NAME).read_text(encoding="utf-8"))
            return _status_out(run_id, directory, result)
        except FileNotFoundError:
            pass
        if time.monotonic() >= deadline:
            return _status_out(run_id, directory, None)
        time.sleep(0.2)
