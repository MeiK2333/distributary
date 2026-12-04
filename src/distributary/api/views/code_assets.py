import secrets
import shlex
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from kombu.exceptions import OperationalError
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from distributary.api.security import get_current_user
from distributary.core.config import settings
from distributary.core.db import get_db
from distributary.core.languages import LANGUAGES
from distributary.core.models import (
    Checker,
    Generator,
    GeneratorRun,
    GeneratorRunCase,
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
    GeneratorCaseInputOut,
    GeneratorCaseResult,
    GeneratorOut,
    GeneratorPage,
    GeneratorRunBrief,
    GeneratorRunCreate,
    GeneratorRunOut,
    SolverCreate,
    SolverOut,
    SolverPage,
    SolverRunBrief,
    SolverRunOut,
    SolverUpdate,
)
from distributary.worker.tasks import run_generator, run_solver

CodeAssetModel = Generator | Validator | Checker | Solver
RunModel = type[SolverRun] | type[GeneratorRun]

Kind = Literal["generator", "validator", "checker", "solver"]

_ACTIVE = ("pending", "running")
# run 过期阈值：pending 超过 10 分钟；running 超过 max(10 分钟, 4 × time_limit × cases + 2 分钟)
_STALE_SECONDS = 600
_RUNNING_STALE_EXTRA_SECONDS = 120


def stale_seconds(state: str, time_limit_ms: int, *, cases: int = 1) -> int:
    """run 多久没有更新算过期。"""
    if state == "running":
        return max(
            _STALE_SECONDS,
            4 * time_limit_ms * cases // 1000 + _RUNNING_STALE_EXTRA_SECONDS,
        )
    return _STALE_SECONDS


def _ensure_no_active_run(
    db: Session,
    model: RunModel,
    owner_col: Any,
    owner_id: int,
    time_limit_ms: int,
    cases: int = 1,
    *,
    detail: str,
) -> None:
    """把过期的活动 run 置为 error("stale")；清扫后仍有活动 run 则 409。

    清扫避免 worker 崩溃后入口被永久卡死。
    """
    now = datetime.now(UTC)
    for state in _ACTIVE:
        cutoff = now - timedelta(
            seconds=stale_seconds(state, time_limit_ms, cases=cases)
        )
        db.execute(
            update(model)
            .where(
                owner_col == owner_id,
                model.status == state,
                model.updated_at < cutoff,
            )
            .values(status="error", error="stale"),
            # 时间比较交给数据库：会话里已加载的 run 的 updated_at 是 naive 的，
            # 默认的 evaluate 同步会在 Python 侧比较而报 naive / aware 类型错误
            execution_options={"synchronize_session": "fetch"},
        )
    db.commit()
    active = db.scalar(
        select(model.id).where(owner_col == owner_id, model.status.in_(_ACTIVE))
    )
    if active is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=detail)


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
    run_model: RunModel | None = None,
    run_brief: type[SolverRunBrief] | type[GeneratorRunBrief] | None = None,
) -> APIRouter:
    prefix = f"/problems/{{display_id}}/{kind}"
    router = APIRouter(prefix=prefix, tags=[kind])

    def _serialize(db: Session, item: CodeAssetModel) -> Any:
        if run_model is None:
            return out_schema.model_validate(item)
        out = out_schema.model_validate(item)
        if item.last_run_id is not None:
            last_run = db.get(run_model, item.last_run_id)
            if last_run is not None:
                out.last_run = run_brief.model_validate(last_run)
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
            _ensure_no_active_run(
                db,
                SolverRun,
                SolverRun.solver_id,
                item.id,
                problem.time_limit,
                detail="solver has a run in progress",
            )
        elif kind == "generator":
            # running 的预算按活动 run 的 case 数算
            active = db.scalar(
                select(GeneratorRun).where(
                    GeneratorRun.generator_id == item.id,
                    GeneratorRun.status.in_(_ACTIVE),
                )
            )
            _ensure_no_active_run(
                db,
                GeneratorRun,
                GeneratorRun.generator_id,
                item.id,
                settings.generator_time_limit_ms,
                len(active.cases) if active else 1,
                detail="generator has a run in progress",
            )
        # SolverRun 等子表行由外键级联删除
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
) -> SolverRun:
    problem = _get_problem_or_404(db, user, display_id)
    solver = _get_asset_or_404(db, problem, Solver, "solver", solver_id)
    if solver.language not in LANGUAGES:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail=f"unsupported language: {solver.language}",
        )
    # checker 程序尚未实现：special 模式下只允许标程执行（不比对）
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

    _ensure_no_active_run(
        db,
        SolverRun,
        SolverRun.solver_id,
        solver.id,
        problem.time_limit,
        detail="solver already has a run in progress",
    )

    run = SolverRun(problem_id=problem.id, solver_id=solver.id)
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


generator_run_router = APIRouter(
    prefix="/problems/{display_id}/generator/{generator_id}/runs", tags=["generator"]
)


def _get_generator_run_or_404(
    db: Session, generator: Generator, run_id: int
) -> GeneratorRun:
    run = db.scalar(
        select(GeneratorRun).where(
            GeneratorRun.id == run_id, GeneratorRun.generator_id == generator.id
        )
    )
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="generator run not found")
    return run


def _generator_run_out(db: Session, run: GeneratorRun) -> GeneratorRunOut:
    """run 详情：逐 case 结果从子表按 index 读，不带输入全文。"""
    out = GeneratorRunOut.model_validate(run)
    cases = db.scalars(
        select(GeneratorRunCase)
        .where(GeneratorRunCase.run_id == run.id)
        .order_by(GeneratorRunCase.index)
    ).all()
    out.results = [GeneratorCaseResult.model_validate(case) for case in cases]
    return out


@generator_run_router.post(
    "", response_model=GeneratorRunOut, status_code=status.HTTP_202_ACCEPTED
)
def create_generator_run(
    display_id: str,
    generator_id: int,
    payload: GeneratorRunCreate,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> GeneratorRun:
    problem = _get_problem_or_404(db, user, display_id)
    generator = _get_asset_or_404(db, problem, Generator, "generator", generator_id)
    if generator.language not in LANGUAGES:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail=f"unsupported language: {generator.language}",
        )
    cases = []
    for case in payload.cases:
        try:
            shlex.split(case.args)
        except ValueError as exc:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, detail=f"invalid args: {exc}"
            ) from exc
        # seed 留空则随机补齐，实际取值落进 run.cases，保证可复现
        seed = case.seed if case.seed is not None else secrets.randbelow(1 << 31)
        cases.append({"args": case.args, "seed": seed})

    _ensure_no_active_run(
        db,
        GeneratorRun,
        GeneratorRun.generator_id,
        generator.id,
        settings.generator_time_limit_ms,
        len(cases),
        detail="generator already has a run in progress",
    )

    run = GeneratorRun(problem_id=problem.id, generator_id=generator.id, cases=cases)
    db.add(run)
    db.flush()
    generator.last_run_id = run.id
    db.commit()
    try:
        # 消息只带主键，其余状态都在库里
        run_generator.delay(run.id)
    except OperationalError as exc:
        run.status = "error"
        run.error = f"broker unavailable: {exc}"
        db.commit()
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail="task queue unavailable"
        ) from exc
    # 刚建的 run 还没有 case 行，results 由 response_model 取默认空列表
    return run


@generator_run_router.get("/{run_id}", response_model=GeneratorRunOut)
def get_generator_run(
    display_id: str,
    generator_id: int,
    run_id: int,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> GeneratorRunOut:
    problem = _get_problem_or_404(db, user, display_id)
    generator = _get_asset_or_404(db, problem, Generator, "generator", generator_id)
    return _generator_run_out(db, _get_generator_run_or_404(db, generator, run_id))


@generator_run_router.get(
    "/{run_id}/cases/{index}/input", response_model=GeneratorCaseInputOut
)
def get_generator_case_input(
    display_id: str,
    generator_id: int,
    run_id: int,
    index: int,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> GeneratorCaseInputOut:
    problem = _get_problem_or_404(db, user, display_id)
    generator = _get_asset_or_404(db, problem, Generator, "generator", generator_id)
    run = _get_generator_run_or_404(db, generator, run_id)
    case = db.scalar(
        select(GeneratorRunCase).where(
            GeneratorRunCase.run_id == run.id, GeneratorRunCase.index == index
        )
    )
    # 失败的 case 没有输入
    if case is None or case.input is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="case input not found")
    return GeneratorCaseInputOut(input=case.input)


router = APIRouter()
router.include_router(
    _make_router(
        "generator",
        Generator,
        out_schema=GeneratorOut,
        page_schema=GeneratorPage,
        run_model=GeneratorRun,
        run_brief=GeneratorRunBrief,
    )
)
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
        run_model=SolverRun,
        run_brief=SolverRunBrief,
    )
)
router.include_router(run_router)
router.include_router(generator_run_router)
