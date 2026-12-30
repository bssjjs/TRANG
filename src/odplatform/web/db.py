"""Web 业务数据库：SQLite 连接、表结构迁移与首次初始化。

数据库、上传原图、识别中间图与导出文件都保存在受保护且不可清理的 ``var`` 区域。
这里只放连接与迁移；业务读写分布在 web 下的各功能文件里。
"""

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


def utc_now() -> str:
    """返回秒级精度的 UTC ISO 时间戳（以 Z 结尾）。"""
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def today_local() -> str:
    """返回本地日期 ``YYYY-MM-DD``。"""
    return datetime.now().astimezone().date().isoformat()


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


SCHEMA_V1 = """
CREATE TABLE users (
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

CREATE TABLE settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE students (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    class_name TEXT NOT NULL DEFAULT '',
    student_no TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (name, class_name)
);

CREATE TABLE textbooks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL DEFAULT '',
    is_builtin INTEGER NOT NULL DEFAULT 0 CHECK (is_builtin IN (0, 1)),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE textbook_favorites (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    textbook_id INTEGER NOT NULL REFERENCES textbooks(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    PRIMARY KEY (user_id, textbook_id)
);

CREATE TABLE braille_reference (
    code TEXT PRIMARY KEY,
    mask INTEGER NOT NULL,
    dots TEXT NOT NULL,
    category TEXT NOT NULL,
    meaning TEXT NOT NULL,
    status TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    auto_transcribe INTEGER NOT NULL DEFAULT 0 CHECK (auto_transcribe IN (0, 1))
);

CREATE TABLE recognitions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER REFERENCES students(id) ON DELETE SET NULL,
    title TEXT NOT NULL,
    original_filename TEXT NOT NULL,
    image_path TEXT NOT NULL,
    annotated_path TEXT,
    enhanced_path TEXT,
    binary_path TEXT,
    status TEXT NOT NULL DEFAULT 'processing'
        CHECK (status IN ('processing', 'completed', 'failed')),
    review_status TEXT NOT NULL DEFAULT 'auto'
        CHECK (review_status IN ('auto', 'reviewed')),
    threshold REAL NOT NULL,
    use_textbook INTEGER NOT NULL DEFAULT 1 CHECK (use_textbook IN (0, 1)),
    textbook_id INTEGER REFERENCES textbooks(id) ON DELETE SET NULL,
    note TEXT NOT NULL DEFAULT '',
    preprocess_ref TEXT,
    infer_ref TEXT,
    transcribe_ref TEXT,
    proofread_ref TEXT,
    reviewed_ref TEXT,
    result_json TEXT,
    quality_json TEXT,
    error_message TEXT,
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX idx_recognitions_student ON recognitions(student_id);
CREATE INDEX idx_recognitions_status ON recognitions(status);

CREATE TABLE assignments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE RESTRICT,
    assigned_date TEXT NOT NULL,
    due_date TEXT,
    note TEXT NOT NULL DEFAULT '',
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX idx_assignments_student ON assignments(student_id);
CREATE INDEX idx_assignments_date ON assignments(assigned_date);

CREATE TABLE assignment_pages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    assignment_id INTEGER NOT NULL REFERENCES assignments(id) ON DELETE CASCADE,
    recognition_id INTEGER NOT NULL REFERENCES recognitions(id) ON DELETE RESTRICT,
    position INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    UNIQUE (assignment_id, recognition_id)
);

CREATE INDEX idx_assignment_pages_assignment ON assignment_pages(assignment_id);
CREATE INDEX idx_assignment_pages_recognition ON assignment_pages(recognition_id);

CREATE TABLE gradings (
    assignment_id INTEGER PRIMARY KEY REFERENCES assignments(id) ON DELETE CASCADE,
    grade TEXT CHECK (grade IN ('优秀', '良好', '合格', '待改进')),
    score REAL CHECK (score IS NULL OR (score >= 0 AND score <= 100)),
    comment TEXT NOT NULL DEFAULT '',
    grading_status TEXT NOT NULL DEFAULT 'ungraded'
        CHECK (grading_status IN ('ungraded', 'in_progress', 'graded')),
    graded_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    graded_at TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE grading_errors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    assignment_id INTEGER NOT NULL REFERENCES assignments(id) ON DELETE CASCADE,
    recognition_id INTEGER REFERENCES recognitions(id) ON DELETE SET NULL,
    page_id INTEGER REFERENCES assignment_pages(id) ON DELETE SET NULL,
    line_no INTEGER,
    error_type TEXT NOT NULL CHECK (error_type IN (
        'missed', 'misrecognized', 'transcription', 'punctuation', 'recognition_other',
        'missing', 'extra', 'dot_error', 'wrong_char', 'student_other'
    )),
    expected TEXT NOT NULL DEFAULT '',
    actual TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    updated_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX idx_grading_errors_assignment ON grading_errors(assignment_id);

CREATE TABLE exports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    assignment_id INTEGER REFERENCES assignments(id) ON DELETE CASCADE,
    kind TEXT NOT NULL DEFAULT 'assignment' CHECK (kind IN ('assignment', 'stats')),
    formats TEXT NOT NULL,
    files TEXT NOT NULL,
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX idx_exports_assignment ON exports(assignment_id);
"""

# 迁移 3 回填内置教材来源时使用的固定文案；按当时内置的三篇公版古诗冻结，不随后续调整变化。
_BUILTIN_TEXTBOOK_SOURCES_V3: dict[str, str] = {
    "静夜思（示例课文）": "公版古诗，李白《静夜思》，据《全唐诗》通行本整理，示例课文",
    "春晓（示例课文）": "公版古诗，孟浩然《春晓》，据《全唐诗》通行本整理，示例课文",
    "登鹳雀楼（示例课文）": "公版古诗，王之涣《登鹳雀楼》，据《全唐诗》通行本整理，示例课文",
}
_BUILTIN_TEXTBOOK_FALLBACK_SOURCE_V3 = "公版古诗，据《全唐诗》通行本整理，示例课文"


def _apply_migrations(connection: sqlite3.Connection) -> None:
    """按版本号执行尚未应用的迁移。"""
    connection.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        "version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    applied = {
        int(row["version"]) for row in connection.execute("SELECT version FROM schema_migrations")
    }
    if 1 not in applied:
        connection.executescript(SCHEMA_V1)
        connection.execute(
            "INSERT INTO schema_migrations(version, applied_at) VALUES (?, ?)",
            (1, utc_now()),
        )
    if 2 not in applied:
        columns = {
            str(row["name"]) for row in connection.execute("PRAGMA table_info(recognitions)")
        }
        if "note" not in columns:
            connection.execute("ALTER TABLE recognitions ADD COLUMN note TEXT NOT NULL DEFAULT ''")
        connection.execute(
            "INSERT INTO schema_migrations(version, applied_at) VALUES (?, ?)",
            (2, utc_now()),
        )
    if 3 not in applied:
        columns = {str(row["name"]) for row in connection.execute("PRAGMA table_info(textbooks)")}
        if "source" not in columns:
            connection.execute("ALTER TABLE textbooks ADD COLUMN source TEXT NOT NULL DEFAULT ''")
        for title, source in _BUILTIN_TEXTBOOK_SOURCES_V3.items():
            connection.execute(
                "UPDATE textbooks SET source = ? WHERE is_builtin = 1 AND title = ? AND source = ''",
                (source, title),
            )
        connection.execute(
            "UPDATE textbooks SET source = ? WHERE is_builtin = 1 AND source = ''",
            (_BUILTIN_TEXTBOOK_FALLBACK_SOURCE_V3,),
        )
        connection.execute(
            "INSERT INTO schema_migrations(version, applied_at) VALUES (?, ?)",
            (3, utc_now()),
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
    """写入一项系统设置并立即提交。"""
    _set_setting(connection, key, value)
    connection.commit()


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
    """写入默认管理员、令牌密钥、盲文参考表与示例教材。"""
    created = False
    username = os.environ.get("ODP_ADMIN_USERNAME", DEFAULT_ADMIN_USERNAME).strip() or "admin"
    raw_password = os.environ.get("ODP_ADMIN_PASSWORD", DEFAULT_ADMIN_PASSWORD)
    if len(raw_password.encode("utf-8")) < 8 or len(raw_password.encode("utf-8")) > 72:
        raise ConfigError(
            "初始管理员密码必须为 8 到 72 字节",
            hint="请调整环境变量 ODP_ADMIN_PASSWORD 后重新启动",
        )
    admin_exists = connection.execute(
        "SELECT id FROM users WHERE role = 'admin' LIMIT 1"
    ).fetchone()
    admin_password: str | None = None
    if admin_exists is None:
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

    # 延迟导入，避免 db 与 textbooks 之间循环引用。
    from odplatform.web import textbooks as textbook_service

    textbook_service.seed_reference(connection)
    if get_setting(connection, "textbooks_seeded") is None:
        textbook_service.seed_builtin_textbooks(connection)
        _set_setting(connection, "textbooks_seeded", "1")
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
    if result.admin_created:
        # 只在首次创建时把口令交给调用方（命令行输出一次），数据库里不保存明文。
        result = InitResult(
            database_path=target,
            admin_created=True,
            admin_username=result.admin_username,
            admin_password=result.admin_password,
        )
    return result


def rows_to_dicts(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    """把 sqlite3.Row 列表转成普通字典列表。"""
    return [dict(row) for row in rows]
