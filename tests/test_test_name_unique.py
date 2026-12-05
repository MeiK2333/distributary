import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from distributary.api.views.problems import (
    create_problem,
    create_test,
    list_tests,
    update_test,
)
from distributary.core import schemas
from distributary.core.db import Base, _enable_foreign_keys
from distributary.core.models import User


@pytest.fixture
def db() -> Session:
    engine = create_engine("sqlite://")
    event.listen(engine, "connect", _enable_foreign_keys)
    Base.metadata.create_all(engine)
    with sessionmaker(
        bind=engine, autoflush=False, expire_on_commit=False
    )() as session:
        yield session


def _seed(db: Session, user: User) -> None:
    create_problem(schemas.ProblemCreate(display_id="A", title="t"), user, db)
    create_test("A", schemas.TestCreate(name="1", input="1\n", output="1\n"), user, db)
    create_test("A", schemas.TestCreate(name="2", input="2\n", output="2\n"), user, db)
    db.commit()


def test_create_test_rejects_duplicate_name(db: Session) -> None:
    user = User(username="u", password_hash="x")
    db.add(user)
    db.flush()
    _seed(db, user)
    with pytest.raises(HTTPException) as exc_info:
        create_test(
            "A", schemas.TestCreate(name="1", input="x\n", output="x\n"), user, db
        )
    assert exc_info.value.status_code == 409


def test_update_test_rejects_other_test_name(db: Session) -> None:
    user = User(username="u", password_hash="x")
    db.add(user)
    db.flush()
    _seed(db, user)
    first, second = list_tests("A", user, db).items
    with pytest.raises(HTTPException) as exc_info:
        update_test("A", first.id, schemas.TestUpdate(name=second.name), user, db)
    assert exc_info.value.status_code == 409


def test_update_test_allows_own_name(db: Session) -> None:
    user = User(username="u", password_hash="x")
    db.add(user)
    db.flush()
    _seed(db, user)
    first = list_tests("A", user, db).items[0]
    updated = update_test("A", first.id, schemas.TestUpdate(name="1"), user, db)
    assert updated.name == "1"
