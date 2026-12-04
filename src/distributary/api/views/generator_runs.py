import json
import logging
import shlex
import shutil
import time
from datetime import UTC, datetime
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
from distributary.core.models import Generator, Problem, User
from distributary.core.paths import RUN_ID_PATTERN, generator_dir, generator_run_dir
from distributary.core.schemas import (
    GeneratorBuildOut,
    GeneratorCaseInputOut,
    GeneratorCaseOut,
    GeneratorFileOut,
    GeneratorRunBrief,
    GeneratorRunCreate,
    GeneratorRunOut,
)
from distributary.worker.tasks import run_generator

router = APIRouter(
    prefix="/problems/{display_id}/generator/{generator_id}/runs", tags=["generator"]
)
logger = logging.getLogger(__name__)

_RESULT_NAME = "result.json"
_POLL_SECONDS = 0.2
_PREVIEW_BYTES = 64 << 10
_LIST_LIMIT = 100


def _get_generator_or_404(
    db: Session, user: User, display_id: str, generator_id: int
) -> Generator:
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
    return generator


def _run_dir_or_404(generator: Generator, run_id: str) -> Path:
    """run 目录由 API 在触发时创建；不存在（或不是 uuid hex）即 404。"""
    if RUN_ID_PATTERN.fullmatch(run_id):
        directory = generator_run_dir(generator.problem_id, generator.id, run_id)
        if directory.is_dir():
            return directory
    raise HTTPException(status.HTTP_404_NOT_FOUND, detail="run not found")


def _files(directory: Path) -> list[GeneratorFileOut]:
    """run 目录里已落盘的输入：<index>.in，按组号排序。"""
    files: list[GeneratorFileOut] = []
    try:
        paths = list(directory.iterdir())
    except OSError:
        return files
    for path in paths:
        if path.suffix != ".in" or not path.stem.isdigit():
            continue
        try:
            size = path.stat().st_size
        except OSError:
            continue
        files.append(GeneratorFileOut(index=int(path.stem), size=size))
    return sorted(files, key=lambda item: item.index)


def _read_result(directory: Path) -> dict | None:
    """读 worker 写的 result.json；还没写出来时返回 None。"""
    try:
        return json.loads((directory / _RESULT_NAME).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


def _run_out(run_id: str, directory: Path, result: dict | None) -> GeneratorRunOut:
    files = _files(directory)
    total = sum(item.size for item in files)
    if result is None:
        return GeneratorRunOut(
            run_id=run_id, status="incomplete", files=files, total_bytes=total
        )
    return GeneratorRunOut(
        run_id=run_id,
        status=result["status"],
        error=result.get("error", ""),
        build=GeneratorBuildOut.model_validate(result.get("build") or {}),
        cases=[
            GeneratorCaseOut.model_validate(case) for case in result.get("cases", [])
        ],
        files=files,
        total_bytes=total,
        finished_at=result.get("finished_at"),
    )


def _sweep_expired(problem_id: int, generator_id: int) -> None:
    """清掉该 generator 下超过保留期的 run 目录；失败只记日志。"""
    base = generator_dir(problem_id, generator_id)
    cutoff = time.time() - settings.generator_run_keep_seconds
    try:
        entries = list(base.iterdir())
    except FileNotFoundError:
        return
    except OSError as exc:
        logger.warning("扫描 %s 的生成结果失败：%s", base, exc)
        return
    for entry in entries:
        try:
            if entry.is_dir() and entry.stat().st_mtime < cutoff:
                shutil.rmtree(entry)
        except OSError as exc:
            logger.warning("清理过期的生成结果 %s 失败：%s", entry, exc)


@router.post("", response_model=GeneratorRunOut)
def start_run(
    display_id: str,
    generator_id: int,
    payload: GeneratorRunCreate,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> GeneratorRunOut:
    """同步执行一次生成：投给 worker 后等 run 目录里的 result.json，返回这次的结果。

    超时返回 504，任务继续执行，结果之后出现在该 run 目录里。
    """
    generator = _get_generator_or_404(db, user, display_id, generator_id)
    cases = [case.model_dump() for case in payload.cases]
    if not 1 <= len(cases) <= settings.generator_run_case_limit:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail=f"cases must be between 1 and {settings.generator_run_case_limit}",
        )
    for case in cases:
        try:
            shlex.split(case["args"])
        except ValueError as exc:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, detail=f"invalid command line: {exc}"
            ) from exc

    run_id = uuid4().hex
    _sweep_expired(generator.problem_id, generator.id)
    directory = generator_run_dir(generator.problem_id, generator.id, run_id)
    directory.mkdir(parents=True, exist_ok=True)
    try:
        run_generator.apply_async(args=[generator.id, cases], task_id=run_id)
    except OperationalError as exc:
        shutil.rmtree(directory, ignore_errors=True)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail="task queue unavailable"
        ) from exc

    deadline = time.monotonic() + settings.generator_run_timeout_seconds
    while True:
        result = _read_result(directory)
        if result is not None:
            return _run_out(run_id, directory, result)
        if time.monotonic() >= deadline:
            raise HTTPException(
                status.HTTP_504_GATEWAY_TIMEOUT,
                detail={"message": "generator run timed out", "run_id": run_id},
            )
        time.sleep(_POLL_SECONDS)


@router.get("", response_model=list[GeneratorRunBrief])
def list_runs(
    display_id: str,
    generator_id: int,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> list[GeneratorRunBrief]:
    """扫本地目录列出该 generator 的生成结果，最近的在前。"""
    generator = _get_generator_or_404(db, user, display_id, generator_id)
    try:
        entries = list(generator_dir(generator.problem_id, generator.id).iterdir())
    except FileNotFoundError:
        return []
    items: list[GeneratorRunBrief] = []
    for entry in entries:
        if not RUN_ID_PATTERN.fullmatch(entry.name):
            continue
        try:
            if not entry.is_dir():
                continue
            mtime = entry.stat().st_mtime
        except OSError:
            continue
        files = _files(entry)
        items.append(
            GeneratorRunBrief(
                run_id=entry.name,
                mtime=datetime.fromtimestamp(mtime, tz=UTC),
                completed=(entry / _RESULT_NAME).is_file(),
                files=files,
                total_bytes=sum(item.size for item in files),
            )
        )
    items.sort(key=lambda item: item.mtime, reverse=True)
    return items[:_LIST_LIMIT]


@router.get("/{run_id}", response_model=GeneratorRunOut)
def get_run(
    display_id: str,
    generator_id: int,
    run_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> GeneratorRunOut:
    """读一次生成的结果；result.json 还没写出来时 status 为 incomplete。"""
    generator = _get_generator_or_404(db, user, display_id, generator_id)
    directory = _run_dir_or_404(generator, run_id)
    return _run_out(run_id, directory, _read_result(directory))


@router.get("/{run_id}/cases/{index}/input", response_model=GeneratorCaseInputOut)
def get_case_input(
    display_id: str,
    generator_id: int,
    run_id: str,
    index: int,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> GeneratorCaseInputOut:
    """预览某一组的输入，超过 64 KiB 的部分不返回。"""
    generator = _get_generator_or_404(db, user, display_id, generator_id)
    directory = _run_dir_or_404(generator, run_id)
    path = directory / f"{index}.in"
    try:
        size = path.stat().st_size
        with path.open("rb") as stream:
            data = stream.read(_PREVIEW_BYTES + 1)
    except OSError as exc:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, detail="case input not found"
        ) from exc
    return GeneratorCaseInputOut(
        input=data[:_PREVIEW_BYTES].decode("utf-8", errors="replace"),
        truncated=len(data) > _PREVIEW_BYTES,
        size=size,
    )


@router.delete("/{run_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_run(
    display_id: str,
    generator_id: int,
    run_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> None:
    generator = _get_generator_or_404(db, user, display_id, generator_id)
    shutil.rmtree(_run_dir_or_404(generator, run_id))
