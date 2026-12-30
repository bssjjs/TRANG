"""作业、批改、错点记录与作业导出接口。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query, Request

from odplatform.web import assignments, audit, exporting
from odplatform.web.deps import ReadyUser
from odplatform.web.schemas import (
    AssignmentCreate,
    AssignmentExportRequest,
    AssignmentUpdate,
    GradingErrorCreate,
    GradingErrorUpdate,
    GradingUpdate,
)

router = APIRouter(prefix="/api/assignments", tags=["作业与批改"])


@router.get("", summary="作业列表")
def list_assignments_endpoint(
    _user: ReadyUser,
    q: str | None = None,
    student_id: int | None = None,
    grading_status: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    """按标题、学生、班级、批改状态与布置日期区间筛选作业，分页返回。"""
    return assignments.list_assignments(
        q=q,
        student_id=student_id,
        grading_status=grading_status,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
        offset=offset,
    )


@router.get("/meta/errors", summary="错点类型与批改选项")
def error_meta_endpoint(
    _user: ReadyUser,
) -> dict[str, Any]:
    """返回系统判错与人工判错的错点类型分组、批改等级与状态选项。"""
    return assignments.error_meta()


@router.get("/{assignment_id}", summary="作业详情")
def get_assignment_endpoint(
    assignment_id: int,
    _user: ReadyUser,
) -> dict[str, Any]:
    """返回作业资料、关联识别页、批改记录与错点列表。"""
    return assignments.get_assignment(assignment_id)


@router.post("", status_code=201, summary="创建作业")
def create_assignment_endpoint(
    payload: AssignmentCreate,
    user: ReadyUser,
    request: Request,
) -> dict[str, Any]:
    """把一名学生的识别页组成作业。"""
    created = assignments.create_assignment(payload.model_dump(), actor_id=int(user["id"]))
    audit.log_event(
        action="assignment.create",
        user=user,
        request=request,
        target_type="assignment",
        target_id=created.get("id"),
        detail=f"创建作业 {payload.title}",
    )
    return created


@router.patch("/{assignment_id}", summary="修改作业")
def update_assignment_endpoint(
    assignment_id: int,
    payload: AssignmentUpdate,
    user: ReadyUser,
    request: Request,
) -> dict[str, Any]:
    """修改标题、学生、日期、备注或页面组成；只更新传入字段。"""
    updated = assignments.update_assignment(
        assignment_id,
        payload.model_dump(exclude_unset=True),
        actor_id=int(user["id"]),
    )
    audit.log_event(
        action="assignment.update",
        user=user,
        request=request,
        target_type="assignment",
        target_id=assignment_id,
        detail=f"修改作业：{'、'.join(sorted(payload.model_fields_set)) or '无字段'}",
    )
    return updated


@router.delete("/{assignment_id}", summary="删除作业")
def delete_assignment_endpoint(
    assignment_id: int,
    user: ReadyUser,
    request: Request,
) -> dict[str, Any]:
    """删除作业及其批改、错点；识别记录保留。"""
    result = assignments.delete_assignment(assignment_id)
    audit.log_event(
        action="assignment.delete",
        user=user,
        request=request,
        target_type="assignment",
        target_id=assignment_id,
        detail="删除作业及其批改、错点记录",
    )
    return result


@router.patch("/{assignment_id}/grading", summary="更新批改")
def update_grading_endpoint(
    assignment_id: int,
    payload: GradingUpdate,
    user: ReadyUser,
    request: Request,
) -> dict[str, Any]:
    """保存批改等级、分数、评语与批改状态。"""
    updated = assignments.update_grading(
        assignment_id,
        payload.model_dump(exclude_unset=True),
        actor_id=int(user["id"]),
    )
    audit.log_event(
        action="assignment.grading_update",
        user=user,
        request=request,
        target_type="assignment",
        target_id=assignment_id,
        detail=f"更新批改：{'、'.join(sorted(payload.model_fields_set)) or '无字段'}",
    )
    return updated


@router.post("/{assignment_id}/errors", status_code=201, summary="新增错点")
def create_grading_error_endpoint(
    assignment_id: int,
    payload: GradingErrorCreate,
    user: ReadyUser,
    request: Request,
) -> dict[str, Any]:
    """新增一条系统判错或人工判错记录。"""
    created = assignments.create_grading_error(
        assignment_id,
        payload.model_dump(exclude_unset=True),
        actor_id=int(user["id"]),
    )
    audit.log_event(
        action="grading_error.create",
        user=user,
        request=request,
        target_type="grading_error",
        target_id=created.get("id"),
        detail=f"作业 #{assignment_id} 新增错点：{payload.error_type}",
    )
    return created


@router.patch("/{assignment_id}/errors/{error_id}", summary="修改错点")
def update_grading_error_endpoint(
    assignment_id: int,
    error_id: int,
    payload: GradingErrorUpdate,
    user: ReadyUser,
    request: Request,
) -> dict[str, Any]:
    """修改错点类型、位置、正确内容、实际内容或说明。"""
    updated = assignments.update_grading_error(
        assignment_id,
        error_id,
        payload.model_dump(exclude_unset=True),
        actor_id=int(user["id"]),
    )
    audit.log_event(
        action="grading_error.update",
        user=user,
        request=request,
        target_type="grading_error",
        target_id=error_id,
        detail=f"修改作业 #{assignment_id} 的错点",
    )
    return updated


@router.delete("/{assignment_id}/errors/{error_id}", summary="删除错点")
def delete_grading_error_endpoint(
    assignment_id: int,
    error_id: int,
    user: ReadyUser,
    request: Request,
) -> dict[str, Any]:
    """删除当前作业下的一条错点记录。"""
    result = assignments.delete_grading_error(assignment_id, error_id)
    audit.log_event(
        action="grading_error.delete",
        user=user,
        request=request,
        target_type="grading_error",
        target_id=error_id,
        detail=f"删除作业 #{assignment_id} 的错点",
    )
    return result


@router.post("/{assignment_id}/export", status_code=201, summary="导出作业")
def export_assignment_endpoint(
    assignment_id: int,
    user: ReadyUser,
    request: Request,
    payload: AssignmentExportRequest | None = None,
) -> dict[str, Any]:
    """导出 TXT、Word 与标注图 ZIP，返回导出编号和下载地址。"""
    formats = payload.formats if payload is not None else None
    created = exporting.export_assignment(assignment_id, formats=formats, actor_id=int(user["id"]))
    audit.log_event(
        action="assignment.export",
        user=user,
        request=request,
        target_type="export",
        target_id=created.get("id"),
        detail=f"导出作业 #{assignment_id}",
    )
    return created
