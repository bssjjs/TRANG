"""导出记录查询与文件下载接口。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from fastapi.responses import FileResponse

from odplatform.web import exporting
from odplatform.web.deps import ReadyUser

router = APIRouter(prefix="/api/exports", tags=["导出"])


@router.get("/{export_id}", summary="导出记录详情")
def get_export_endpoint(
    export_id: int,
    _user: ReadyUser,
) -> dict[str, Any]:
    """返回导出记录与各文件下载地址。"""
    return exporting.get_export(export_id)


@router.get("/{export_id}/files/{fmt}", summary="下载导出文件")
def download_export_endpoint(
    export_id: int,
    fmt: str,
    _user: ReadyUser,
) -> FileResponse:
    """下载指定格式的导出文件（txt、docx 或 images）。"""
    path, filename, media_type = exporting.get_export_file(export_id, fmt)
    return FileResponse(path, filename=filename, media_type=media_type)
