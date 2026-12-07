from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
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
def login(payload: UserLogin, db: Annotated[Session, Depends(get_db)]) -> TokenOut:
    user = db.scalar(select(User).where(User.username == payload.username))
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="invalid credentials")
    token, expires_at = create_access_token(user.id)
    return TokenOut(access_token=token, expires_at=expires_at)
