"""账号、登录、改密与管理员账号管理。

所有业务查询都通过这里取当前用户；账号只停用不删除，以保留历史记录的创建人。
"""

import sqlite3
from pathlib import Path
from typing import Any

from odplatform.web import db, security
from odplatform.web.errors import (
    AuthenticationError,
    ConflictError,
    ForbiddenError,
    InvalidInputError,
    NotFoundError,
)
from odplatform.web.schemas import UserCreate, UserUpdate


def user_public(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    """把用户记录转成可返回给前端的安全字段（不含口令哈希）。"""
    data = dict(row)
    return {
        "id": data["id"],
        "username": data["username"],
        "display_name": data["display_name"],
        "role": data["role"],
        "is_active": bool(data["is_active"]),
        "must_change_password": bool(data["must_change_password"]),
        "created_at": data["created_at"],
        "updated_at": data["updated_at"],
        "last_login_at": data.get("last_login_at"),
    }


def _login_payload(user: dict[str, Any], token: str) -> dict[str, Any]:
    """组装登录/改密成功后的响应体。"""
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_in": security.TOKEN_TTL_SECONDS,
        "user": user_public(user),
    }


def _read_secret(connection: sqlite3.Connection) -> str:
    return db.get_token_secret(connection)


def _clean_display_name(value: str) -> str:
    """去除显示姓名首尾空白并校验非空，避免纯空格被存成空姓名。"""
    cleaned = value.strip()
    if not cleaned:
        raise InvalidInputError("姓名不能为空", hint="请填写非空的显示姓名")
    return cleaned


def login(username: str, password: str, *, db_path: Path | None = None) -> dict[str, Any]:
    """校验用户名与口令，更新最近登录时间并签发令牌。"""
    clean_username = username.strip()
    with db.db_session(db_path) as connection:
        row = connection.execute(
            "SELECT * FROM users WHERE username = ? COLLATE NOCASE", (clean_username,)
        ).fetchone()
        if row is None or not security.verify_password(password, row["password_hash"]):
            raise AuthenticationError("用户名或密码错误", hint="请检查用户名和密码后重试")
        if not row["is_active"]:
            raise ForbiddenError("账号已停用", hint="请联系管理员启用账号")
        now = db.utc_now()
        connection.execute(
            "UPDATE users SET last_login_at = ?, updated_at = ? WHERE id = ?",
            (now, now, row["id"]),
        )
        connection.commit()
        user = dict(row)
        user["last_login_at"] = now
        user["updated_at"] = now
        token = security.create_access_token(
            int(row["id"]), int(row["token_version"]), _read_secret(connection)
        )
    return _login_payload(user, token)


def get_user_from_token(token: str, *, db_path: Path | None = None) -> dict[str, Any]:
    """解析访问令牌并确认账号仍启用、令牌版本未失效。"""
    with db.db_session(db_path) as connection:
        payload = security.decode_access_token(token, _read_secret(connection))
        try:
            user_id = int(payload["sub"])
        except (TypeError, ValueError) as exc:
            raise AuthenticationError("登录令牌无效", hint="请重新登录") from exc
        row = connection.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if row is None:
            raise AuthenticationError("账号不存在", hint="请重新登录")
        if not row["is_active"]:
            raise ForbiddenError("账号已停用", hint="请联系管理员启用账号")
        if int(payload["ver"]) != int(row["token_version"]):
            raise AuthenticationError("登录状态已失效", hint="密码可能已修改，请重新登录")
    return user_public(row)


def change_password(
    user_id: int,
    old_password: str,
    new_password: str,
    *,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """修改当前用户密码，并返回新令牌（旧令牌立即失效）。"""
    security.validate_password(new_password)
    with db.db_session(db_path) as connection:
        row = connection.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if row is None:
            raise AuthenticationError("账号不存在", hint="请重新登录")
        if not security.verify_password(old_password, row["password_hash"]):
            raise InvalidInputError("原密码不正确", hint="请重新输入原密码")
        if security.verify_password(new_password, row["password_hash"]):
            raise InvalidInputError("新密码不能与原密码相同", hint="请换一个不同的新密码")
        now = db.utc_now()
        connection.execute(
            "UPDATE users SET password_hash = ?, must_change_password = 0, "
            "token_version = token_version + 1, updated_at = ? WHERE id = ?",
            (security.hash_password(new_password), now, user_id),
        )
        connection.commit()
        updated = connection.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        user = dict(updated)
        token = security.create_access_token(
            int(user["id"]), int(user["token_version"]), _read_secret(connection)
        )
    return _login_payload(user, token)


def logout(user_id: int, *, db_path: Path | None = None) -> None:
    """退出登录：递增令牌版本，使该账号已签发的全部令牌失效。"""
    with db.db_session(db_path) as connection:
        connection.execute(
            "UPDATE users SET token_version = token_version + 1, updated_at = ? WHERE id = ?",
            (db.utc_now(), user_id),
        )


def get_user(user_id: int, *, db_path: Path | None = None) -> dict[str, Any]:
    """按编号读取用户；不存在时抛 NotFoundError。"""
    with db.db_session(db_path) as connection:
        row = connection.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if row is None:
        raise NotFoundError("用户不存在")
    return user_public(row)


def list_users(
    *,
    role: str | None = None,
    is_active: bool | None = None,
    q: str | None = None,
    db_path: Path | None = None,
) -> list[dict[str, Any]]:
    """列出账号，可按角色、启停状态和关键字过滤。"""
    sql = "SELECT * FROM users WHERE 1 = 1"
    params: list[Any] = []
    if role:
        sql += " AND role = ?"
        params.append(role)
    if is_active is not None:
        sql += " AND is_active = ?"
        params.append(1 if is_active else 0)
    if q and q.strip():
        sql += " AND (username LIKE ? OR display_name LIKE ?)"
        like = f"%{q.strip()}%"
        params.extend([like, like])
    sql += " ORDER BY id"
    with db.db_session(db_path) as connection:
        rows = connection.execute(sql, params).fetchall()
    return [user_public(row) for row in rows]


def create_user(
    payload: UserCreate, *, actor_id: int, db_path: Path | None = None
) -> tuple[dict[str, Any], str]:
    """管理员创建账号，返回账号资料与首次初始口令（只在这里返回一次）。"""
    raw_password = payload.password or security.generate_password()
    security.validate_password(raw_password)
    display_name = _clean_display_name(payload.display_name)
    now = db.utc_now()
    with db.db_session(db_path) as connection:
        try:
            cursor = connection.execute(
                "INSERT INTO users(username, password_hash, display_name, role, is_active, "
                "must_change_password, token_version, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, 1, 1, 1, ?, ?)",
                (
                    payload.username.strip(),
                    security.hash_password(raw_password),
                    display_name,
                    payload.role,
                    now,
                    now,
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise ConflictError(
                f"用户名已存在：{payload.username}",
                hint="换一个用户名；用户名不区分大小写",
            ) from exc
        row = connection.execute("SELECT * FROM users WHERE id = ?", (cursor.lastrowid,)).fetchone()
    return user_public(row), raw_password


def update_user(
    target_id: int,
    payload: UserUpdate,
    *,
    actor_id: int,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """修改账号资料、角色或启停状态，并保护最后一个启用中的管理员。"""
    fields = payload.model_fields_set
    with db.db_session(db_path) as connection:
        row = connection.execute("SELECT * FROM users WHERE id = ?", (target_id,)).fetchone()
        if row is None:
            raise NotFoundError("用户不存在")
        target = dict(row)
        if target_id == actor_id and payload.is_active is False:
            raise ConflictError("不能停用当前登录的账号", hint="请让另一位管理员操作")

        new_role = target["role"]
        if "role" in fields and payload.role is not None:
            new_role = payload.role
        new_active = bool(target["is_active"])
        if "is_active" in fields and payload.is_active is not None:
            new_active = payload.is_active
        new_display = target["display_name"]
        if "display_name" in fields and payload.display_name is not None:
            new_display = _clean_display_name(payload.display_name)

        removing_admin = (
            target["role"] == "admin"
            and bool(target["is_active"])
            and (new_role != "admin" or not new_active)
        )
        if removing_admin:
            other_admins = connection.execute(
                "SELECT COUNT(*) AS count FROM users WHERE role = 'admin' AND is_active = 1 "
                "AND id != ?",
                (target_id,),
            ).fetchone()["count"]
            if int(other_admins) == 0:
                raise ConflictError(
                    "系统必须保留至少一个启用中的管理员",
                    hint="请先创建或启用另一位管理员，再调整该账号",
                )

        invalidate_tokens = new_role != target["role"] or new_active != bool(target["is_active"])
        now = db.utc_now()
        connection.execute(
            "UPDATE users SET display_name = ?, role = ?, is_active = ?, "
            "token_version = token_version + ?, updated_at = ? WHERE id = ?",
            (
                new_display,
                new_role,
                1 if new_active else 0,
                1 if invalidate_tokens else 0,
                now,
                target_id,
            ),
        )
        updated = connection.execute("SELECT * FROM users WHERE id = ?", (target_id,)).fetchone()
    return user_public(updated)


def reset_password(
    target_id: int,
    password: str | None = None,
    *,
    actor_id: int,
    db_path: Path | None = None,
) -> tuple[dict[str, Any], str]:
    """管理员重置账号密码；账号下次登录必须改密，旧令牌全部失效。"""
    del actor_id  # 记录操作人由调用方负责审计；这里只改目标账号
    raw_password = password or security.generate_password()
    security.validate_password(raw_password)
    with db.db_session(db_path) as connection:
        row = connection.execute("SELECT * FROM users WHERE id = ?", (target_id,)).fetchone()
        if row is None:
            raise NotFoundError("用户不存在")
        connection.execute(
            "UPDATE users SET password_hash = ?, must_change_password = 1, "
            "token_version = token_version + 1, updated_at = ? WHERE id = ?",
            (security.hash_password(raw_password), db.utc_now(), target_id),
        )
        updated = connection.execute("SELECT * FROM users WHERE id = ?", (target_id,)).fetchone()
    return user_public(updated), raw_password
