"""系统维护：恢复默认参数并清空识别测试记录，但保留账号与审计日志。"""

from __future__ import annotations

import logging
import shutil
from pathlib import Path
from typing import Any

from odplatform.web import db, recognition
from odplatform.web import settings as settings_service

logger = logging.getLogger(__name__)


def _clear_record_directories() -> int:
    """删除识别原图/标注图目录；只允许清理 var/api/recognitions 之下。"""
    root = db.var_api_dir() / "recognitions"
    if not root.exists():
        return 0
    resolved_root = root.resolve()
    api_root = db.var_api_dir().resolve()
    if not resolved_root.is_relative_to(api_root) or resolved_root == api_root:
        logger.warning("跳过不安全的识别记录目录：%s", resolved_root)
        return 0
    removed = sum(1 for _ in root.iterdir())
    shutil.rmtree(root, ignore_errors=True)
    return removed


def reset_system(*, db_path: Path | None = None) -> dict[str, Any]:
    """恢复默认参数并清空全部识别记录；保留用户账号与操作日志，并重新生成示例。"""
    with db.db_session(db_path) as connection:
        cleared = int(
            connection.execute("SELECT COUNT(*) AS total FROM recognitions").fetchone()["total"]
        )
        connection.execute("DELETE FROM recognitions")
        reset_values = settings_service.reset_settings(connection)
        connection.execute("DELETE FROM settings WHERE key = ?", ("examples_seeded",))
        connection.commit()
    removed_dirs = _clear_record_directories()
    examples_created = 0
    try:
        examples_created = recognition.ensure_examples(db_path)
    except Exception:
        logger.exception("重置后生成示例记录失败")
    return {
        "reset": True,
        "cleared_recognitions": cleared,
        "removed_record_dirs": removed_dirs,
        "settings": reset_values,
        "examples_created": examples_created,
    }


def clear_recognitions(*, db_path: Path | None = None) -> int:
    """仅清空识别记录与媒体文件（供测试或后续扩展使用），返回清空的记录数。"""
    with db.db_session(db_path) as connection:
        count = int(
            connection.execute("SELECT COUNT(*) AS total FROM recognitions").fetchone()["total"]
        )
        connection.execute("DELETE FROM recognitions")
        connection.execute("DELETE FROM settings WHERE key = ?", ("examples_seeded",))
        connection.commit()
    _clear_record_directories()
    return count
