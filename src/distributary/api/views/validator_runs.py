import json
import logging
import shutil
import time
from pathlib import Path
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from kombu.exceptions import OperationalError
from sqlalchemy import select
from sqlalchemy.orm import Session

from distributary.api.security import get_current_user
from distributary.core.config import settings
from distributary.core.db import get_db
from distributary.core.models import Problem, Test, User, Validator
from distributary.core.paths import RUN_ID_PATTERN, validator_dir, validator_run_dir
from distributary.core.schemas import (
    GeneratorBuildOut,
    ValidatorCaseOut,
    ValidatorRunCreate,
    ValidatorRunOut,
)
from distributary.worker.tasks import run_validator

router = APIRouter(
    prefix="/problems/{display_id}/validator/{validator_id}/runs", tags=["validator"]
)
logger = logging.getLogger(__name__)

_RESULT_NAME = "result.json"
_POLL_SECONDS = 0.2


def _get_validator_or_404(
    db: Session, user: User, display_id: str, validator_id: int
) -> Validator:
    problem = db.scalar(
        select(Problem).where(
            Problem.user_id == user.id, Problem.display_id == display_id
        )
    )
    if problem is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="problem not found")
    validator = db.scalar(
        select(Validator).where(
            Validator.problem_id == problem.id, Validator.id == validator_id
        )
    )
    if validator is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="validator not found")
    return validator


def _run_dir_or_404(validator: Validator, run_id: str) -> Path:
    """run 目录由 API 在触发时创建；不存在（或不是 uuid hex）即 404。"""
    if RUN_ID_PATTERN.fullmatch(run_id):
        directory = validator_run_dir(validator.problem_id, validator.id, run_id)
        if directory.is_dir():
            return directory
    raise HTTPException(status.HTTP_404_NOT_FOUND, detail="run not found")


def _read_result(directory: Path) -> dict | None:
    """读 worker 写的 result.json；还没写出来时返回 None。"""
    try:
        return json.loads((directory / _RESULT_NAME).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


def _run_out(run_id: str, result: dict | None) -> ValidatorRunOut:
    if result is None:
        return ValidatorRunOut(run_id=run_id, status="incomplete")
    return ValidatorRunOut(
        run_id=run_id,
        status=result["status"],
        error=result.get("error", ""),
        build=GeneratorBuildOut.model_validate(result.get("build") or {}),
        cases=[
            ValidatorCaseOut.model_validate(case) for case in result.get("cases", [])
        ],
        finished_at=result.get("finished_at"),
    )


def _sweep_expired(problem_id: int, validator_id: int) -> None:
    """清掉该 validator 下超过保留期的 run 目录；失败只记日志。"""
    base = validator_dir(problem_id, validator_id)
    cutoff = time.time() - settings.validator_run_keep_seconds
    try:
        entries = list(base.iterdir())
    except FileNotFoundError:
        return
    except OSError as exc:
        logger.warning("扫描 %s 的校验结果失败：%s", base, exc)
        return
    for entry in entries:
        try:
            if entry.is_dir() and entry.stat().st_mtime < cutoff:
                shutil.rmtree(entry)
        except OSError as exc:
            logger.warning("清理过期的校验结果 %s 失败：%s", entry, exc)


@router.post("", response_model=ValidatorRunOut)
def start_run(
    display_id: str,
    validator_id: int,
    payload: ValidatorRunCreate,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> ValidatorRunOut:
    """同步执行一次校验：投给 worker 后等 run 目录里的 result.json，返回这次的结果。

    超时返回 504，任务继续执行，结果之后出现在该 run 目录里。
    """
    validator = _get_validator_or_404(db, user, display_id, validator_id)
    # 去重并保持弹窗里的顺序，结果行与列表一一对应
    test_ids = list(dict.fromkeys(payload.test_ids))
    if not test_ids:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail="test_ids must not be empty"
        )
    if len(test_ids) > settings.testdata_count_limit:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail=f"at most {settings.testdata_count_limit} tests per run",
        )
    owned = set(
        db.scalars(
            select(Test.id).where(
                Test.problem_id == validator.problem_id, Test.id.in_(test_ids)
            )
        ).all()
    )
    if owned != set(test_ids):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail="test_ids must belong to the problem"
        )

    run_id = uuid4().hex
    _sweep_expired(validator.problem_id, validator.id)
    directory = validator_run_dir(validator.problem_id, validator.id, run_id)
    directory.mkdir(parents=True, exist_ok=True)
    try:
        run_validator.apply_async(args=[validator.id, test_ids], task_id=run_id)
    except OperationalError as exc:
        shutil.rmtree(directory, ignore_errors=True)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail="task queue unavailable"
        ) from exc

    deadline = time.monotonic() + settings.validator_run_timeout_seconds
    while True:
        result = _read_result(directory)
        if result is not None:
            return _run_out(run_id, result)
        if time.monotonic() >= deadline:
            raise HTTPException(
                status.HTTP_504_GATEWAY_TIMEOUT,
                detail={"message": "validator run timed out", "run_id": run_id},
            )
        time.sleep(_POLL_SECONDS)


@router.get("/{run_id}", response_model=ValidatorRunOut)
def get_run(
    display_id: str,
    validator_id: int,
    run_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> ValidatorRunOut:
    """读一次校验的结果；result.json 还没写出来时 status 为 incomplete。"""
    validator = _get_validator_or_404(db, user, display_id, validator_id)
    directory = _run_dir_or_404(validator, run_id)
    return _run_out(run_id, _read_result(directory))
