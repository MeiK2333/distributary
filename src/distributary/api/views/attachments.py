import shutil
from pathlib import Path
from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Query,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials
from loguru import logger
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from distributary.api.security import bearer, decode_access_token, get_current_user
from distributary.api.views.problems import _get_problem_or_404
from distributary.core.config import settings
from distributary.core.db import get_db
from distributary.core.models import Attachment, User
from distributary.core.paths import attachment_dir
from distributary.core.schemas import AttachmentOut

router = APIRouter(prefix="/problems", tags=["attachments"])


def _get_attachment_by_name_or_404(
    db: Session, problem_id: int, name: str
) -> Attachment:
    attachment = db.scalar(
        select(Attachment).where(
            Attachment.problem_id == problem_id, Attachment.name == name
        )
    )
    if attachment is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="attachment not found")
    return attachment


@router.post(
    "/{display_id}/attachments",
    response_model=AttachmentOut,
    status_code=status.HTTP_201_CREATED,
)
async def upload_attachment(
    display_id: str,
    file: Annotated[UploadFile, File()],
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> Attachment:
    """上传一个附件；重名直接 409，大小与数量限制在视图层校验（400 而不是 422）。"""
    problem = _get_problem_or_404(db, user, display_id)
    name = (file.filename or "").strip()
    # 名字只用于展示与下载 URL，不进磁盘路径；但仍挡住路径分隔符
    if not name or len(name) > 255 or "/" in name or "\\" in name:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="invalid file name")
    count = (
        db.scalar(
            select(func.count())
            .select_from(Attachment)
            .where(Attachment.problem_id == problem.id)
        )
        or 0
    )
    if count >= settings.attachment_count_limit:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail="attachment count limit reached"
        )
    if (
        db.scalar(
            select(Attachment).where(
                Attachment.problem_id == problem.id, Attachment.name == name
            )
        )
        is not None
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="attachment name already exists"
        )
    limit = settings.attachment_file_size_limit_bytes
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="attachment too large")
    attachment = Attachment(
        name=name,
        size=len(data),
        content_type=file.content_type or "",
        problem_id=problem.id,
    )
    db.add(attachment)
    try:
        # 先 flush 拿到 id 再落盘，目录按附件 id 隔离，文件名不参与路径
        db.flush()
        directory = attachment_dir(problem.id, attachment.id)
        directory.mkdir(parents=True, exist_ok=True)
        (directory / name).write_bytes(data)
        db.commit()
    except OSError as exc:
        db.rollback()
        logger.warning(f"保存附件 {name} 失败：{exc}")
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR, detail="failed to store attachment"
        ) from exc
    return attachment


@router.get("/{display_id}/attachments", response_model=list[AttachmentOut])
def list_attachments(
    display_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> list[Attachment]:
    problem = _get_problem_or_404(db, user, display_id)
    return list(
        db.scalars(
            select(Attachment)
            .where(Attachment.problem_id == problem.id)
            .order_by(Attachment.id)
        ).all()
    )


def _get_download_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    db: Annotated[Session, Depends(get_db)],
    token: Annotated[str | None, Query()] = None,
) -> User:
    """下载鉴权：Authorization 头或 ?token= 查询参数二选一。

    查询参数是为了让题面里手动引用的图片 / 链接（<img> / <a> 无法带请求头）也能工作。
    """
    raw = credentials.credentials if credentials is not None else token
    if not raw:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="not authenticated")
    user = db.get(User, decode_access_token(raw))
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="user not found")
    return user


@router.get("/{display_id}/attachments/{name}")
def download_attachment(
    display_id: str,
    name: str,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[User, Depends(_get_download_user)],
) -> FileResponse:
    # 下载 URL 直接用文件名（/problems/A/attachments/img.png），题面里手动引用更直观
    problem = _get_problem_or_404(db, user, display_id)
    attachment = _get_attachment_by_name_or_404(db, problem.id, name)
    path = attachment_dir(attachment.problem_id, attachment.id) / attachment.name
    if not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="attachment file missing")
    # 不让同源存储的文件被当成 HTML 渲染，避免存储型 XSS
    media_type = attachment.content_type or "application/octet-stream"
    if media_type.startswith(("text/html", "application/xhtml")):
        media_type = "application/octet-stream"
    return FileResponse(
        path,
        media_type=media_type,
        filename=attachment.name,
        headers={"X-Content-Type-Options": "nosniff"},
    )


# 无 /api 前缀的短路由：题面里复制出的 ./attachments/<name> 相对
# /problems/<display_id>/<tab> 页面解析后就是这个路径
short_router = APIRouter(prefix="/problems", tags=["attachments"])
short_router.add_api_route(
    "/{display_id}/attachments/{name}", download_attachment, methods=["GET"]
)


@router.delete(
    "/{display_id}/attachments/{attachment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_attachment(
    display_id: str,
    attachment_id: int,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> None:
    problem = _get_problem_or_404(db, user, display_id)
    attachment = db.scalar(
        select(Attachment).where(
            Attachment.problem_id == problem.id, Attachment.id == attachment_id
        )
    )
    if attachment is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="attachment not found")
    directory = attachment_dir(attachment.problem_id, attachment.id)
    db.delete(attachment)
    db.commit()
    # 库行已提交，文件清理失败只记日志
    try:
        if directory.is_dir():
            shutil.rmtree(directory)
    except OSError as exc:
        logger.warning(f"清理附件 {attachment.id} 的文件失败：{exc}")
