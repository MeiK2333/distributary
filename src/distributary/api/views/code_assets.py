import shutil
from collections.abc import Callable
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from loguru import logger
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from distributary.api.security import get_current_user
from distributary.core.db import get_db
from distributary.core.languages import LANGUAGES
from distributary.core.models import (
    Checker,
    Generator,
    Problem,
    Solver,
    Test,
    User,
    Validator,
)
from distributary.core.paths import generator_dir, validator_dir
from distributary.core.schemas import (
    CodeAssetCreate,
    CodeAssetOut,
    CodeAssetPage,
    CodeAssetUpdate,
    SolverCreate,
    SolverOut,
    SolverPage,
    SolverUpdate,
)
from distributary.worker.tasks import check_asset

CodeAssetModel = Generator | Validator | Checker | Solver

Kind = Literal["generator", "validator", "checker", "solver"]


def reset_test_stages(
    db: Session,
    problem_id: int,
    *,
    validator: bool = False,
    solver: bool = False,
    checker: bool = False,
) -> None:
    """把该题目全部测试点的执行结论置回未执行（NULL = 未执行）。

    置空某个节点时其后续节点一并置空（后续结论建立在旧资源的结果上，同样失效）；
    阶段诊断输出随结论一起清空。调用方保证传参已是带级联的前缀，
    例如 validator=True 时 solver / checker 必然也是 True。
    """
    values: dict[str, object] = {}
    if validator:
        values |= {
            "validated": None,
            "validator_id": None,
            "validator_stdout": "",
            "validator_stderr": "",
        }
    if solver:
        values |= {
            "solved": None,
            "solver_id": None,
            "solver_stdout": "",
            "solver_stderr": "",
        }
    if checker:
        values |= {
            "checked": None,
            "checker_id": None,
            "checker_stdout": "",
            "checker_stderr": "",
        }
    if values:
        db.execute(update(Test).where(Test.problem_id == problem_id).values(**values))


def _delete_generator_files(generator: Generator) -> None:
    """删除 generator 后清掉它的生成结果目录；库行已提交，失败只记日志。"""
    directory = generator_dir(generator.problem_id, generator.id)
    try:
        if directory.is_dir():
            shutil.rmtree(directory)
    except OSError as exc:
        logger.warning(f"清理 generator {generator.id} 的生成结果失败：{exc}")


def _delete_validator_files(validator: Validator) -> None:
    """删除 validator 后清掉它的校验结果目录；库行已提交，失败只记日志。"""
    directory = validator_dir(validator.problem_id, validator.id)
    try:
        if directory.is_dir():
            shutil.rmtree(directory)
    except OSError as exc:
        logger.warning(f"清理 validator {validator.id} 的校验结果失败：{exc}")


def _ensure_language(language: str) -> None:
    if language not in LANGUAGES:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail=f"unsupported language: {language}"
        )


def _unset_other_standard(db: Session, problem_id: int, exclude_id: int | None) -> None:
    """标程互斥：将同题目的其他 solver 的 standard 置为 False。"""
    others = db.scalars(
        select(Solver).where(
            Solver.problem_id == problem_id,
            # SQLAlchemy 的 where() 需要显式 == True，裸布尔列会被当真值
            Solver.standard == True,
            Solver.id != exclude_id,
        )
    ).all()
    for other in others:
        other.standard = False


def _ensure_can_be_standard(expected: str, compiled: bool) -> None:
    """只有期望 AC 且编译通过的 solver 才能设为标程。"""
    if expected != "AC" or not compiled:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail="only an AC-expected and compiled solver can be standard",
        )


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


def _dispatch_build_check(kind: Kind, item_id: int) -> None:
    """保存后投递异步编译任务；broker 不可达时不影响保存，只记日志。"""
    try:
        check_asset.apply_async(args=(kind, item_id))
    except Exception:  # noqa: BLE001
        # 保持 warning 级别；traceback 经 loguru 的 opt(exception=True) 带上
        logger.opt(exception=True).warning(f"投递 {kind} #{item_id} 的编译任务失败")


def _make_router(
    kind: Kind,
    model: type[CodeAssetModel],
    *,
    out_schema: type = CodeAssetOut,
    page_schema: type = CodeAssetPage,
    create_schema: type = CodeAssetCreate,
    update_schema: type = CodeAssetUpdate,
    on_delete: Callable[[CodeAssetModel], None] | None = None,
    single_per_problem: bool = False,
) -> APIRouter:
    prefix = f"/problems/{{display_id}}/{kind}"
    router = APIRouter(prefix=prefix, tags=[kind])

    if single_per_problem:
        # 每题最多一项：列表接口直接返回该项本身，没有分页参数
        @router.get("", response_model=out_schema)
        def get_single_item(
            display_id: str,
            user: Annotated[User, Depends(get_current_user)],
            db: Annotated[Session, Depends(get_db)],
        ) -> CodeAssetModel:
            problem = _get_problem_or_404(db, user, display_id)
            item = db.scalar(select(model).where(model.problem_id == problem.id))
            if item is None:
                raise HTTPException(
                    status.HTTP_404_NOT_FOUND, detail=f"{kind} not found"
                )
            return out_schema.model_validate(item)

    else:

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
            total = (
                db.scalar(select(func.count()).select_from(model).where(condition)) or 0
            )
            items = db.scalars(
                select(model)
                .where(condition)
                .order_by(model.id)
                .offset((page - 1) * page_size)
                .limit(page_size)
            ).all()
            return page_schema(
                items=[out_schema.model_validate(item) for item in items],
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
        if single_per_problem:
            existing = db.scalar(select(model).where(model.problem_id == problem.id))
            if existing is not None:
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    detail=f"{kind} already exists for this problem",
                )
        if kind == "solver" and data["standard"]:
            # 新建的 solver 尚无编译结果（compiled=False），标程只能编译通过后再开
            _ensure_can_be_standard(data["expected"], False)
            _unset_other_standard(db, problem.id, None)
        item = model(**data, problem_id=problem.id)
        db.add(item)
        try:
            db.commit()
        except IntegrityError as exc:
            # 并发兜底：唯一约束在库层兜住，转成与预检查一致的 409
            db.rollback()
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail=f"{kind} already exists for this problem",
            ) from exc
        # 保存后投递异步编译
        _dispatch_build_check(kind, item.id)
        return out_schema.model_validate(item)

    @router.get("/{item_id}", response_model=out_schema)
    def get_item(
        display_id: str,
        item_id: int,
        user: Annotated[User, Depends(get_current_user)],
        db: Annotated[Session, Depends(get_db)],
    ) -> CodeAssetModel:
        problem = _get_problem_or_404(db, user, display_id)
        return out_schema.model_validate(
            _get_asset_or_404(db, problem, model, kind, item_id)
        )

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
        if kind == "solver" and data.get("standard", item.standard):
            effective_expected = data.get("expected", item.expected)
            if not item.standard:
                # 从 False 开到 True 才校验；保持 True 的其他字段编辑不受影响
                _ensure_can_be_standard(effective_expected, item.compiled)
            _unset_other_standard(db, item.problem_id, item.id)
        for field, value in data.items():
            setattr(item, field, value)
        if {"language", "code"} & data.keys():
            # 代码 / 语言变了就重置编译状态，等异步任务回写
            item.compiled = False
            item.stdout = ""
            item.stderr = ""
            # 旧代码产出的测试点不再有效：断开 tests 表里指向本记录的来源外键
            column = getattr(Test, f"{kind}_id")
            values = {f"{kind}_id": None}
            if kind == "generator":
                # 旧 generator 的生成诊断随外键断开一并失效
                values |= {"generator_stdout": "", "generator_stderr": ""}
            db.execute(update(Test).where(column == item.id).values(**values))
            # 执行流水线用「当前」的资源：资源代码变了，对应节点及其后续结论全部失效
            if kind == "validator":
                reset_test_stages(
                    db, problem.id, validator=True, solver=True, checker=True
                )
            elif kind == "solver" and item.standard:
                reset_test_stages(db, problem.id, solver=True, checker=True)
            elif kind == "checker" and problem.mode == "special":
                reset_test_stages(db, problem.id, checker=True)
        db.commit()
        if {"language", "code"} & data.keys():
            _dispatch_build_check(kind, item.id)
        return out_schema.model_validate(item)

    @router.delete("/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_item(
        display_id: str,
        item_id: int,
        user: Annotated[User, Depends(get_current_user)],
        db: Annotated[Session, Depends(get_db)],
    ) -> None:
        problem = _get_problem_or_404(db, user, display_id)
        item = _get_asset_or_404(db, problem, model, kind, item_id)
        # 资源删了，对应节点及其后续结论随之失效（FK 由 ondelete=SET NULL 兜底，这里清结论）
        if kind == "validator":
            reset_test_stages(db, problem.id, validator=True, solver=True, checker=True)
        elif kind == "solver" and item.standard:
            reset_test_stages(db, problem.id, solver=True, checker=True)
        elif kind == "checker" and problem.mode == "special":
            reset_test_stages(db, problem.id, checker=True)
        db.delete(item)
        db.commit()
        if on_delete is not None:
            on_delete(item)

    return router


router = APIRouter()
router.include_router(
    _make_router(
        "generator",
        Generator,
        on_delete=_delete_generator_files,
        single_per_problem=True,
    )
)
router.include_router(
    _make_router(
        "validator",
        Validator,
        on_delete=_delete_validator_files,
        single_per_problem=True,
    )
)
router.include_router(_make_router("checker", Checker, single_per_problem=True))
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
