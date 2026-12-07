"""登录失败限速：同 IP + 用户名连续失败达到上限后锁定，窗口内直接拒绝。"""

import pytest
from fastapi import HTTPException, Request
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from distributary.api.security import hash_password
from distributary.api.views.auth import (
    LOGIN_FAIL_LIMIT,
    login,
    reset_login_failures,
)
from distributary.core.db import Base, _enable_foreign_keys
from distributary.core.models import User


@pytest.fixture
def db() -> Session:
    """临时内存库；连接与 core.db 的生产连接一样开启 foreign_keys。"""
    engine = create_engine("sqlite://")
    event.listen(engine, "connect", _enable_foreign_keys)
    Base.metadata.create_all(engine)
    with sessionmaker(
        bind=engine, autoflush=False, expire_on_commit=False
    )() as session:
        yield session


@pytest.fixture(autouse=True)
def clean_failures() -> None:
    reset_login_failures()


def _request(host: str = "10.0.0.1") -> Request:
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/auth/login",
        "client": (host, 12345),
        "headers": [],
    }
    return Request(scope)


@pytest.fixture
def login_user(db: Session) -> User:
    user = User(username="alice", password_hash=hash_password("right-password"))
    db.add(user)
    db.commit()
    return user


def _try_login(db: Session, password: str, host: str = "10.0.0.1") -> None:
    from distributary.core.schemas import UserLogin

    login(
        UserLogin(username="alice", password=password),
        _request(host),
        db,
    )


def test_login_locks_after_consecutive_failures(db: Session, login_user: User) -> None:
    for _ in range(LOGIN_FAIL_LIMIT):
        with pytest.raises(HTTPException) as exc:
            _try_login(db, "wrong")
        assert exc.value.status_code == 401

    # 达到上限后，即使密码正确也拒绝
    with pytest.raises(HTTPException) as exc:
        _try_login(db, "right-password")
    assert exc.value.status_code == 429


def test_lockout_is_per_ip_and_username(db: Session, login_user: User) -> None:
    for _ in range(LOGIN_FAIL_LIMIT):
        with pytest.raises(HTTPException):
            _try_login(db, "wrong", host="10.0.0.1")

    # 换一个来源 IP 不受影响
    _try_login(db, "right-password", host="10.0.0.2")


def test_successful_login_resets_counter(db: Session, login_user: User) -> None:
    for _ in range(LOGIN_FAIL_LIMIT - 1):
        with pytest.raises(HTTPException):
            _try_login(db, "wrong")

    # 成功一次后计数清零：还能再承受完整的失败额度
    _try_login(db, "right-password")
    for _ in range(LOGIN_FAIL_LIMIT - 1):
        with pytest.raises(HTTPException) as exc:
            _try_login(db, "wrong")
        assert exc.value.status_code == 401
