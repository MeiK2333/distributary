from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from distributary.api.views import code_assets, problems
from distributary.core.db import Base, _enable_foreign_keys
from distributary.core.models import Checker, Problem, Solver, User, Validator

# Test 模型换别名导入：以 Test 开头的名字会被 pytest 当成测试类去收集
from distributary.core.models import Test as DbTest
from distributary.core.schemas import CodeAssetUpdate, TestUpdate

_VALIDATOR = "/problems/{display_id}/validator/{item_id}"
_SOLVER = "/problems/{display_id}/solver/{item_id}"
_CHECKER = "/problems/{display_id}/checker/{item_id}"
_TEST = "/problems/{display_id}/tests/{test_id}"


@pytest.fixture
def db() -> Iterator[Session]:
    engine = create_engine("sqlite://")
    event.listen(engine, "connect", _enable_foreign_keys)
    Base.metadata.create_all(engine)
    with sessionmaker(
        bind=engine, autoflush=False, expire_on_commit=False
    )() as session:
        yield session


def _conclusion(test: DbTest) -> tuple[bool | None, bool | None, bool | None]:
    return (test.validated, test.solved, test.checked)


@pytest.fixture
def seeded(
    db: Session,
) -> tuple[User, Problem, list[DbTest], Validator, Solver, Checker]:
    user = User(username="u", password_hash="x")
    db.add(user)
    db.flush()
    problem = Problem(user_id=user.id, display_id="A", title="t", mode="special")
    db.add(problem)
    db.flush()
    tests = [
        DbTest(
            name=str(index),
            in_path=f"/data/{index}.in",
            ans_path=f"/data/{index}.ans",
            problem_id=problem.id,
        )
        for index in (1, 2)
    ]
    db.add_all(tests)
    validator = Validator(
        language="python", code="print(1)", problem_id=problem.id, compiled=True
    )
    solver = Solver(
        language="python",
        code="print(2)",
        problem_id=problem.id,
        standard=True,
        compiled=True,
    )
    checker = Checker(
        language="python", code="print(3)", problem_id=problem.id, compiled=True
    )
    db.add_all([validator, solver, checker])
    db.commit()
    # 先给两个测试点写一份「全部通过」的执行结论与各阶段诊断输出
    for test in tests:
        test.validated = True
        test.validator_id = validator.id
        test.solved = True
        test.solver_id = solver.id
        test.checked = True
        test.checker_id = checker.id
        test.generator_stdout = "gen-out"
        test.generator_stderr = "gen-err"
        test.validator_stderr = "val-err"
        test.solver_stdout = "sol-out"
        test.solver_stderr = "sol-err"
        test.checker_stderr = "chk-err"
    db.commit()
    return user, problem, tests, validator, solver, checker


def _endpoint(router: Any, path: str, method: str):
    for route in router.routes:
        # 顶层 router 里被 include 的子 router 包装成 _IncludedRouter，递归进它的 routes
        inner = getattr(route, "original_router", None)
        if inner is not None:
            try:
                return _endpoint(inner, path, method)
            except AssertionError:
                continue
        if getattr(route, "path", None) == path and method in route.methods:
            return route.endpoint
    raise AssertionError(f"route not found: {method} {path}")


def _patch_asset(
    router: Any, path: str, user: User, db: Session, item_id: int, payload: dict
) -> Any:
    return _endpoint(router, path, "PATCH")(
        "A", item_id, CodeAssetUpdate.model_validate(payload), user, db
    )


def test_updating_validator_resets_all_stages(
    db: Session,
    seeded: tuple[User, Problem, list[DbTest], Validator, Solver, Checker],
) -> None:
    user, _, tests, validator, _, _ = seeded

    _patch_asset(
        code_assets.router, _VALIDATOR, user, db, validator.id, {"code": "print(9)"}
    )

    for test in tests:
        assert _conclusion(test) == (None, None, None)
        # 被重置阶段的诊断输出一并清空，generator 阶段的保留
        assert test.validator_stdout == test.validator_stderr == ""
        assert test.solver_stdout == test.solver_stderr == ""
        assert test.checker_stdout == test.checker_stderr == ""
        assert (test.generator_stdout, test.generator_stderr) == ("gen-out", "gen-err")


def test_updating_standard_solver_keeps_validated(
    db: Session,
    seeded: tuple[User, Problem, list[DbTest], Validator, Solver, Checker],
) -> None:
    user, _, tests, _, solver, _ = seeded

    _patch_asset(code_assets.router, _SOLVER, user, db, solver.id, {"code": "print(9)"})

    for test in tests:
        assert _conclusion(test) == (True, None, None)


def test_updating_checker_only_resets_checked(
    db: Session,
    seeded: tuple[User, Problem, list[DbTest], Validator, Solver, Checker],
) -> None:
    user, _, tests, _, _, checker = seeded

    _patch_asset(
        code_assets.router, _CHECKER, user, db, checker.id, {"code": "print(9)"}
    )

    for test in tests:
        assert _conclusion(test) == (True, True, None)


def test_updating_nonstandard_solver_resets_nothing(
    db: Session,
    seeded: tuple[User, Problem, list[DbTest], Validator, Solver, Checker],
) -> None:
    user, problem, tests, _, _, _ = seeded
    extra = Solver(
        language="python", code="print(4)", problem_id=problem.id, standard=False
    )
    db.add(extra)
    db.commit()

    _patch_asset(code_assets.router, _SOLVER, user, db, extra.id, {"code": "print(9)"})

    for test in tests:
        assert _conclusion(test) == (True, True, True)


def test_updating_checker_in_standard_mode_resets_nothing(
    db: Session,
    seeded: tuple[User, Problem, list[DbTest], Validator, Solver, Checker],
) -> None:
    user, problem, tests, _, _, checker = seeded
    problem.mode = "standard"
    db.commit()

    _patch_asset(
        code_assets.router, _CHECKER, user, db, checker.id, {"code": "print(9)"}
    )

    for test in tests:
        assert _conclusion(test) == (True, True, True)


def test_deleting_validator_resets_all_stages(
    db: Session,
    seeded: tuple[User, Problem, list[DbTest], Validator, Solver, Checker],
) -> None:
    user, _, tests, validator, _, _ = seeded

    _endpoint(code_assets.router, _VALIDATOR, "DELETE")("A", validator.id, user, db)

    for test in tests:
        assert _conclusion(test) == (None, None, None)
        assert test.validator_stdout == test.validator_stderr == ""


def test_updating_test_input_resets_only_that_test(
    db: Session,
    seeded: tuple[User, Problem, list[DbTest], Validator, Solver, Checker],
    tmp_path: Any,
) -> None:
    user, _problem, tests, _, _, _ = seeded
    monkey_target = tests[0]
    # in_path 落在临时目录，避免视图函数写真实数据目录
    monkey_target.in_path = str(tmp_path / "1.in")
    monkey_target.ans_path = str(tmp_path / "1.ans")
    db.commit()

    _endpoint(problems.router, _TEST, "PATCH")(
        "A",
        monkey_target.id,
        TestUpdate(input="new input"),
        user,
        db,
    )

    assert _conclusion(monkey_target) == (None, None, None)
    # 数据被手改后全部阶段（含生成阶段）的诊断输出一并失效
    assert monkey_target.generator_stdout == monkey_target.generator_stderr == ""
    assert monkey_target.validator_stdout == monkey_target.validator_stderr == ""
    assert monkey_target.solver_stdout == monkey_target.solver_stderr == ""
    assert monkey_target.checker_stdout == monkey_target.checker_stderr == ""
    assert _conclusion(tests[1]) == (True, True, True)
    assert (tests[1].generator_stdout, tests[1].generator_stderr) == (
        "gen-out",
        "gen-err",
    )


def test_updating_generator_code_clears_generation_outputs(
    db: Session,
    seeded: tuple[User, Problem, list[DbTest], Validator, Solver, Checker],
) -> None:
    from distributary.core.models import Generator

    user, problem, tests, *_ = seeded
    generator = Generator(
        language="python", code="print(1)", problem_id=problem.id, compiled=True
    )
    db.add(generator)
    db.commit()
    for test in tests:
        test.generator_id = generator.id
    db.commit()

    _patch_asset(
        code_assets.router,
        "/problems/{display_id}/generator/{item_id}",
        user,
        db,
        generator.id,
        {"code": "print(9)"},
    )

    for test in tests:
        assert test.generator_id is None
        assert test.generator_stdout == test.generator_stderr == ""


def test_reset_execution_clears_stage_outputs_but_keeps_generator(
    seeded: tuple[User, Problem, list[DbTest], Validator, Solver, Checker],
) -> None:
    from distributary.api.views.test_executions import _reset_execution

    *_, tests, _, _, _ = seeded
    test = tests[0]

    _reset_execution(test)

    assert test.validator_stdout == test.validator_stderr == ""
    assert test.solver_stdout == test.solver_stderr == ""
    assert test.checker_stdout == test.checker_stderr == ""
    # 重跑执行不会重新生成输入，生成阶段的诊断保留
    assert (test.generator_stdout, test.generator_stderr) == ("gen-out", "gen-err")


def test_get_test_diagnostics_returns_stage_outputs(
    db: Session,
    seeded: tuple[User, Problem, list[DbTest], Validator, Solver, Checker],
) -> None:
    user, _problem, tests, *_ = seeded

    out = _endpoint(
        problems.router, "/problems/{display_id}/tests/{test_id}/diagnostics", "GET"
    )("A", tests[0].id, user, db)

    assert out.generator_stdout == "gen-out"
    assert out.generator_stderr == "gen-err"
    assert out.validator_stdout == ""
    assert out.validator_stderr == "val-err"
    assert out.solver_stdout == "sol-out"
    assert out.checker_stderr == "chk-err"
