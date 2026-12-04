from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import Session, sessionmaker

from distributary.api.views.problems import (
    create_problem,
    create_test,
    delete_problem,
    delete_test,
)
from distributary.core import models, schemas
from distributary.core.db import Base, _enable_foreign_keys, engine
from distributary.core.models import User

# models.Test / schemas.TestCreate 会被 pytest 当成测试类去收集，导入时用模块限定名
_CHILDREN = (
    models.Test,
    models.Generator,
    models.GeneratorRun,
    models.GeneratorRunCase,
    models.Validator,
    models.Checker,
    models.Solver,
    models.SolverRun,
)


@pytest.fixture
def db() -> Iterator[Session]:
    """临时内存库；连接与 core.db 的生产连接一样开启 foreign_keys。"""
    engine = create_engine("sqlite://")
    event.listen(engine, "connect", _enable_foreign_keys)
    Base.metadata.create_all(engine)
    with sessionmaker(
        bind=engine, autoflush=False, expire_on_commit=False
    )() as session:
        yield session


def _seed(db: Session) -> tuple[User, models.Problem, models.Solver]:
    """建一个用户、一道题目、每类代码资源各一条和一条 SolverRun。"""
    user = User(username="u", password_hash="x")
    db.add(user)
    db.flush()
    problem = create_problem(schemas.ProblemCreate(display_id="A", title="t"), user, db)
    solver = models.Solver(
        language="python", code="", problem_id=problem.id, standard=True
    )
    generator = models.Generator(language="python", code="", problem_id=problem.id)
    db.add_all(
        [
            solver,
            generator,
            models.Validator(language="python", code="", problem_id=problem.id),
            models.Checker(language="python", code="", problem_id=problem.id),
        ]
    )
    db.commit()
    db.add(models.SolverRun(problem_id=problem.id, solver_id=solver.id))
    run = models.GeneratorRun(problem_id=problem.id, generator_id=generator.id)
    db.add(run)
    db.commit()
    db.add(
        models.GeneratorRunCase(
            run_id=run.id, index=0, args="", seed=1, verdict="ACCEPTED"
        )
    )
    db.commit()
    return user, problem, solver


def _count(db: Session, model: type) -> int:
    return db.scalar(select(func.count()).select_from(model)) or 0


def test_production_engine_enables_foreign_keys() -> None:
    if engine.dialect.name == "sqlite":
        assert event.contains(engine, "connect", _enable_foreign_keys)


def test_delete_problem_cascades_children(db: Session) -> None:
    user, _, _ = _seed(db)
    delete_problem("A", user, db)
    assert _count(db, models.Problem) == 0
    for model in _CHILDREN:
        assert _count(db, model) == 0


def test_delete_solver_cascades_runs(db: Session) -> None:
    _, _, solver = _seed(db)
    db.delete(solver)
    db.commit()
    assert _count(db, models.SolverRun) == 0
    assert _count(db, models.Solver) == 0
    assert _count(db, models.Problem) == 1


def test_delete_problem_removes_test_files(db: Session, tmp_path: Path) -> None:
    user, problem, _ = _seed(db)
    test = create_test(
        "A", schemas.TestCreate(name="1", input="1 2\n", output="3\n"), user, db
    )
    in_path, ans_path = Path(test.in_path), Path(test.ans_path)
    assert in_path.is_file() and ans_path.is_file()

    delete_problem("A", user, db)

    assert not in_path.exists()
    assert not ans_path.exists()
    assert not (tmp_path / str(problem.id)).exists()
    assert _count(db, models.Test) == 0


def test_delete_test_removes_only_its_files(db: Session) -> None:
    user, _, _ = _seed(db)
    first = create_test(
        "A", schemas.TestCreate(name="1", input="1\n", output="1\n"), user, db
    )
    second = create_test(
        "A", schemas.TestCreate(name="2", input="2\n", output="2\n"), user, db
    )

    delete_test("A", first.id, user, db)

    assert not Path(first.in_path).exists()
    assert not Path(first.ans_path).exists()
    assert Path(second.in_path).is_file()
    assert _count(db, models.Test) == 1
