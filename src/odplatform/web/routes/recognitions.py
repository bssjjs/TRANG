"""识别记录接口：上传识别、查询、详情、人工校对、重新识别与图片读取。"""

from __future__ import annotations

import mimetypes
from typing import Annotated, Any

from fastapi import APIRouter, File, Form, Query, Request, UploadFile
from fastapi.responses import FileResponse

from odplatform.web import audit, recognition
from odplatform.web.deps import ReadyUser
from odplatform.web.errors import InvalidInputError
from odplatform.web.recognition import MAX_UPLOAD_BYTES
from odplatform.web.schemas import RecognitionRerun, RecognitionUpdate

router = APIRouter(prefix="/api/recognitions", tags=["识别"])


@router.get("", summary="识别记录列表")
def list_recognitions_endpoint(
    _user: ReadyUser,
    q: str | None = None,
    student_id: int | None = None,
    status: str | None = None,
    review_status: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    """按标题、学生、识别状态与校对状态筛选识别记录。"""
    return recognition.list_recognitions(
        q=q,
        student_id=student_id,
        status=status,
        review_status=review_status,
        limit=limit,
        offset=offset,
    )


@router.post("", status_code=201, summary="上传图片并执行识别")
def create_recognition_endpoint(
    file: Annotated[UploadFile, File(description="盲文图片（JPG、PNG、BMP、WEBP，最大 20 MB）")],
    user: ReadyUser,
    request: Request,
    title: Annotated[str | None, Form()] = None,
    student_id: Annotated[int | None, Form()] = None,
    threshold: Annotated[float | None, Form()] = None,
    use_textbook: Annotated[bool, Form()] = True,
    textbook_id: Annotated[int | None, Form()] = None,
) -> dict[str, Any]:
    """上传图片，执行质量预检、识别、转写与自动校对，返回完整记录。"""
    if not file.filename:
        raise InvalidInputError("请选择要上传的图片文件", hint="用 multipart 的 file 字段上传图片")
    image_bytes = file.file.read(MAX_UPLOAD_BYTES + 1)
    created = recognition.create_recognition(
        image_bytes=image_bytes,
        filename=file.filename,
        created_by=int(user["id"]),
        title=title,
        student_id=student_id,
        threshold=threshold,
        use_textbook=use_textbook,
        textbook_id=textbook_id,
    )
    audit.log_event(
        action="recognition.create",
        user=user,
        request=request,
        target_type="recognition",
        target_id=created.get("id"),
        detail="上传盲文图片并执行识别",
    )
    return created


@router.get("/{recognition_id}", summary="识别详情")
def get_recognition_endpoint(
    recognition_id: int,
    _user: ReadyUser,
) -> dict[str, Any]:
    """返回完整转写结果、质量报告、图片地址与运行引用。"""
    return recognition.get_recognition(recognition_id)


@router.patch("/{recognition_id}", summary="保存人工校对")
def update_recognition_endpoint(
    recognition_id: int,
    payload: RecognitionUpdate,
    user: ReadyUser,
    request: Request,
) -> dict[str, Any]:
    """保存修改后的行文本、备注或“已校对”标记，并生成 reviewed 运行。"""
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


@router.post("/{recognition_id}/rerun", status_code=201, summary="重新识别")
def rerun_recognition_endpoint(
    recognition_id: int,
    user: ReadyUser,
    request: Request,
    payload: RecognitionRerun | None = None,
) -> dict[str, Any]:
    """用同一张原图和新的阈值、教材设置重新识别，生成一条新记录。"""
    data = payload.model_dump(exclude_unset=True) if payload is not None else {}
    created = recognition.rerun_recognition(
        recognition_id,
        user_id=int(user["id"]),
        threshold=data.get("threshold"),
        use_textbook=data.get("use_textbook"),
        textbook_id=data.get("textbook_id"),
    )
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
    """返回原图、标注图、增强图或二值图。"""
    path = recognition.recognition_media_path(recognition_id, kind)
    media_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return FileResponse(path, media_type=media_type)
