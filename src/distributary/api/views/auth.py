import time
from threading import Lock
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from distributary.api.security import (
    create_access_token,
    hash_password,
    verify_password,
)
from distributary.api.views.templates import copy_template_problems
from distributary.core.db import get_db
from distributary.core.models import User
from distributary.core.schemas import TokenOut, UserCreate, UserLogin, UserOut

router = APIRouter(prefix="/auth", tags=["auth"])

# 登录失败限速：同 IP + 用户名连续失败 N 次后，窗口期内直接拒绝（内存实现，单进程足够）。
# 锁定通过后清零；成功登录同样清零。
LOGIN_FAIL_LIMIT = 5
LOGIN_FAIL_WINDOW_SECONDS = 60.0
_login_failures: dict[str, list[float]] = {}
_login_failures_lock = Lock()


def _prune(now: float, failures: list[float]) -> list[float]:
    return [ts for ts in failures if now - ts < LOGIN_FAIL_WINDOW_SECONDS]


def _raise_if_locked(key: str) -> None:
    with _login_failures_lock:
        failures = _prune(time.monotonic(), _login_failures.get(key, []))
        _login_failures[key] = failures
        if len(failures) >= LOGIN_FAIL_LIMIT:
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                detail="too many failed logins, try again later",
            )


def _record_failure(key: str) -> None:
    with _login_failures_lock:
        failures = _prune(time.monotonic(), _login_failures.get(key, []))
        failures.append(time.monotonic())
        _login_failures[key] = failures


def _clear_failures(key: str) -> None:
    with _login_failures_lock:
        _login_failures.pop(key, None)


def _fail_key(request: Request, username: str) -> str:
    host = request.client.host if request.client is not None else "unknown"
    return f"{host}:{username}"


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register(payload: UserCreate, db: Annotated[Session, Depends(get_db)]) -> User:
    if db.scalar(select(User).where(User.username == payload.username)) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="username already exists")
    user = User(
        username=payload.username, password_hash=hash_password(payload.password)
    )
    db.add(user)
    db.commit()
    # 注册即送模板题：复制失败只记日志，账号照常创建
    copy_template_problems(db, user)
    return user


@router.post("/login", response_model=TokenOut)
def login(
    payload: UserLogin, request: Request, db: Annotated[Session, Depends(get_db)]
) -> TokenOut:
    key = _fail_key(request, payload.username)
    _raise_if_locked(key)
    user = db.scalar(select(User).where(User.username == payload.username))
    if user is None or not verify_password(payload.password, user.password_hash):
        _record_failure(key)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="invalid credentials")
    _clear_failures(key)
    token, expires_at = create_access_token(user.id)
    return TokenOut(access_token=token, expires_at=expires_at, username=user.username)


def reset_login_failures() -> None:
    """清空失败计数（测试用）。"""
    with _login_failures_lock:
        _login_failures.clear()
