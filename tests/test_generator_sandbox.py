import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from distributary.core.db import Base, _enable_foreign_keys
from distributary.core.models import Generator, Problem, Solver, User, Validator

# 别名导入：Test 开头的名字会被 pytest 当成测试类去收集
from distributary.core.models import Test as DbTest
from distributary.core.paths import generator_run_dir as _run_dir
from distributary.worker import generator, testexec

# generator：固定输出 "42\n"；validator：输入必须是数字；solver：原样回显输入
GENERATOR_CODE = "print(42)\n"
VALIDATOR_CODE = "import sys\ndata = sys.stdin.read().strip()\nassert data.isdigit()\n"
SOLVER_CODE = "import sys\nprint(sys.stdin.read().strip())\n"

_RUN_ID = "c" * 32


@pytest.fixture
def engine_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[dict]:
    """临时 sqlite 库，generator 与 testexec 两个模块共用；testdata_dir 已由 autouse fixture 隔离。"""
    engine = create_engine(f"sqlite:///{tmp_path / 'db.sqlite3'}")
    event.listen(engine, "connect", _enable_foreign_keys)
    Base.metadata.create_all(engine)
    maker = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(generator, "SessionLocal", maker)
    monkeypatch.setattr(testexec, "SessionLocal", maker)
    yield {"maker": maker, "tmp_path": tmp_path}


def _seed(maker) -> tuple[int, int]:
    with maker() as db:
        user = User(username="u", password_hash="x")
        db.add(user)
        db.flush()
        problem = Problem(user_id=user.id, display_id="A", title="t")
        db.add(problem)
        db.flush()
        generator_row = Generator(
            language="python", code=GENERATOR_CODE, problem_id=problem.id, compiled=True
        )
        db.add(generator_row)
        db.add(
            Validator(
                language="python",
                code=VALIDATOR_CODE,
                problem_id=problem.id,
                compiled=True,
            )
        )
        db.add(
            Solver(
                language="python",
                code=SOLVER_CODE,
                problem_id=problem.id,
                standard=True,
                compiled=True,
            )
        )
        db.commit()
        return problem.id, generator_row.id


def _generate(problem_id: int, generator_id: int, run_id: str) -> dict:
    directory = _run_dir(problem_id, generator_id, run_id)
    directory.mkdir(parents=True)
    (directory / "params.json").write_text(
        json.dumps(
            {
                "cases": [
                    {"name": "data1", "args": ""},
                    {"name": "data2", "args": "--seed 2"},
                ]
            }
        ),
        encoding="utf-8",
    )
    generator.execute(run_id, generator_id)
    return json.loads((directory / "status.json").read_text(encoding="utf-8"))


def _run_generate(rootfs_dir, engine_db: dict) -> dict:
    if not (rootfs_dir / "python").is_dir():
        pytest.skip("rootfs 未构建：python")
    maker = engine_db["maker"]
    problem_id, generator_id = _seed(maker)
    status = _generate(problem_id, generator_id, _RUN_ID)
    with maker() as db:
        rows = db.scalars(select(DbTest).where(DbTest.problem_id == problem_id)).all()
    return {"status": status, "rows": rows}


@pytest.mark.sandbox
def test_generate_creates_tests_with_pipeline_conclusions(
    rootfs_dir, engine_db
) -> None:
    result = _run_generate(rootfs_dir, engine_db)
    assert result["status"]["status"] == "ok"
    rows = result["rows"]
    assert len(rows) == 2
    for row in rows:
        assert row.name in ("data1", "data2")
        assert row.source == "generator"
        assert row.generator_id is not None
        in_text = Path(row.in_path).read_text(encoding="utf-8")
        assert in_text == "42\n"
        assert row.in_size == len(in_text.encode())
        # 标程顺手产出的 .ans 与结论流水线各自就位
        assert Path(row.ans_path).read_text(encoding="utf-8") == "42\n"
        assert row.ans_size == 3
        assert row.validated is True
        assert row.solved is True
        assert row.checked is True


@pytest.mark.sandbox
def test_generate_without_validator_skips_validation(rootfs_dir, engine_db) -> None:
    if not (rootfs_dir / "python").is_dir():
        pytest.skip("rootfs 未构建：python")
    maker = engine_db["maker"]
    problem_id, generator_id = _seed(maker)
    with maker() as db:
        validator = db.scalars(select(Validator)).first()
        db.delete(validator)
        db.commit()
    status = _generate(problem_id, generator_id, "d" * 32)
    assert status["status"] == "ok"
    with maker() as db:
        rows = db.scalars(select(DbTest)).all()
    for row in rows:
        # 没跑校验：validated 保持 NULL，求解 / 判定照常
        assert row.validated is None
        assert row.validator_id is None
        assert row.solved is True
        assert row.checked is True
