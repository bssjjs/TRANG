"""新流程识别接口：上传、列表、详情、人工校对、常用字点选、导出与重新识别。"""

from __future__ import annotations

import mimetypes
from typing import Annotated, Any, Literal

from fastapi import APIRouter, File, Form, Query, Request, UploadFile
from fastapi.responses import FileResponse, Response

from odplatform.web import audit, recognition
from odplatform.web.deps import ReadyUser
from odplatform.web.errors import InvalidInputError
from odplatform.web.exporting import export_docx, export_txt
from odplatform.web.recognition import MAX_UPLOAD_BYTES
from odplatform.web.schemas import RecognitionUpdate

router = APIRouter(prefix="/api/recognitions", tags=["识别"])


@router.get("", summary="识别记录列表")
def list_recognitions_endpoint(
    _user: ReadyUser,
    q: str | None = None,
    status: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    """按标题/原始文件名搜索与状态筛选，按时间倒序分页。"""
    return recognition.list_recognitions(q=q, status=status, limit=limit, offset=offset)


@router.post("", status_code=201, summary="上传图片并执行质量检查与识别")
def create_recognition_endpoint(
    file: Annotated[UploadFile, File(description="盲文图片（JPG、PNG、BMP、WEBP，最大 20 MB）")],
    user: ReadyUser,
    request: Request,
    title: Annotated[str | None, Form()] = None,
) -> dict[str, Any]:
    """上传盲文图片，完成清晰度/倾斜/整页检查、凸点检测、网格拟合与拼音转写。"""
    if not file.filename:
        raise InvalidInputError("请选择要上传的图片文件", hint="用 multipart 的 file 字段上传图片")
    image_bytes = file.file.read(MAX_UPLOAD_BYTES + 1)
    created = recognition.create_recognition(
        image_bytes=image_bytes,
        filename=file.filename,
        user_id=int(user["id"]),
        title=title,
    )
    audit.log_event(
        action="recognition.create",
        user=user,
        request=request,
        target_type="recognition",
        target_id=created.get("id"),
        detail="上传盲文图片并执行凸点识别",
    )
    return created


@router.get("/{recognition_id}", summary="识别详情")
def get_recognition_endpoint(
    recognition_id: int,
    _user: ReadyUser,
) -> dict[str, Any]:
    """返回原图/标注图地址、质量报告、凸点与盲符格、拼音 token 和常用字候选。"""
    return recognition.get_recognition(recognition_id)


@router.patch("/{recognition_id}", summary="保存人工校对与常用字点选")
def update_recognition_endpoint(
    recognition_id: int,
    payload: RecognitionUpdate,
    user: ReadyUser,
    request: Request,
) -> dict[str, Any]:
    """保存人工修改的拼音/文本、人工点选的常用字，以及已校对标记。"""
    updated = recognition.update_recognition(
        recognition_id,
        payload.model_dump(exclude_unset=True),
        user_id=int(user["id"]),
    )
    audit.log_event(
        action="recognition.update",
        user=user,
        request=request,
        target_type="recognition",
        target_id=recognition_id,
        detail=f"保存人工校对：{'、'.join(sorted(payload.model_fields_set)) or '无字段'}",
    )
    return updated


@router.delete("/{recognition_id}", summary="删除识别记录")
def delete_recognition_endpoint(
    recognition_id: int,
    user: ReadyUser,
    request: Request,
) -> dict[str, Any]:
    """删除识别记录、原图与标注图；模型和参数不受影响。"""
    result = recognition.delete_recognition(recognition_id)
    audit.log_event(
        action="recognition.delete",
        user=user,
        request=request,
        target_type="recognition",
        target_id=recognition_id,
        detail="删除识别记录与图片文件",
    )
    return result


@router.post("/{recognition_id}/rerun", status_code=201, summary="重新识别")
def rerun_recognition_endpoint(
    recognition_id: int,
    user: ReadyUser,
    request: Request,
) -> dict[str, Any]:
    """复用原图并按当前系统参数重新识别，生成一条新记录。"""
    created = recognition.rerun_recognition(recognition_id, user_id=int(user["id"]))
    audit.log_event(
        action="recognition.rerun",
        user=user,
        request=request,
        target_type="recognition",
        target_id=created.get("id"),
        detail=f"基于识别记录 #{recognition_id} 重新识别",
    )
    return created


@router.get("/{recognition_id}/media/{kind}", summary="读取识别图片")
def recognition_media_endpoint(
    recognition_id: int,
    kind: str,
    _user: ReadyUser,
) -> FileResponse:
    """返回原图（original）、灰度纠偏预处理图（preprocessed）或标注图（annotated）。"""
    path = recognition.recognition_media_path(recognition_id, kind)
    media_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return FileResponse(path, media_type=media_type)


@router.get("/{recognition_id}/export/{fmt}", summary="导出 TXT、Word 或标注图")
def export_recognition_endpoint(
    recognition_id: int,
    fmt: Literal["txt", "docx", "annotation"],
    user: ReadyUser,
    request: Request,
) -> Response:
    """导出当前校对后的文本（UTF-8 TXT）、Word 文档或带凸点/漏点高亮的标注图。"""
    if fmt == "annotation":
        path = recognition.recognition_media_path(recognition_id, "annotated")
        return FileResponse(
            path, media_type="image/png", filename=f"recognition-{recognition_id}-annotated.png"
        )
    record = recognition.get_recognition(recognition_id)
    if fmt == "txt":
        content = export_txt(record)
        media_type = "text/plain; charset=utf-8"
        filename = f"recognition-{recognition_id}.txt"
    else:
        content = export_docx(record)
        media_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        filename = f"recognition-{recognition_id}.docx"
    audit.log_event(
        action="recognition.export",
        user=user,
        request=request,
        target_type="recognition",
        target_id=recognition_id,
        detail=f"导出识别结果：{fmt}",
    )
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
