from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from kombu.exceptions import OperationalError
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from distributary.api.security import get_current_user
from distributary.core.db import get_db
from distributary.core.languages import LANGUAGES
from distributary.core.models import (
    Checker,
    Generator,
    Problem,
    Solver,
    SolverRun,
    Test,
    User,
    Validator,
)
from distributary.core.schemas import (
    SOLVER_EXPECTED_VALUES,
    CodeAssetCreate,
    CodeAssetOut,
    CodeAssetPage,
    CodeAssetUpdate,
    SolverCreate,
    SolverOut,
    SolverPage,
    SolverRunBrief,
    SolverRunCreate,
    SolverRunOut,
    SolverUpdate,
)
from distributary.worker.tasks import run_solver

CodeAssetModel = Generator | Validator | Checker | Solver

Kind = Literal["generator", "validator", "checker", "solver"]

_ACTIVE = ("pending", "running")
# run 过期阈值：pending 超过 10 分钟；running 超过 max(10 分钟, 4 × time_limit + 2 分钟)
_STALE_SECONDS = 600
_RUNNING_STALE_EXTRA_SECONDS = 120


def stale_seconds(state: str, time_limit_ms: int) -> int:
    """run 多久没有更新算过期。"""
    if state == "running":
        return max(
            _STALE_SECONDS,
            4 * time_limit_ms // 1000 + _RUNNING_STALE_EXTRA_SECONDS,
        )
    return _STALE_SECONDS


def _expire_stale_runs(db: Session, solver_id: int, time_limit_ms: int) -> None:
    """把过期的活动 run 置为 error("stale")，避免 worker 崩溃后入口被永久卡死。"""
    now = datetime.now(UTC)
    for state in _ACTIVE:
        cutoff = now - timedelta(seconds=stale_seconds(state, time_limit_ms))
        db.execute(
            update(SolverRun)
            .where(
                SolverRun.solver_id == solver_id,
                SolverRun.status == state,
                SolverRun.updated_at < cutoff,
            )
            .values(status="error", error="stale")
        )
    db.commit()


def _active_run(db: Session, solver_id: int) -> SolverRun | None:
    return db.scalar(
        select(SolverRun).where(
            SolverRun.solver_id == solver_id, SolverRun.status.in_(_ACTIVE)
        )
    )


def _ensure_language(language: str) -> None:
    if language not in LANGUAGES:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail=f"unsupported language: {language}"
        )


def _ensure_expected(expected: str) -> None:
    if expected not in SOLVER_EXPECTED_VALUES:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail=f"invalid expected verdict: {expected}"
        )


def _ensure_standard_solver(standard: bool, expected: str) -> None:
    """只有期望结果为 ACCEPTED 的 solver 才能标记为标程。"""
    if standard and expected != "ACCEPTED":
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail="only a solver with expected ACCEPTED can be standard",
        )


def _unset_other_standard(db: Session, problem_id: int, exclude_id: int | None) -> None:
    """标程互斥：将同题目的其他 solver 的 standard 置为 False。"""
    others = db.scalars(
        select(Solver).where(
            Solver.problem_id == problem_id,
            Solver.standard == True,  # noqa: E712
            Solver.id != exclude_id,
        )
    ).all()
    for other in others:
        other.standard = False


def _get_problem_or_404(db: Session, user: User, display_id: str) -> Problem:
    problem = db.scalar(
        select(Problem).where(
            Problem.user_id == user.id, Problem.display_id == display_id
        )
    )
    if problem is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="problem not found")
    return problem


def _get_asset_or_404(
    db: Session, problem: Problem, model: type[CodeAssetModel], kind: str, item_id: int
) -> CodeAssetModel:
    item = db.scalar(
        select(model).where(model.problem_id == problem.id, model.id == item_id)
    )
    if item is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=f"{kind} not found")
    return item


def _make_router(
    kind: Kind,
    model: type[CodeAssetModel],
    *,
    out_schema: type = CodeAssetOut,
    page_schema: type = CodeAssetPage,
    create_schema: type = CodeAssetCreate,
    update_schema: type = CodeAssetUpdate,
) -> APIRouter:
    prefix = f"/problems/{{display_id}}/{kind}"
    router = APIRouter(prefix=prefix, tags=[kind])

    def _serialize(db: Session, item: CodeAssetModel) -> Any:
        if kind != "solver":
            return out_schema.model_validate(item)
        out = SolverOut.model_validate(item)
        if item.last_run_id is not None:
            last_run = db.get(SolverRun, item.last_run_id)
            if last_run is not None:
                out.last_run = SolverRunBrief.model_validate(last_run)
        return out

    @router.get("", response_model=page_schema)
    def list_items(
        display_id: str,
        user: Annotated[User, Depends(get_current_user)],
        db: Annotated[Session, Depends(get_db)],
        page: Annotated[int, Query(ge=1)] = 1,
        page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    ) -> CodeAssetPage:
        problem = _get_problem_or_404(db, user, display_id)
        condition = model.problem_id == problem.id
        total = db.scalar(select(func.count()).select_from(model).where(condition)) or 0
        items = db.scalars(
            select(model)
            .where(condition)
            .order_by(model.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
        return page_schema(
            items=[_serialize(db, item) for item in items],
            total=total,
            page=page,
            page_size=page_size,
        )

    @router.post("", response_model=out_schema, status_code=status.HTTP_201_CREATED)
    def create_item(
        display_id: str,
        payload: create_schema,
        user: Annotated[User, Depends(get_current_user)],
        db: Annotated[Session, Depends(get_db)],
    ) -> CodeAssetModel:
        problem = _get_problem_or_404(db, user, display_id)
        data = payload.model_dump()
        _ensure_language(data["language"])
        if kind == "solver":
            _ensure_expected(data["expected"])
            _ensure_standard_solver(data["standard"], data["expected"])
            if data["standard"]:
                _unset_other_standard(db, problem.id, None)
        item = model(**data, problem_id=problem.id)
        db.add(item)
        db.commit()
        return _serialize(db, item)

    @router.get("/{item_id}", response_model=out_schema)
    def get_item(
        display_id: str,
        item_id: int,
        user: Annotated[User, Depends(get_current_user)],
        db: Annotated[Session, Depends(get_db)],
    ) -> CodeAssetModel:
        problem = _get_problem_or_404(db, user, display_id)
        return _serialize(db, _get_asset_or_404(db, problem, model, kind, item_id))

    @router.patch("/{item_id}", response_model=out_schema)
    def update_item(
        display_id: str,
        item_id: int,
        payload: update_schema,
        user: Annotated[User, Depends(get_current_user)],
        db: Annotated[Session, Depends(get_db)],
    ) -> CodeAssetModel:
        problem = _get_problem_or_404(db, user, display_id)
        item = _get_asset_or_404(db, problem, model, kind, item_id)
        data = payload.model_dump(exclude_unset=True)
        if "language" in data:
            _ensure_language(data["language"])
        if kind == "solver":
            if "expected" in data:
                _ensure_expected(data["expected"])
            _ensure_standard_solver(
                data.get("standard", item.standard), data.get("expected", item.expected)
            )
            if data.get("standard", item.standard):
                _unset_other_standard(db, item.problem_id, item.id)
        for field, value in data.items():
            setattr(item, field, value)
        db.commit()
        return _serialize(db, item)

    @router.delete("/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_item(
        display_id: str,
        item_id: int,
        user: Annotated[User, Depends(get_current_user)],
        db: Annotated[Session, Depends(get_db)],
    ) -> None:
        problem = _get_problem_or_404(db, user, display_id)
        item = _get_asset_or_404(db, problem, model, kind, item_id)
        if kind == "solver":
            _expire_stale_runs(db, item.id, problem.time_limit)
            if _active_run(db, item.id) is not None:
                raise HTTPException(
                    status.HTTP_409_CONFLICT, detail="solver has a run in progress"
                )
            # 项目 SQLite 的 foreign_keys = 0，ondelete 不生效，显式删除
            db.execute(delete(SolverRun).where(SolverRun.solver_id == item.id))
        db.delete(item)
        db.commit()

    return router


run_router = APIRouter(
    prefix="/problems/{display_id}/solver/{solver_id}/runs", tags=["solver"]
)


@run_router.post("", response_model=SolverRunOut, status_code=status.HTTP_202_ACCEPTED)
def create_solver_run(
    display_id: str,
    solver_id: int,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    payload: SolverRunCreate | None = None,
) -> SolverRun:
    problem = _get_problem_or_404(db, user, display_id)
    solver = _get_asset_or_404(db, problem, Solver, "solver", solver_id)
    overwrite = payload.overwrite_answers if payload is not None else False
    if solver.language not in LANGUAGES:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail=f"unsupported language: {solver.language}",
        )
    if overwrite and not solver.standard:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail="only a standard solver can overwrite answers",
        )
    # checker 程序尚未实现：special 模式下只允许标程执行（不比对，只生成答案）
    if problem.mode == "special" and not solver.standard:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail="non-standard solver is not supported in special mode",
        )
    has_tests = db.scalar(
        select(func.count()).select_from(Test).where(Test.problem_id == problem.id)
    )
    if not has_tests:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="problem has no tests")

    _expire_stale_runs(db, solver.id, problem.time_limit)
    if _active_run(db, solver.id) is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="solver already has a run in progress"
        )

    run = SolverRun(
        problem_id=problem.id, solver_id=solver.id, overwrite_answers=overwrite
    )
    db.add(run)
    db.flush()
    solver.last_run_id = run.id
    db.commit()
    try:
        # 消息只带主键，其余状态都在库里
        run_solver.delay(run.id)
    except OperationalError as exc:
        run.status = "error"
        run.error = f"broker unavailable: {exc}"
        db.commit()
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail="task queue unavailable"
        ) from exc
    return run


@run_router.get("/{run_id}", response_model=SolverRunOut)
def get_solver_run(
    display_id: str,
    solver_id: int,
    run_id: int,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> SolverRun:
    problem = _get_problem_or_404(db, user, display_id)
    solver = _get_asset_or_404(db, problem, Solver, "solver", solver_id)
    run = db.scalar(
        select(SolverRun).where(
            SolverRun.id == run_id, SolverRun.solver_id == solver.id
        )
    )
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="solver run not found")
    return run


router = APIRouter()
router.include_router(_make_router("generator", Generator))
router.include_router(_make_router("validator", Validator))
router.include_router(_make_router("checker", Checker))
router.include_router(
    _make_router(
        "solver",
        Solver,
        out_schema=SolverOut,
        page_schema=SolverPage,
        create_schema=SolverCreate,
        update_schema=SolverUpdate,
    )
)
router.include_router(run_router)
