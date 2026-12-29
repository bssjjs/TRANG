"""学生基础数据接口。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query

from odplatform.web import assignments
from odplatform.web.deps import AdminUser, ReadyUser
from odplatform.web.schemas import StudentCreate, StudentUpdate

router = APIRouter(prefix="/api/students", tags=["学生"])


@router.get("", summary="学生列表与检索")
def list_students(
    _user: ReadyUser,
    q: str | None = None,
    class_name: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    """按姓名、学号、班级或备注搜索学生，分页返回。"""
    return assignments.list_students(q=q, class_name=class_name, limit=limit, offset=offset)


@router.post("", status_code=201, summary="新增学生")
def create_student(
    payload: StudentCreate,
    user: AdminUser,
) -> dict[str, Any]:
    """新增学生；同一班级内姓名不可重复。"""
    return assignments.create_student(payload.model_dump(), actor_id=int(user["id"]))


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
) -> dict[str, Any]:
    """只更新请求里给出的字段。"""
    return assignments.update_student(
        student_id,
        payload.model_dump(exclude_unset=True),
        actor_id=int(user["id"]),
    )


@router.delete("/{student_id}", summary="删除没有作业记录的学生")
def delete_student(
    student_id: int,
    _admin: AdminUser,
) -> dict[str, Any]:
    """删除学生；已有作业记录时拒绝删除并提示先处理作业。"""
    return assignments.delete_student(student_id)
