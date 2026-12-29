"""管理员账号管理接口。"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter

from odplatform.web import users
from odplatform.web.deps import AdminUser
from odplatform.web.schemas import ResetPasswordRequest, UserCreate, UserUpdate

router = APIRouter(prefix="/api/users", tags=["账号管理"])


@router.get("", summary="账号列表")
def list_users(
    _admin: AdminUser,
    role: Literal["admin", "teacher"] | None = None,
    is_active: bool | None = None,
    q: str | None = None,
) -> dict[str, Any]:
    """管理员查看账号，可按角色、启停状态与关键字筛选。"""
    items = users.list_users(role=role, is_active=is_active, q=q)
    return {"items": items, "total": len(items)}


@router.post("", status_code=201, summary="创建教师或管理员账号")
def create_user(
    payload: UserCreate,
    admin: AdminUser,
) -> dict[str, Any]:
    """创建账号；未填写初始密码时自动生成，明文只在本次响应返回一次。"""
    created, initial_password = users.create_user(payload, actor_id=int(admin["id"]))
    return {"user": created, "initial_password": initial_password}


@router.get("/{user_id}", summary="账号详情")
def get_user(
    user_id: int,
    _admin: AdminUser,
) -> dict[str, Any]:
    """管理员读取单个账号资料。"""
    return {"user": users.get_user(user_id)}


@router.patch("/{user_id}", summary="修改账号资料、角色或启停状态")
def update_user(
    user_id: int,
    payload: UserUpdate,
    admin: AdminUser,
) -> dict[str, Any]:
    """管理员更新账号；角色或启停变化会使旧令牌失效。"""
    return {"user": users.update_user(user_id, payload, actor_id=int(admin["id"]))}


@router.post("/{user_id}/reset-password", summary="管理员重置账号密码")
def reset_password(
    user_id: int,
    admin: AdminUser,
    payload: ResetPasswordRequest | None = None,
) -> dict[str, Any]:
    """重置账号口令并强制下次登录改密；不传密码时自动生成。"""
    updated, initial_password = users.reset_password(
        user_id,
        payload.password if payload is not None else None,
        actor_id=int(admin["id"]),
    )
    return {"user": updated, "initial_password": initial_password}
