"""操作留痕：记录登录与关键写操作，供管理员追溯。

这是满足毕业设计需求的最小审计实现：只记录操作者、动作、对象和简短说明，
不保存口令、图片内容或教材正文；不拦截也不回滚业务操作。
"""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path
from typing import Any

from fastapi import Request

from odplatform.web import db
from odplatform.web.errors import InvalidInputError

logger = logging.getLogger(__name__)

_DETAIL_MAX = 500

_TABLE_SQL = (
    """
    CREATE TABLE IF NOT EXISTS operation_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        actor_id INTEGER,
        actor_username TEXT NOT NULL DEFAULT '',
        actor_role TEXT NOT NULL DEFAULT '',
        action TEXT NOT NULL,
        target_type TEXT NOT NULL DEFAULT '',
        target_id TEXT NOT NULL DEFAULT '',
        detail TEXT NOT NULL DEFAULT '',
        ip TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_operation_logs_created ON operation_logs(created_at)",
    "CREATE INDEX IF NOT EXISTS idx_operation_logs_action ON operation_logs(action)",
)


def ensure_table(connection: sqlite3.Connection) -> None:
    """按需建审计表；不进入 v1–v3 迁移，避免改动既有迁移编号约定。"""
    for statement in _TABLE_SQL:
        connection.execute(statement)


def client_ip(request: Request | None) -> str:
    """取直连客户端地址；不信任可伪造的转发头，内网部署够用。"""
    if request is None or request.client is None:
        return ""
    return str(request.client.host or "")[:64]


def record(
    connection: sqlite3.Connection,
    *,
    action: str,
    actor_id: int | None = None,
    actor_username: str = "",
    actor_role: str = "",
    target_type: str = "",
    target_id: Any = "",
    detail: str = "",
    ip: str = "",
) -> None:
    """在已有数据库连接上写入一条操作日志（不提交事务）。"""
    ensure_table(connection)
    connection.execute(
        """
        INSERT INTO operation_logs (
            actor_id, actor_username, actor_role, action,
            target_type, target_id, detail, ip, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            actor_id,
            actor_username[:100],
            actor_role[:20],
            action[:100],
            target_type[:50],
            "" if target_id is None else str(target_id)[:100],
            detail[:_DETAIL_MAX],
            ip[:64],
            db.utc_now(),
        ),
    )


def log_event(
    *,
    action: str,
    user: dict[str, Any] | None = None,
    request: Request | None = None,
    target_type: str = "",
    target_id: Any = "",
    detail: str = "",
    actor_id: int | None = None,
    actor_username: str = "",
    actor_role: str = "",
    db_path: Path | None = None,
) -> None:
    """独立事务记录一条操作日志；留痕失败只写服务端日志，不影响已完成的业务操作。"""
    if user is not None:
        actor_id = int(user["id"]) if actor_id is None else actor_id
        actor_username = actor_username or str(user.get("username", ""))
        actor_role = actor_role or str(user.get("role", ""))
    try:
        with db.db_session(db_path) as connection:
            record(
                connection,
                action=action,
                actor_id=actor_id,
                actor_username=actor_username,
                actor_role=actor_role,
                target_type=target_type,
                target_id=target_id,
                detail=detail,
                ip=client_ip(request),
            )
    except Exception:  # 审计失败不能影响主流程
        logger.exception("写入操作日志失败：action=%s target=%s", action, target_type)


def _row_public(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    return {
        "id": data["id"],
        "actor_id": data["actor_id"],
        "actor_username": data["actor_username"],
        "actor_role": data["actor_role"],
        "action": data["action"],
        "target_type": data["target_type"],
        "target_id": data["target_id"],
        "detail": data["detail"],
        "ip": data["ip"],
        "created_at": data["created_at"],
    }


def list_logs(
    *,
    action: str | None = None,
    actor: str | None = None,
    limit: int = 100,
    offset: int = 0,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """分页查询操作日志；``action`` 支持前缀匹配（如 ``student.``）。"""
    if limit < 1 or limit > 500:
        raise InvalidInputError("limit 必须在 1 到 500 之间")
    if offset < 0:
        raise InvalidInputError("offset 不能为负数")
    conditions: list[str] = []
    params: list[Any] = []
    cleaned_action = (action or "").strip()
    if cleaned_action:
        if cleaned_action.endswith("."):
            conditions.append("action LIKE ? ESCAPE '\\'")
            params.append(f"{cleaned_action.replace('%', '\\%').replace('_', '\\_')}%")
        else:
            conditions.append("action = ?")
            params.append(cleaned_action)
    cleaned_actor = (actor or "").strip()
    if cleaned_actor:
        conditions.append("actor_username LIKE ? ESCAPE '\\'")
        params.append(f"%{cleaned_actor.replace('%', '\\%').replace('_', '\\_')}%")
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    with db.db_session(db_path) as connection:
        ensure_table(connection)
        total = connection.execute(
            f"SELECT COUNT(*) AS total FROM operation_logs {where}", params
        ).fetchone()
        rows = connection.execute(
            f"SELECT * FROM operation_logs {where} ORDER BY id DESC LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ).fetchall()
    return {
        "items": [_row_public(row) for row in rows],
        "total": int(total["total"]) if total else 0,
        "limit": limit,
        "offset": offset,
    }
