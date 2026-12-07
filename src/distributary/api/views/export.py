import io
import json
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from distributary.api.security import get_current_user, get_download_user
from distributary.api.views.export_data import (
    ProblemData,
    asset_extension,
    collect_problem_data,
    problem_meta,
)
from distributary.api.views.problems import _get_problem_or_404
from distributary.core.db import get_db
from distributary.core.models import User

router = APIRouter(prefix="/problems", tags=["export"])


@dataclass
class FormatSpec:
    """一种导出格式：key 是 URL 参数，label 展示用，build 返回 zip 内完整条目集。"""

    label: str
    build: Callable[[ProblemData], dict[str, bytes]]


FORMATS: dict[str, FormatSpec] = {}


def _register_format(
    key: str, label: str, build: Callable[[ProblemData], dict[str, bytes]]
) -> None:
    FORMATS[key] = FormatSpec(label=label, build=build)


# ---- generic：平台无关的整题包，结构对齐种子题目录 ----


def _build_generic(data: ProblemData) -> dict[str, bytes]:
    problem = data.problem
    root = problem.display_id
    entries: dict[str, bytes] = {
        f"{root}/problem.json": json.dumps(
            problem_meta(problem), ensure_ascii=False, indent=2
        ).encode("utf-8")
    }
    # 测试点按 name 命名；文件缺失时跳过该文件（导出尽力而为，不中断整包）
    for test in data.tests:
        if test.in_bytes is not None:
            entries[f"{root}/tests/{test.name}.in"] = test.in_bytes
        if test.ans_bytes is not None:
            entries[f"{root}/tests/{test.name}.ans"] = test.ans_bytes
    for stem, asset in (
        ("generator", data.generator),
        ("validator", data.validator),
        ("checker", data.checker),
    ):
        if asset is not None:
            ext = asset_extension(asset.language)
            entries[f"{root}/{stem}{ext}"] = asset.code.encode("utf-8")
    for index, solver in enumerate(data.solvers, start=1):
        ext = asset_extension(solver.language)
        entries[f"{root}/solvers/solver_{index}{ext}"] = solver.code.encode("utf-8")
    for name, content in data.attachments:
        entries[f"{root}/attachments/{name}"] = content
    return entries


_register_format("generic", "generic", _build_generic)

# 平台格式打包器见 export_platforms.py（本文件底部注册，避免循环 import）
from distributary.api.views.export_platforms import register_platform_formats

register_platform_formats(_register_format)


def _zip_response(data: ProblemData, spec: FormatSpec, name: str) -> Response:
    entries = spec.build(data)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for path, content in entries.items():
            zf.writestr(path, content)
    # display_id 限定为 ASCII 字母数字，直接放进 filename 是安全的
    return Response(
        content=buffer.getvalue(),
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{name}.zip"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/{display_id}/export/formats")
def list_export_formats(
    display_id: str,
    user: Annotated[User, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> list[str]:
    _get_problem_or_404(db, user, display_id)
    return list(FORMATS)


@router.get("/{display_id}/export")
def export_problem(
    display_id: str,
    user: Annotated[User, Depends(get_download_user)],
    db: Annotated[Session, Depends(get_db)],
    format: Annotated[str, Query()] = "generic",
) -> Response:
    """把整道题按指定平台格式打成 zip 下载；format 取 FORMATS 的 key。

    鉴权走 get_download_user：前端直链下载（<a download> + ?token=）无法带请求头。
    """
    spec = FORMATS.get(format)
    if spec is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, detail=f"unknown export format: {format}"
        )
    problem = _get_problem_or_404(db, user, display_id)
    data = collect_problem_data(db, problem)
    suffix = "" if format == "generic" else f"-{format}"
    return _zip_response(data, spec, f"{problem.display_id}{suffix}")
