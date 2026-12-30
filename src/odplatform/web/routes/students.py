"""学生基础数据接口。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query, Request

from odplatform.web import assignments, audit
from odplatform.web.deps import AdminUser, ReadyUser
from odplatform.web.schemas import StudentCreate, StudentUpdate

router = APIRouter(prefix="/api/students", tags=["学生"])


@router.get("", summary="学生列表与检索")
def list_students(
    _user: ReadyUser,
    q: str | None = None,
    class_name: str | None = None,
    created_from: str | None = None,
    created_to: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    """按姓名、学号、班级或备注搜索学生，并可按建档日期区间筛选，分页返回。"""
    return assignments.list_students(
        q=q,
        class_name=class_name,
        created_from=created_from,
        created_to=created_to,
        limit=limit,
        offset=offset,
    )


@router.post("", status_code=201, summary="新增学生")
def create_student(
    payload: StudentCreate,
    user: AdminUser,
    request: Request,
) -> dict[str, Any]:
    """新增学生；同一班级内姓名不可重复。"""
    created = assignments.create_student(payload.model_dump(), actor_id=int(user["id"]))
    audit.log_event(
        action="student.create",
        user=user,
        request=request,
        target_type="student",
        target_id=created["id"],
        detail=f"新增学生 {created['name']}",
    )
    return created


@router.get("/{student_id}", summary="学生详情")
def get_student(
    student_id: int,
    _user: ReadyUser,
) -> dict[str, Any]:
    """返回单个学生资料。"""
    return assignments.get_student(student_id)


@router.patch("/{student_id}", summary="修改学生资料")
def update_student(
    student_id: int,
    payload: StudentUpdate,
    user: AdminUser,
    request: Request,
) -> dict[str, Any]:
    """只更新请求里给出的字段。"""
    updated = assignments.update_student(
        student_id,
        payload.model_dump(exclude_unset=True),
        actor_id=int(user["id"]),
    )
    audit.log_event(
        action="student.update",
        user=user,
        request=request,
        target_type="student",
        target_id=student_id,
        detail=f"修改学生 {updated['name']}：{'、'.join(sorted(payload.model_fields_set)) or '无字段'}",
    )
    return updated


@router.delete("/{student_id}", summary="删除没有作业与识别记录的学生")
def delete_student(
    student_id: int,
    admin: AdminUser,
    request: Request,
) -> dict[str, Any]:
    """删除学生；存在作业或识别记录时拒绝删除并提示先处理引用。"""
    result = assignments.delete_student(student_id)
    audit.log_event(
        action="student.delete",
        user=admin,
        request=request,
        target_type="student",
        target_id=student_id,
        detail="删除学生档案",
    )
    return result
