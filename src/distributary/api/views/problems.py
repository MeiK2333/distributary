import shutil
from pathlib import Path
from typing import Annotated
from uuid import uuid4

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    UploadFile,
    status,
)
from loguru import logger
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from distributary.api.security import get_current_user
from distributary.core.config import settings
from distributary.core.db import get_db
from distributary.core.models import (
    Checker,
    Generator,
    Problem,
    Solver,
    Test,
    User,
    Validator,
)
from distributary.core.schemas import (
    ProblemBrief,
    ProblemCreate,
    ProblemOut,
    ProblemPage,
    ProblemUpdate,
    SampleOut,
    TestContentOut,
    TestCreate,
    TestDiagnosticsOut,
    TestOut,
    TestPage,
    TestUpdate,
)

router = APIRouter(prefix="/problems", tags=["problems"])


def _display_id_exists(db: Session, user: User, display_id: str) -> bool:
    return (
        db.scalar(
            select(Problem).where(
                Problem.user_id == user.id, Problem.display_id == display_id
            )
        )
        is not None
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


@router.post("", response_model=ProblemOut, status_code=status.HTTP_201_CREATED)
def create_problem(
    payload: ProblemCreate,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> Problem:
    if _display_id_exists(db, user, payload.display_id):
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="display_id already exists"
        )
    problem = Problem(user_id=user.id, **payload.model_dump())
    db.add(problem)
    db.commit()
    return problem


@router.get("", response_model=ProblemPage)
def list_problems(
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> ProblemPage:
    condition = Problem.user_id == user.id
    total = db.scalar(select(func.count()).select_from(Problem).where(condition)) or 0
    problems = db.scalars(
        select(Problem)
        .where(condition)
        .order_by(Problem.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    items = [ProblemBrief.model_validate(p) for p in problems]
    # 按当前页的题目 id 批量补摘要，避免逐行子查询
    ids = [p.id for p in problems]
    if ids:
        counts = db.execute(
            select(Test.problem_id, func.count())
            .where(Test.problem_id.in_(ids))
            .group_by(Test.problem_id)
        ).all()
        count_by_problem = {pid: count for pid, count in counts}
        # 通过全部流程的测试点：validator 失败（False）不算，缺 validator（NULL）视为跳过；
        # solved 必须为 True，checked 必须非空且为 True
        passed = db.execute(
            select(Test.problem_id, func.count())
            .where(
                Test.problem_id.in_(ids),
                Test.validated.isnot(False),
                Test.solved.is_(True),
                Test.checked.is_(True),
            )
            .group_by(Test.problem_id)
        ).all()
        passed_by_problem = {pid: count for pid, count in passed}
        # 三类单例资源要求已编译通过才算可用
        flags = {
            kind: set(
                db.scalars(
                    select(model.problem_id).where(
                        model.problem_id.in_(ids), model.compiled.is_(True)
                    )
                )
            )
            for kind, model in (
                ("generator", Generator),
                ("validator", Validator),
                ("checker", Checker),
            )
        }
        # 标程要已编译才算可用（只有期望 AC 的 solver 能设为标程，无需再查 expected）
        flags["solver"] = set(
            db.scalars(
                select(Solver.problem_id).where(
                    Solver.problem_id.in_(ids),
                    Solver.standard.is_(True),
                    Solver.compiled.is_(True),
                )
            )
        )
        for item, problem in zip(items, problems):
            item.testdata_count = count_by_problem.get(problem.id, 0)
            item.testdata_passed = passed_by_problem.get(problem.id, 0)
            item.generator = problem.id in flags["generator"]
            item.validator = problem.id in flags["validator"]
            item.solver = problem.id in flags["solver"]
            # 标准赛制不需要 checker，直接视为可用
            item.checker = problem.mode == "standard" or problem.id in flags["checker"]
    return ProblemPage(items=items, total=total, page=page, page_size=page_size)


@router.get("/{display_id}/readiness")
def get_readiness(
    display_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict[str, bool]:
    """执行链路的资源就绪状态（单个请求替代前端逐类轮询）。

    generator / validator / checker 要求该类资源存在且编译通过；
    solver 要求存在已编译且标记为标程的记录，口径与题目列表摘要一致。
    """
    problem = _get_problem_or_404(db, user, display_id)

    def has_compiled(model: type[Generator] | type[Validator] | type[Checker]) -> bool:
        return (
            db.scalar(
                select(model.id).where(
                    model.problem_id == problem.id, model.compiled.is_(True)
                )
            )
            is not None
        )

    solver_ready = (
        db.scalar(
            select(Solver.id).where(
                Solver.problem_id == problem.id,
                Solver.standard.is_(True),
                Solver.compiled.is_(True),
            )
        )
        is not None
    )
    return {
        "generator": has_compiled(Generator),
        "validator": has_compiled(Validator),
        "solver": solver_ready,
        "checker": has_compiled(Checker),
    }


@router.get("/{display_id}/tests", response_model=TestPage)
def list_tests(
    display_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> TestPage:
    problem = _get_problem_or_404(db, user, display_id)
    condition = Test.problem_id == problem.id
    total = db.scalar(select(func.count()).select_from(Test).where(condition)) or 0
    items = db.scalars(
        select(Test)
        .where(condition)
        # 自然排序：先按名称长度再按名称，让 test5 排在 test10 前面
        .order_by(func.length(Test.name), Test.name, Test.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return TestPage(items=items, total=total, page=page, page_size=page_size)


def _get_test_or_404(db: Session, user: User, display_id: str, test_id: int) -> Test:
    problem = _get_problem_or_404(db, user, display_id)
    test = db.scalar(
        select(Test).where(Test.problem_id == problem.id, Test.id == test_id)
    )
    if test is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="test not found")
    return test


def _test_names(db: Session, problem_id: int, *, exclude_id: int | None) -> set[str]:
    condition = Test.problem_id == problem_id
    if exclude_id is not None:
        condition &= Test.id != exclude_id
    return set(db.scalars(select(Test.name).where(condition)))


def _read_test_file(path: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _unlink_test_files(tests: list[Test]) -> None:
    """删除测试点的 .in / .ans 文件；库行由调用方负责。"""
    for test in tests:
        Path(test.in_path).expanduser().unlink(missing_ok=True)
        Path(test.ans_path).expanduser().unlink(missing_ok=True)


@router.get("/{display_id}/samples", response_model=list[SampleOut])
def list_samples(
    display_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> list[SampleOut]:
    problem = _get_problem_or_404(db, user, display_id)
    samples = db.scalars(
        select(Test)
        .where(Test.problem_id == problem.id, Test.sample.is_(True))
        .order_by(Test.id)
    ).all()
    return [
        SampleOut(
            id=test.id,
            name=test.name,
            input=_read_test_file(test.in_path),
            output=_read_test_file(test.ans_path),
        )
        for test in samples
    ]


@router.patch("/{display_id}/tests/{test_id}", response_model=TestOut)
def update_test(
    display_id: str,
    test_id: int,
    payload: TestUpdate,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> Test:
    test = _get_test_or_404(db, user, display_id, test_id)
    fields = payload.model_dump(exclude_unset=True)
    new_name = fields.get("name")
    if (
        new_name is not None
        and new_name != test.name
        and new_name in _test_names(db, test.problem_id, exclude_id=test.id)
    ):
        raise HTTPException(status.HTTP_409_CONFLICT, detail="test name already exists")
    # input / output 存文件而非数据库列，先落盘并同步大小
    data = fields.pop("input", None)
    if data is not None:
        in_path = Path(test.in_path).expanduser()
        in_path.write_text(data, encoding="utf-8")
        test.in_size = in_path.stat().st_size
    data = fields.pop("output", None)
    if data is not None:
        ans_path = Path(test.ans_path).expanduser()
        ans_path.write_text(data, encoding="utf-8")
        test.ans_size = ans_path.stat().st_size
    for field, value in fields.items():
        setattr(test, field, value)
    # 数据变了，旧的执行结论与各阶段诊断输出全部失效：
    # 三个节点连同来源外键一起置回未执行，诊断输出清空（含生成阶段）
    if "input" in payload.model_fields_set or "output" in payload.model_fields_set:
        test.validated = None
        test.validator_id = None
        test.validator_stdout = ""
        test.validator_stderr = ""
        test.solved = None
        test.solver_id = None
        test.solver_stdout = ""
        test.solver_stderr = ""
        test.checked = None
        test.checker_id = None
        test.checker_stdout = ""
        test.checker_stderr = ""
        test.generator_stdout = ""
        test.generator_stderr = ""
    db.commit()
    return test


@router.post(
    "/{display_id}/tests", response_model=TestOut, status_code=status.HTTP_201_CREATED
)
def create_test(
    display_id: str,
    payload: TestCreate,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> Test:
    problem = _get_problem_or_404(db, user, display_id)
    if payload.name and payload.name in _test_names(db, problem.id, exclude_id=None):
        raise HTTPException(status.HTTP_409_CONFLICT, detail="test name already exists")
    base = Path(settings.testdata_dir).expanduser() / str(problem.id)
    base.mkdir(parents=True, exist_ok=True)
    stem = uuid4().hex
    in_path = base / f"{stem}.in"
    ans_path = base / f"{stem}.ans"
    in_path.write_text(payload.input, encoding="utf-8")
    ans_path.write_text(payload.output, encoding="utf-8")
    test = Test(
        name=payload.name,
        in_path=str(in_path),
        ans_path=str(ans_path),
        in_size=in_path.stat().st_size,
        ans_size=ans_path.stat().st_size,
        problem_id=problem.id,
    )
    db.add(test)
    db.commit()
    return test


@router.post(
    "/{display_id}/tests/upload",
    response_model=TestOut,
    status_code=status.HTTP_201_CREATED,
)
async def upload_test(
    display_id: str,
    input: Annotated[UploadFile, File()],
    output: Annotated[UploadFile, File()],
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    name: Annotated[str | None, Form()] = None,
) -> Test:
    """上传一对 .in / .ans 文件创建测试点；name 缺省取输入文件名的 stem。"""
    problem = _get_problem_or_404(db, user, display_id)
    count = (
        db.scalar(
            select(func.count()).select_from(Test).where(Test.problem_id == problem.id)
        )
        or 0
    )
    if count >= settings.testdata_count_limit:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail="testdata count limit reached"
        )
    test_name = (name or Path(input.filename or "").stem).strip()
    if not test_name:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="test name is required")
    if len(test_name) > 128:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="test name too long")
    if test_name in _test_names(db, problem.id, exclude_id=None):
        raise HTTPException(status.HTTP_409_CONFLICT, detail="test name already exists")
    limit = settings.testdata_file_size_limit_bytes
    in_data = await input.read(limit + 1)
    out_data = await output.read(limit + 1)
    if len(in_data) > limit or len(out_data) > limit:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="test file too large")
    base = Path(settings.testdata_dir).expanduser() / str(problem.id)
    base.mkdir(parents=True, exist_ok=True)
    stem = uuid4().hex
    in_path = base / f"{stem}.in"
    ans_path = base / f"{stem}.ans"
    in_path.write_bytes(in_data)
    ans_path.write_bytes(out_data)
    test = Test(
        name=test_name,
        in_path=str(in_path),
        ans_path=str(ans_path),
        in_size=len(in_data),
        ans_size=len(out_data),
        problem_id=problem.id,
        source="upload",
    )
    db.add(test)
    db.commit()
    return test


@router.get("/{display_id}/tests/{test_id}/content", response_model=TestContentOut)
def get_test_content(
    display_id: str,
    test_id: int,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> TestContentOut:
    test = _get_test_or_404(db, user, display_id, test_id)
    return TestContentOut(
        input=_read_test_file(test.in_path),
        output=_read_test_file(test.ans_path),
    )


@router.get(
    "/{display_id}/tests/{test_id}/diagnostics", response_model=TestDiagnosticsOut
)
def get_test_diagnostics(
    display_id: str,
    test_id: int,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> TestDiagnosticsOut:
    """读取一个测试点各执行阶段最近一次的诊断输出（按需接口，不进列表页）。"""
    test = _get_test_or_404(db, user, display_id, test_id)
    return TestDiagnosticsOut.model_validate(test)


@router.delete("/{display_id}/tests/{test_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_test(
    display_id: str,
    test_id: int,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> None:
    test = _get_test_or_404(db, user, display_id, test_id)
    db.delete(test)
    db.commit()
    # 库行已提交，文件清理失败只记日志
    try:
        _unlink_test_files([test])
    except OSError as exc:
        logger.warning(f"清理测试点 {test.id} 的文件失败：{exc}")


@router.get("/{display_id}", response_model=ProblemOut)
def get_problem(
    display_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> Problem:
    return _get_problem_or_404(db, user, display_id)


@router.patch("/{display_id}", response_model=ProblemOut)
def update_problem(
    display_id: str,
    payload: ProblemUpdate,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> Problem:
    problem = _get_problem_or_404(db, user, display_id)
    new_display_id = payload.display_id
    if (
        new_display_id is not None
        and new_display_id != display_id
        and _display_id_exists(db, user, new_display_id)
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="display_id already exists"
        )
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(problem, field, value)
    db.commit()
    return problem


@router.delete("/{display_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_problem(
    display_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> None:
    problem = _get_problem_or_404(db, user, display_id)
    tests = db.scalars(select(Test).where(Test.problem_id == problem.id)).all()
    # 子表行由外键级联删除
    db.delete(problem)
    db.commit()
    # 库已提交，文件清理失败只记日志
    directory = Path(settings.testdata_dir).expanduser() / str(problem.id)
    try:
        _unlink_test_files(tests)
        if directory.is_dir():
            shutil.rmtree(directory)
    except OSError as exc:
        logger.warning(f"清理题目 {display_id} 的测试数据失败：{exc}")
