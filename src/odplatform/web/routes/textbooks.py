"""盲文教材、收藏与参考表接口。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from odplatform.web import textbooks
from odplatform.web.deps import AdminUser, ReadyUser
from odplatform.web.errors import ForbiddenError
from odplatform.web.schemas import TextbookCreate, TextbookUpdate

router = APIRouter(prefix="/api/textbooks", tags=["教材"])


@router.get("/reference", summary="盲文参考表")
def list_reference(
    _user: ReadyUser,
    category: str | None = None,
    q: str | None = None,
) -> dict[str, Any]:
    """查询声母、韵母、声调与标点等参考条目。"""
    items = textbooks.list_reference(category=category, q=q)
    return {"items": items, "total": len(items)}


@router.get("", summary="教材列表与检索")
def list_textbooks(
    user: ReadyUser,
    q: str | None = None,
    favorite_only: bool = False,
    include_inactive: bool = False,
) -> dict[str, Any]:
    """浏览启用的教材；管理员可加 include_inactive=true 查看停用教材。"""
    if include_inactive and user.get("role") != "admin":
        raise ForbiddenError("只有管理员可以查看停用教材")
    items = textbooks.list_textbooks(
        user_id=int(user["id"]),
        q=q,
        favorite_only=favorite_only,
        include_inactive=include_inactive,
    )
    return {"items": items, "total": len(items)}


@router.post("", status_code=201, summary="新增教材")
def create_textbook(
    payload: TextbookCreate,
    admin: AdminUser,
) -> dict[str, Any]:
    """管理员新增教材或示例课文。"""
    return textbooks.create_textbook(payload, actor_id=int(admin["id"]))


@router.get("/{textbook_id}", summary="教材详情")
def get_textbook(
    textbook_id: int,
    user: ReadyUser,
) -> dict[str, Any]:
    """返回教材正文、收藏状态与创建信息。"""
    return textbooks.get_textbook(textbook_id, user_id=int(user["id"]))


@router.patch("/{textbook_id}", summary="修改教材")
def update_textbook(
    textbook_id: int,
    payload: TextbookUpdate,
    admin: AdminUser,
) -> dict[str, Any]:
    """管理员只更新请求里给出的字段。"""
    return textbooks.update_textbook(textbook_id, payload, user_id=int(admin["id"]))


@router.delete("/{textbook_id}", summary="删除教材")
def delete_textbook(
    textbook_id: int,
    _admin: AdminUser,
) -> dict[str, Any]:
    """管理员删除教材；历史识别记录保留，但不再关联该教材。"""
    textbooks.delete_textbook(textbook_id)
    return {"deleted": True, "id": textbook_id}


@router.post("/{textbook_id}/favorite", summary="收藏教材")
def favorite_textbook(
    textbook_id: int,
    user: ReadyUser,
) -> dict[str, Any]:
    """收藏教材；重复收藏是幂等的。"""
    return textbooks.set_favorite(textbook_id, int(user["id"]), True)


@router.delete("/{textbook_id}/favorite", summary="取消收藏教材")
def unfavorite_textbook(
    textbook_id: int,
    user: ReadyUser,
) -> dict[str, Any]:
    """取消收藏；未收藏时同样返回成功。"""
    return textbooks.set_favorite(textbook_id, int(user["id"]), False)
