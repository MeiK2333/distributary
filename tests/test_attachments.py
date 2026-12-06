import asyncio
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import HTTPException, UploadFile
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import Session, sessionmaker
from starlette.datastructures import Headers

from distributary.api.security import create_access_token
from distributary.api.views.attachments import (
    delete_attachment,
    download_attachment,
    list_attachments,
    upload_attachment,
)
from distributary.api.views.problems import create_problem, delete_problem
from distributary.core import schemas
from distributary.core.config import settings
from distributary.core.db import Base, _enable_foreign_keys
from distributary.core.models import User
from distributary.core.paths import attachment_dir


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


@pytest.fixture
def user(db: Session) -> User:
    user = User(username="u", password_hash="x")
    db.add(user)
    db.flush()
    return user


@pytest.fixture
def problem(db: Session, user: User):
    return create_problem(schemas.ProblemCreate(display_id="A", title="t"), user, db)


def _upload(name: str, content: bytes, content_type: str = "text/plain") -> UploadFile:
    headers = Headers({"content-type": content_type})
    return UploadFile(
        file=PathlessBytes(content), size=len(content), filename=name, headers=headers
    )


class PathlessBytes:
    """极简的 read() 文件对象，充当 UploadFile 的 file。"""

    def __init__(self, data: bytes) -> None:
        self.data = data

    def read(self, size: int = -1) -> bytes:
        return self.data if size < 0 else self.data[:size]


def test_upload_and_list(db: Session, user: User, problem: schemas.ProblemOut) -> None:
    created = asyncio.run(
        upload_attachment("A", _upload("img.png", b"png!", "image/png"), user, db)
    )
    assert created.name == "img.png"
    assert created.size == 4
    assert created.content_type == "image/png"
    stored = attachment_dir(created.problem_id, created.id) / "img.png"
    assert stored.read_bytes() == b"png!"

    items = list_attachments("A", user, db)
    assert [item.id for item in items] == [created.id]


def test_upload_rejects_bad_name(
    db: Session, user: User, problem: schemas.ProblemOut
) -> None:
    for name in ("", "a/b.png", "a\\b.png", "x" * 256):
        with pytest.raises(HTTPException) as exc:
            asyncio.run(upload_attachment("A", _upload(name, b""), user, db))
        assert exc.value.status_code == 400


def test_upload_duplicate_name_conflict(
    db: Session, user: User, problem: schemas.ProblemOut
) -> None:
    asyncio.run(upload_attachment("A", _upload("a.txt", b"1"), user, db))
    with pytest.raises(HTTPException) as exc:
        asyncio.run(upload_attachment("A", _upload("a.txt", b"2"), user, db))
    assert exc.value.status_code == 409


def test_upload_count_limit(
    db: Session,
    user: User,
    problem: schemas.ProblemOut,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "attachment_count_limit", 1)
    asyncio.run(upload_attachment("A", _upload("a.txt", b"1"), user, db))
    with pytest.raises(HTTPException) as exc:
        asyncio.run(upload_attachment("A", _upload("b.txt", b"2"), user, db))
    assert exc.value.status_code == 400


def test_upload_size_limit(
    db: Session,
    user: User,
    problem: schemas.ProblemOut,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "attachment_file_size_limit_bytes", 4)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(upload_attachment("A", _upload("big.txt", b"12345"), user, db))
    assert exc.value.status_code == 400


def test_download_with_query_token(
    db: Session, user: User, problem: schemas.ProblemOut
) -> None:
    from distributary.api.views.attachments import _get_download_user

    created = asyncio.run(
        upload_attachment("A", _upload("img.png", b"png!", "image/png"), user, db)
    )
    token, _ = create_access_token(user.id)
    token_user = _get_download_user(None, db, token=token)
    assert token_user.id == user.id
    response = download_attachment("A", "img.png", db, token_user)
    assert response.media_type == "image/png"


def test_delete_and_cascade(
    db: Session, user: User, problem: schemas.ProblemOut
) -> None:
    from distributary.core.models import Attachment

    created = asyncio.run(upload_attachment("A", _upload("a.txt", b"1"), user, db))
    directory = attachment_dir(created.problem_id, created.id)

    delete_attachment("A", created.id, user, db)
    assert not directory.exists()
    assert db.scalar(select(Attachment)) is None

    # 删除题目：子表行级联清理，delete_problem 会 rmtree 整个题目目录
    again = asyncio.run(upload_attachment("A", _upload("b.txt", b"2"), user, db))
    db.expire_all()
    delete_problem("A", user, db)
    assert db.scalar(select(func.count()).select_from(Attachment)) == 0
    assert not (Path(str(settings.testdata_dir)) / str(created.problem_id)).exists()
