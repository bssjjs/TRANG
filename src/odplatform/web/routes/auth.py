"""认证接口：登录、退出、当前用户与修改密码。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

from odplatform.web import audit, users
from odplatform.web.deps import CurrentUser
from odplatform.web.errors import WebError
from odplatform.web.schemas import ChangePasswordRequest, LoginRequest

router = APIRouter(prefix="/api/auth", tags=["认证"])


@router.post("/login", summary="使用用户名和密码登录")
def login(payload: LoginRequest, request: Request) -> dict[str, Any]:
    """校验账号口令并返回访问令牌；首次登录会提示必须修改初始密码。"""
    try:
        result = users.login(payload.username, payload.password)
    except WebError as exc:
        audit.log_event(
            action="auth.login_failed",
            request=request,
            actor_username=payload.username.strip()[:100],
            target_type="user",
            target_id=payload.username.strip()[:100],
            detail=f"登录失败：{exc.message}",
        )
        raise
    audit.log_event(
        action="auth.login",
        user=result["user"],
        request=request,
        target_type="user",
        target_id=result["user"]["id"],
        detail="登录成功",
    )
    return result


@router.post("/logout", summary="退出当前登录")
def logout(user: CurrentUser, request: Request) -> dict[str, Any]:
    """使当前账号已签发的访问令牌全部失效。"""
    users.logout(int(user["id"]))
    audit.log_event(
        action="auth.logout",
        user=user,
        request=request,
        target_type="user",
        target_id=user["id"],
        detail="退出登录",
    )
    return {"logged_out": True}


@router.get("/me", summary="获取当前登录用户")
def me(user: CurrentUser) -> dict[str, Any]:
    """返回当前用户资料与是否仍需修改初始密码。"""
    return {"user": user}


@router.post("/change-password", summary="修改当前账号密码")
def change_password(
    payload: ChangePasswordRequest,
    user: CurrentUser,
    request: Request,
) -> dict[str, Any]:
    """修改口令并使旧令牌失效，返回新的访问令牌。"""
    result = users.change_password(int(user["id"]), payload.old_password, payload.new_password)
    audit.log_event(
        action="auth.change_password",
        user=result["user"],
        request=request,
        target_type="user",
        target_id=user["id"],
        detail="修改本人密码",
    )
    return result
