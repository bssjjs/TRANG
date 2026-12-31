"""Web 业务数据库：SQLite 连接、表结构、默认设置与首次初始化。

新选题只保留账号、系统设置、识别记录、操作日志与人工校对结果；
旧版的教材、学生、作业与统计表在升级到第 4 版时删除。
"""

from __future__ import annotations

import logging
import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from odplatform.common import paths
from odplatform.common.errors import ConfigError
from odplatform.web.security import generate_secret, hash_password

logger = logging.getLogger(__name__)

DEFAULT_ADMIN_USERNAME = "admin"
DEFAULT_ADMIN_PASSWORD = "Admin@12345"
SCHEMA_VERSION = 4

DEFAULT_SETTINGS: dict[str, str] = {
    "conf_threshold": "0.25",
    "iou_threshold": "0.30",
    "max_detections": "2000",
    "row_pitch": "0",
    "col_pitch": "0",
}
"""新系统默认设置；``row_pitch`` / ``col_pitch`` 为 0 表示自动估计。"""

_LEGACY_SETTING_KEYS = (
    "recognition_threshold",
    "auto_decode",
    "auto_correction",
    "textbooks_seeded",
    "examples_seeded",
)


def utc_now() -> str:
    """返回秒级精度的 UTC ISO 时间戳（以 Z 结尾）。"""
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def database_path() -> Path:
    """Web 数据库文件路径：``<工作区>/var/api/app.db``。"""
    return paths.var_dir() / "api" / "app.db"


def var_api_dir() -> Path:
    """Web 业务文件根目录：``<工作区>/var/api``。"""
    return paths.var_dir() / "api"


def connect_database(path: Path | None = None) -> sqlite3.Connection:
    """打开 SQLite 连接，启用外键约束与按列名访问。"""
    target = Path(path) if path is not None else database_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(target, timeout=30.0)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 30000")
    return connection


@contextmanager
def db_session(path: Path | None = None) -> Iterator[sqlite3.Connection]:
    """提供一个自动提交/回滚并在结束时关闭的连接。"""
    connection = connect_database(path)
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


@dataclass(frozen=True)
class InitResult:
    """首次初始化结果；``admin_created`` 为 True 时包含初始管理员口令。"""

    database_path: Path
    admin_created: bool
    admin_username: str
    admin_password: str | None


_SCHEMA_V4 = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    display_name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin', 'teacher')),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    must_change_password INTEGER NOT NULL DEFAULT 1 CHECK (must_change_password IN (0, 1)),
    token_version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    last_login_at TEXT
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS recognitions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    title TEXT NOT NULL,
    original_filename TEXT NOT NULL,
    image_path TEXT NOT NULL,
    annotated_path TEXT,
    status TEXT NOT NULL DEFAULT 'processing'
        CHECK (status IN ('processing', 'completed', 'failed')),
    dot_count INTEGER NOT NULL DEFAULT 0,
    cell_count INTEGER NOT NULL DEFAULT 0,
    line_count INTEGER NOT NULL DEFAULT 0,
    suspected_count INTEGER NOT NULL DEFAULT 0,
    warning_count INTEGER NOT NULL DEFAULT 0,
    pinyin TEXT NOT NULL DEFAULT '',
    text TEXT NOT NULL DEFAULT '',
    result_json TEXT,
    quality_json TEXT,
    error_message TEXT,
    conf_threshold REAL,
    iou_threshold REAL,
    max_detections INTEGER,
    row_pitch REAL,
    col_pitch REAL,
    proofread INTEGER NOT NULL DEFAULT 0 CHECK (proofread IN (0, 1)),
    proofread_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_recognitions_status ON recognitions(status);
CREATE INDEX IF NOT EXISTS idx_recognitions_created ON recognitions(created_at);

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
);

CREATE INDEX IF NOT EXISTS idx_operation_logs_created ON operation_logs(created_at);
CREATE INDEX IF NOT EXISTS idx_operation_logs_action ON operation_logs(action);
"""

_LEGACY_TABLES = (
    "exports",
    "grading_errors",
    "gradings",
    "assignment_pages",
    "assignments",
    "proofread_logs",
    "textbook_favorites",
    "textbooks",
    "braille_reference",
    "students",
    "recognitions",
    "operation_logs",
)


def _drop_legacy_tables(connection: sqlite3.Connection) -> None:
    """删除旧版教材/学生/作业/统计/旧识别表；保留 users、settings 与 operation_logs。"""
    for table in _LEGACY_TABLES:
        connection.execute(f"DROP TABLE IF EXISTS {table}")


def _apply_migrations(connection: sqlite3.Connection) -> None:
    """按版本号执行迁移；第 4 版切换到新选题的盲文凸点识别结构。"""
    connection.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        "version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    applied = {
        int(row["version"]) for row in connection.execute("SELECT version FROM schema_migrations")
    }
    if SCHEMA_VERSION not in applied:
        existing = {
            str(row["name"])
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        business_tables = existing - {"schema_migrations", "sqlite_sequence"}
        if business_tables and "users" not in existing:
            # 非本项目的旧数据库不应被自动覆盖。
            raise ConfigError(
                "数据库结构与当前项目不兼容",
                hint="请备份后删除 var/api/app.db 再重新启动",
            )
        if "users" not in existing:
            _drop_legacy_tables(connection)
            connection.executescript(_SCHEMA_V4)
        else:
            user_columns = {
                str(row["name"]) for row in connection.execute("PRAGMA table_info(users)")
            }
            if "token_version" not in user_columns:
                connection.execute(
                    "ALTER TABLE users ADD COLUMN token_version INTEGER NOT NULL DEFAULT 1"
                )
            if "last_login_at" not in user_columns:
                connection.execute("ALTER TABLE users ADD COLUMN last_login_at TEXT")
            _drop_legacy_tables(connection)
            connection.executescript(_SCHEMA_V4)
        for key in _LEGACY_SETTING_KEYS:
            connection.execute("DELETE FROM settings WHERE key = ?", (key,))
        connection.execute(
            "INSERT OR IGNORE INTO schema_migrations(version, applied_at) VALUES (?, ?)",
            (SCHEMA_VERSION, utc_now()),
        )


def _set_setting(connection: sqlite3.Connection, key: str, value: str) -> None:
    """写入或覆盖一项系统设置。"""
    connection.execute(
        "INSERT INTO settings(key, value, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
        (key, value, utc_now()),
    )


def get_setting(connection: sqlite3.Connection, key: str) -> str | None:
    """读取一项系统设置，不存在时返回 None。"""
    row = connection.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return str(row["value"]) if row is not None else None


def set_setting(connection: sqlite3.Connection, key: str, value: str) -> None:
    """写入一项系统设置（不自动提交，由调用方控制事务）。"""
    _set_setting(connection, key, value)


def get_token_secret(connection: sqlite3.Connection) -> str:
    """取得签名令牌密钥；环境变量 ``ODP_TOKEN_SECRET`` 可覆盖数据库中的值。"""
    override = os.environ.get("ODP_TOKEN_SECRET", "").strip()
    if override:
        return override
    value = get_setting(connection, "api_token_secret")
    if not value:
        value = generate_secret()
        _set_setting(connection, "api_token_secret", value)
        connection.commit()
    return value


def _seed_initial_data(connection: sqlite3.Connection) -> InitResult:
    """写入默认管理员、令牌密钥与默认参数（不写教材和示例记录）。"""
    created = False
    username = os.environ.get("ODP_ADMIN_USERNAME", DEFAULT_ADMIN_USERNAME).strip() or "admin"
    raw_password = os.environ.get("ODP_ADMIN_PASSWORD", DEFAULT_ADMIN_PASSWORD)
    if len(raw_password.encode("utf-8")) < 8 or len(raw_password.encode("utf-8")) > 72:
        raise ConfigError(
            "初始管理员密码必须为 8 到 72 字节",
            hint="请调整环境变量 ODP_ADMIN_PASSWORD 后重新启动",
        )
    admin_row = connection.execute("SELECT id FROM users WHERE role = 'admin' LIMIT 1").fetchone()
    admin_password: str | None = None
    if admin_row is None:
        now = utc_now()
        connection.execute(
            "INSERT INTO users(username, password_hash, display_name, role, is_active, "
            "must_change_password, token_version, created_at, updated_at) "
            "VALUES (?, ?, ?, 'admin', 1, 1, 1, ?, ?)",
            (username, hash_password(raw_password), "系统管理员", now, now),
        )
        created = True
        admin_password = raw_password
        logger.info("已创建初始管理员账号 %s", username)
    if get_setting(connection, "api_token_secret") is None:
        _set_setting(connection, "api_token_secret", generate_secret())
    for key, value in DEFAULT_SETTINGS.items():
        if get_setting(connection, key) is None:
            _set_setting(connection, key, value)
    connection.commit()
    return InitResult(
        database_path=connection_path(connection),
        admin_created=created,
        admin_username=username,
        admin_password=admin_password,
    )


def connection_path(connection: sqlite3.Connection) -> Path:
    """返回连接当前打开的数据库文件路径（内存库返回空路径）。"""
    rows = connection.execute("PRAGMA database_list").fetchall()
    for row in rows:
        if row["name"] == "main" and row["file"]:
            return Path(row["file"])
    return Path(":memory:")


def initialize_database(path: Path | None = None) -> InitResult:
    """创建目录、执行迁移并补齐初始数据；重复调用是幂等的。"""
    target = Path(path) if path is not None else database_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    connection = connect_database(target)
    try:
        connection.execute("PRAGMA journal_mode = WAL")
        _apply_migrations(connection)
        result = _seed_initial_data(connection)
    finally:
        connection.close()
    return result


def rows_to_dicts(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    """把 sqlite3.Row 列表转成普通字典列表。"""
    return [dict(row) for row in rows]
