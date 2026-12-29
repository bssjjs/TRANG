"""FastAPI 路由共用的登录与权限依赖。"""

from typing import Annotated, Any

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from odplatform.web import users
from odplatform.web.errors import (
    AuthenticationError,
    ForbiddenError,
    PasswordChangeRequiredError,
)

bearer_scheme = HTTPBearer(
    auto_error=False,
    description="登录接口返回的访问令牌，格式为 Authorization: Bearer <token>",
)


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> dict[str, Any]:
    """解析 Bearer 令牌并返回当前用户；未登录或令牌失效时抛 401。"""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AuthenticationError(
            "请先登录", hint="登录后把访问令牌放到 Authorization: Bearer 请求头"
        )
    return users.get_user_from_token(credentials.credentials)


def get_ready_user(
    user: Annotated[dict[str, Any], Depends(get_current_user)],
) -> dict[str, Any]:
    """要求账号已经修改初始口令，否则要求先完成改密。"""
    if user.get("must_change_password"):
        raise PasswordChangeRequiredError(
            "请先修改初始密码",
            hint="调用 POST /api/auth/change-password 修改初始密码后再继续",
        )
    return user


def require_admin(
    user: Annotated[dict[str, Any], Depends(get_ready_user)],
) -> dict[str, Any]:
    """要求管理员角色。"""
    if user.get("role") != "admin":
        raise ForbiddenError("需要管理员权限", hint="请使用管理员账号执行该操作")
    return user


CurrentUser = Annotated[dict[str, Any], Depends(get_current_user)]
ReadyUser = Annotated[dict[str, Any], Depends(get_ready_user)]
AdminUser = Annotated[dict[str, Any], Depends(require_admin)]
