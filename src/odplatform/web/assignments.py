"""Web 作业服务：学生、作业页面、批改状态与错点记录。

识别类（系统识别/转写造成）与学生类（学生作答造成）错点分开统计，
批改状态由教师主动提交，不在新增错点时自动把记录改成已批改。
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import date
from pathlib import Path
from typing import Any

from odplatform.web import db
from odplatform.web.errors import ConflictError, InvalidInputError, NotFoundError
from odplatform.web.recognition import _fetch_row as fetch_recognition_row
from odplatform.web.recognition import recognition_public

GRADES = ("优秀", "良好", "合格", "待改进")
GRADING_STATUSES = ("ungraded", "in_progress", "graded")
ERROR_TYPE_GROUPS: dict[str, list[str]] = {
    "system": ["missed", "misrecognized", "transcription", "punctuation", "recognition_other"],
    "student": ["missing", "extra", "dot_error", "wrong_char", "student_other"],
}
ERROR_TYPE_LABELS: dict[str, str] = {
    "missed": "漏检盲符",
    "misrecognized": "误识盲符",
    "transcription": "转写/译写错误",
    "punctuation": "标点错误",
    "recognition_other": "识别其他",
    "missing": "漏写/漏答",
    "extra": "多写",
    "dot_error": "点位书写错误",
    "wrong_char": "错字/错词",
    "student_other": "学生其他",
}
ERROR_CATEGORY_BY_TYPE: dict[str, str] = {
    code: category for category, codes in ERROR_TYPE_GROUPS.items() for code in codes
}
_DATE_FILTER_PATTERN = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def _now() -> str:
    return db.utc_now()


def _text(value: Any, field: str, *, required: bool = False, max_length: int = 500) -> str:
    if value is None:
        if required:
            raise InvalidInputError(f"{field}不能为空")
        return ""
    if not isinstance(value, str):
        raise InvalidInputError(f"{field}必须是文本")
    cleaned = value.strip()
    if required and not cleaned:
        raise InvalidInputError(f"{field}不能为空")
    if len(cleaned) > max_length:
        raise InvalidInputError(f"{field}不能超过 {max_length} 个字符")
    return cleaned


def _date_text(value: Any, field: str, *, required: bool = False) -> str | None:
    """校验日期文本并返回规范的 YYYY-MM-DD；可选字段留空视为未填。"""
    if value is None:
        if required:
            raise InvalidInputError(f"{field}不能为空")
        return None
    if not isinstance(value, str):
        raise InvalidInputError(f"{field}必须是 YYYY-MM-DD 格式的文本")
    cleaned = value.strip()
    if not cleaned:
        if required:
            raise InvalidInputError(f"{field}不能为空")
        return None
    if _DATE_FILTER_PATTERN.fullmatch(cleaned) is None:
        raise InvalidInputError(
            f"{field}必须是 YYYY-MM-DD 格式的日期",
            hint="请使用 YYYY-MM-DD 格式，例如 2026-12-29",
        )
    try:
        parsed = date.fromisoformat(cleaned)
    except ValueError as exc:
        raise InvalidInputError(
            f"{field}不是有效的 YYYY-MM-DD 日期",
            hint="请检查月份和日期是否存在，例如 2026-02-30 并不存在",
        ) from exc
    return parsed.isoformat()


def _existing_date(value: Any) -> str | None:
    """把数据库中已有的日期规范为 YYYY-MM-DD；无法解析的历史值原样返回。"""
    if value is None:
        return None
    cleaned = str(value).strip()
    if not cleaned:
        return None
    try:
        return date.fromisoformat(cleaned).isoformat()
    except ValueError:
        return cleaned


def _filter_date(value: str | None, *, field: str, label: str) -> str | None:
    """校验日期区间筛选参数；空白视为未传，格式错误或日期不存在时抛 400。"""
    if value is None:
        return None
    if not isinstance(value, str):
        raise InvalidInputError(
            f"{label}（{field}）必须是 YYYY-MM-DD 格式的日期",
            hint="请使用 YYYY-MM-DD 格式，例如 2026-12-29",
            status_code=400,
        )
    cleaned = value.strip()
    if not cleaned:
        return None
    if _DATE_FILTER_PATTERN.fullmatch(cleaned) is None:
        raise InvalidInputError(
            f"{label}（{field}）必须是 YYYY-MM-DD 格式的日期",
            hint="请使用 YYYY-MM-DD 格式，例如 2026-12-29",
            status_code=400,
        )
    try:
        date.fromisoformat(cleaned)
    except ValueError as exc:
        raise InvalidInputError(
            f"{label}（{field}）不是有效的 YYYY-MM-DD 日期",
            hint="请检查月份和日期是否存在，例如 2026-02-30 并不存在",
            status_code=400,
        ) from exc
    return cleaned


# ---------------------------------------------------------------------------
# 学生
# ---------------------------------------------------------------------------


def student_public(row: dict[str, Any]) -> dict[str, Any]:
    """学生记录的公开字段。"""
    return {
        "id": row["id"],
        "name": row["name"],
        "class_name": row.get("class_name") or "",
        "student_no": row.get("student_no") or "",
        "note": row.get("note") or "",
        "created_at": row.get("created_at"),
        "updated_at": row.get("updated_at"),
    }


def _get_student_row(connection: sqlite3.Connection, student_id: int) -> dict[str, Any]:
    row = connection.execute("SELECT * FROM students WHERE id = ?", (student_id,)).fetchone()
    if row is None:
        raise NotFoundError("学生不存在")
    return dict(row)


def list_students(
    *,
    q: str | None = None,
    class_name: str | None = None,
    created_from: str | None = None,
    created_to: str | None = None,
    limit: int = 100,
    offset: int = 0,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """按姓名/学号/班级/备注搜索学生，并可按建档日期区间（本地日期，含两端）筛选。"""
    if limit < 1 or limit > 500:
        raise InvalidInputError("limit 必须在 1 到 500 之间")
    if offset < 0:
        raise InvalidInputError("offset 不能为负数")
    cleaned_from = _filter_date(created_from, field="created_from", label="建档开始日期")
    cleaned_to = _filter_date(created_to, field="created_to", label="建档结束日期")
    if cleaned_from and cleaned_to and cleaned_from > cleaned_to:
        raise InvalidInputError(
            "建档日期筛选的开始日期不能晚于结束日期",
            hint="请确认 created_from 不晚于 created_to 后重新查询",
            status_code=400,
        )
    conditions: list[str] = []
    params: list[Any] = []
    if q and q.strip():
        pattern = f"%{q.strip().replace('%', '\\%').replace('_', '\\_')}%"
        conditions.append(
            "(name LIKE ? ESCAPE '\\' OR student_no LIKE ? ESCAPE '\\' "
            "OR class_name LIKE ? ESCAPE '\\' OR note LIKE ? ESCAPE '\\')"
        )
        params.extend([pattern, pattern, pattern, pattern])
    if class_name and class_name.strip():
        conditions.append("class_name = ?")
        params.append(class_name.strip())
    if cleaned_from is not None:
        conditions.append("date(created_at, 'localtime') >= ?")
        params.append(cleaned_from)
    if cleaned_to is not None:
        conditions.append("date(created_at, 'localtime') <= ?")
        params.append(cleaned_to)
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    with db.db_session(db_path) as connection:
        total = connection.execute(
            f"SELECT COUNT(*) AS total FROM students {where}", params
        ).fetchone()
        rows = connection.execute(
            f"SELECT * FROM students {where} ORDER BY class_name, name, id LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ).fetchall()
    return {
        "items": [student_public(dict(row)) for row in rows],
        "total": int(total["total"]) if total else 0,
        "limit": limit,
        "offset": offset,
    }


def get_student(student_id: int, *, db_path: Path | None = None) -> dict[str, Any]:
    """返回单个学生。"""
    with db.db_session(db_path) as connection:
        return student_public(_get_student_row(connection, student_id))


def create_student(
    payload: dict[str, Any], *, actor_id: int, db_path: Path | None = None
) -> dict[str, Any]:
    """新增学生；同一班级内姓名唯一。"""
    name = _text(payload.get("name"), "学生姓名", required=True, max_length=50)
    class_name = _text(payload.get("class_name", ""), "班级", max_length=50)
    student_no = _text(payload.get("student_no", ""), "学号", max_length=50)
    note = _text(payload.get("note", ""), "备注", max_length=500)
    now = _now()
    try:
        with db.db_session(db_path) as connection:
            cursor = connection.execute(
                """
                INSERT INTO students (name, class_name, student_no, note, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (name, class_name, student_no, note, now, now),
            )
            connection.commit()
            return student_public(_get_student_row(connection, int(cursor.lastrowid)))
    except sqlite3.IntegrityError as exc:
        raise ConflictError(
            "同一班级已存在同名学生",
            hint="请修改姓名或班级，或直接使用已有学生记录",
        ) from exc


def update_student(
    student_id: int,
    payload: dict[str, Any],
    *,
    actor_id: int,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """修改学生资料；存在作业记录时不改学生编号，仅更新资料。"""
    del actor_id
    with db.db_session(db_path) as connection:
        current = _get_student_row(connection, student_id)
        name = (
            _text(payload.get("name"), "学生姓名", required=True, max_length=50)
            if payload.get("name") is not None
            else current["name"]
        )
        class_name = (
            _text(payload.get("class_name"), "班级", max_length=50)
            if payload.get("class_name") is not None
            else current["class_name"]
        )
        student_no = (
            _text(payload.get("student_no"), "学号", max_length=50)
            if payload.get("student_no") is not None
            else current["student_no"]
        )
        note = (
            _text(payload.get("note"), "备注", max_length=500)
            if payload.get("note") is not None
            else current["note"]
        )
        try:
            connection.execute(
                """
                UPDATE students SET name = ?, class_name = ?, student_no = ?, note = ?,
                    updated_at = ? WHERE id = ?
                """,
                (name, class_name, student_no, note, _now(), student_id),
            )
            connection.commit()
        except sqlite3.IntegrityError as exc:
            raise ConflictError("同一班级已存在同名学生") from exc
        return student_public(_get_student_row(connection, student_id))


def delete_student(student_id: int, *, db_path: Path | None = None) -> dict[str, Any]:
    """删除没有作业或识别记录的学生；仍有引用时拒绝删除以保留记录归属。"""
    with db.db_session(db_path) as connection:
        _get_student_row(connection, student_id)
        references: list[str] = []
        assignment_count = connection.execute(
            "SELECT COUNT(*) AS total FROM assignments WHERE student_id = ?", (student_id,)
        ).fetchone()
        if assignment_count and int(assignment_count["total"]) > 0:
            references.append(f"{int(assignment_count['total'])} 份作业")
        recognition_count = connection.execute(
            "SELECT COUNT(*) AS total FROM recognitions WHERE student_id = ?", (student_id,)
        ).fetchone()
        if recognition_count and int(recognition_count["total"]) > 0:
            references.append(f"{int(recognition_count['total'])} 条识别记录")
        if references:
            raise ConflictError(
                f"该学生已有{'、'.join(references)}，不能删除",
                hint="可保留学生资料，或先删除/迁移该学生的作业与识别记录",
            )
        connection.execute("DELETE FROM students WHERE id = ?", (student_id,))
        connection.commit()
    return {"deleted": True, "id": student_id}


# ---------------------------------------------------------------------------
# 批改辅助
# ---------------------------------------------------------------------------


def _error_public(row: dict[str, Any]) -> dict[str, Any]:
    error_type = row["error_type"]
    return {
        "id": row["id"],
        "assignment_id": row["assignment_id"],
        "recognition_id": row.get("recognition_id"),
        "recognition_title": row.get("recognition_title"),
        "page_id": row.get("page_id"),
        "line_no": row.get("line_no"),
        "error_type": error_type,
        "error_label": ERROR_TYPE_LABELS.get(error_type, error_type),
        "category": ERROR_CATEGORY_BY_TYPE.get(error_type, "student"),
        "expected": row.get("expected") or "",
        "actual": row.get("actual") or "",
        "note": row.get("note") or "",
        "created_by": row.get("created_by"),
        "updated_by": row.get("updated_by"),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _fetch_grading(connection: sqlite3.Connection, assignment_id: int) -> dict[str, Any]:
    """读取批改记录；尚未创建时返回默认结构，不在读路径写入数据库。"""
    row = connection.execute(
        "SELECT * FROM gradings WHERE assignment_id = ?", (assignment_id,)
    ).fetchone()
    if row is None:
        return _grading_public({"assignment_id": assignment_id})
    return _grading_public(dict(row))


def _ensure_grading_row(
    connection: sqlite3.Connection, assignment_id: int, *, now: str | None = None
) -> None:
    """确保批改记录存在；只在真正写入或开始批改时创建默认行。"""
    connection.execute(
        """
        INSERT OR IGNORE INTO gradings (assignment_id, grading_status, updated_at)
        VALUES (?, 'ungraded', ?)
        """,
        (assignment_id, now or _now()),
    )


def _grading_public(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "assignment_id": row["assignment_id"],
        "grade": row.get("grade"),
        "score": row.get("score"),
        "comment": row.get("comment") or "",
        "grading_status": row.get("grading_status") or "ungraded",
        "graded_by": row.get("graded_by"),
        "graded_at": row.get("graded_at"),
        "updated_at": row.get("updated_at"),
    }


def _fetch_errors(connection: sqlite3.Connection, assignment_id: int) -> list[dict[str, Any]]:
    rows = connection.execute(
        """
        SELECT e.*, r.title AS recognition_title
        FROM grading_errors e
        LEFT JOIN recognitions r ON r.id = e.recognition_id
        WHERE e.assignment_id = ?
        ORDER BY COALESCE(e.recognition_id, 0), COALESCE(e.line_no, 0), e.id
        """,
        (assignment_id,),
    ).fetchall()
    return [_error_public(dict(row)) for row in rows]


def _assignment_row(connection: sqlite3.Connection, assignment_id: int) -> dict[str, Any]:
    row = connection.execute(
        """
        SELECT a.*, s.name AS student_name, s.class_name AS student_class,
               s.student_no AS student_no
        FROM assignments a
        JOIN students s ON s.id = a.student_id
        WHERE a.id = ?
        """,
        (assignment_id,),
    ).fetchone()
    if row is None:
        raise NotFoundError("作业不存在")
    return dict(row)


def _page_recognition_ids(connection: sqlite3.Connection, assignment_id: int) -> list[int]:
    rows = connection.execute(
        "SELECT recognition_id FROM assignment_pages WHERE assignment_id = ? ORDER BY position, id",
        (assignment_id,),
    ).fetchall()
    return [int(row["recognition_id"]) for row in rows]


def _validate_pages(
    connection: sqlite3.Connection,
    recognition_ids: Any,
    *,
    student_id: int,
) -> list[int]:
    if not isinstance(recognition_ids, list) or not recognition_ids:
        raise InvalidInputError("作业至少需要包含一页识别记录")
    if len(recognition_ids) > 100:
        raise InvalidInputError("一份作业最多包含 100 页识别记录")
    cleaned: list[int] = []
    seen: set[int] = set()
    for raw in recognition_ids:
        if isinstance(raw, bool) or not isinstance(raw, int) or raw < 1:
            raise InvalidInputError("recognition_ids 只能包含正整数")
        if raw in seen:
            raise InvalidInputError("同一识别记录不能重复加入同一份作业")
        seen.add(raw)
        cleaned.append(raw)
    placeholders = ",".join("?" for _ in cleaned)
    rows = connection.execute(
        f"SELECT id, title, status, student_id FROM recognitions WHERE id IN ({placeholders})",
        cleaned,
    ).fetchall()
    found = {int(row["id"]): dict(row) for row in rows}
    missing = [rid for rid in cleaned if rid not in found]
    if missing:
        raise NotFoundError(f"识别记录不存在：{', '.join(str(rid) for rid in missing)}")
    for rid in cleaned:
        record = found[rid]
        if record["status"] != "completed":
            raise InvalidInputError(
                f"识别记录 #{rid} 尚未识别完成，不能加入作业",
                hint="请等待识别完成或重新识别",
            )
        if record["student_id"] is not None and int(record["student_id"]) != student_id:
            raise InvalidInputError(f"识别记录 #{rid} 属于其他学生，不能加入该学生的作业")
    return cleaned


def _replace_pages(
    connection: sqlite3.Connection,
    assignment_id: int,
    recognition_ids: list[int],
    *,
    now: str,
) -> None:
    """按新顺序更新作业页面；保留仍在作业中的页面上的错点，清理被移除页面的错点。"""
    existing_rows = connection.execute(
        "SELECT id, recognition_id FROM assignment_pages WHERE assignment_id = ?",
        (assignment_id,),
    ).fetchall()
    existing = {int(row["recognition_id"]): int(row["id"]) for row in existing_rows}
    new_set = set(recognition_ids)
    kept = [rid for rid in recognition_ids if rid in existing]
    removed = [rid for rid in existing if rid not in new_set]
    if removed:
        placeholders = ",".join("?" for _ in removed)
        connection.execute(
            f"DELETE FROM grading_errors WHERE assignment_id = ? "
            f"AND recognition_id IN ({placeholders})",
            [assignment_id, *removed],
        )
        connection.execute(
            f"DELETE FROM assignment_pages WHERE assignment_id = ? "
            f"AND recognition_id IN ({placeholders})",
            [assignment_id, *removed],
        )
    for position, rid in enumerate(kept, start=1):
        connection.execute(
            "UPDATE assignment_pages SET position = ? WHERE id = ?",
            (position, existing[rid]),
        )
    for position, rid in enumerate(recognition_ids, start=1):
        if rid in existing:
            continue
        connection.execute(
            """
            INSERT INTO assignment_pages (assignment_id, recognition_id, position, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (assignment_id, rid, position, now),
        )
    # 保留页面的错点可能来自旧位置，统一按 recognition_id 重新指向当前页面记录。
    connection.execute(
        """
        UPDATE grading_errors
        SET page_id = (
            SELECT p.id FROM assignment_pages p
            WHERE p.assignment_id = grading_errors.assignment_id
              AND p.recognition_id = grading_errors.recognition_id
        )
        WHERE assignment_id = ? AND recognition_id IS NOT NULL
        """,
        (assignment_id,),
    )


def _assignment_summary(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "title": row["title"],
        "student": {
            "id": row["student_id"],
            "name": row.get("student_name") or "",
            "class_name": row.get("student_class") or "",
            "student_no": row.get("student_no") or "",
        },
        "assigned_date": _existing_date(row.get("assigned_date")),
        "due_date": _existing_date(row.get("due_date")),
        "note": row.get("note") or "",
        "page_count": int(row.get("page_count") or 0),
        "error_count": int(row.get("error_count") or 0),
        "grading": {
            "grade": row.get("grade"),
            "score": row.get("score"),
            "comment": row.get("comment") or "",
            "grading_status": row.get("grading_status") or "ungraded",
            "graded_by": row.get("graded_by"),
            "graded_at": row.get("graded_at"),
        },
        "created_by": row.get("created_by"),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _summary_statement() -> str:
    return """
        SELECT a.*, s.name AS student_name, s.class_name AS student_class,
               s.student_no AS student_no,
               (SELECT COUNT(*) FROM assignment_pages ap WHERE ap.assignment_id = a.id) AS page_count,
               (SELECT COUNT(*) FROM grading_errors ge WHERE ge.assignment_id = a.id) AS error_count,
               g.grade AS grade, g.score AS score, g.comment AS comment,
               g.grading_status AS grading_status, g.graded_by AS graded_by,
               g.graded_at AS graded_at
        FROM assignments a
        JOIN students s ON s.id = a.student_id
        LEFT JOIN gradings g ON g.assignment_id = a.id
    """


def list_assignments(
    *,
    q: str | None = None,
    student_id: int | None = None,
    grading_status: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    limit: int = 100,
    offset: int = 0,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """按学生、标题、批改状态与布置日期区间筛选作业。"""
    if grading_status not in (None, *GRADING_STATUSES):
        raise InvalidInputError("grading_status 不合法")
    if limit < 1 or limit > 500:
        raise InvalidInputError("limit 必须在 1 到 500 之间")
    if offset < 0:
        raise InvalidInputError("offset 不能为负数")
    cleaned_from = _filter_date(date_from, field="date_from", label="布置日期开始日期")
    cleaned_to = _filter_date(date_to, field="date_to", label="布置日期结束日期")
    if cleaned_from and cleaned_to and cleaned_from > cleaned_to:
        raise InvalidInputError(
            "布置日期筛选的开始日期不能晚于结束日期",
            hint="请确认 date_from 不晚于 date_to 后重新查询",
            status_code=400,
        )
    conditions: list[str] = []
    params: list[Any] = []
    if q and q.strip():
        pattern = f"%{q.strip().replace('%', '\\%').replace('_', '\\_')}%"
        conditions.append(
            "(a.title LIKE ? ESCAPE '\\' OR s.name LIKE ? ESCAPE '\\' "
            "OR s.class_name LIKE ? ESCAPE '\\' OR COALESCE(a.note, '') LIKE ? ESCAPE '\\')"
        )
        params.extend([pattern, pattern, pattern, pattern])
    if student_id is not None:
        conditions.append("a.student_id = ?")
        params.append(student_id)
    if grading_status is not None:
        conditions.append("COALESCE(g.grading_status, 'ungraded') = ?")
        params.append(grading_status)
    if cleaned_from is not None:
        conditions.append("a.assigned_date >= ?")
        params.append(cleaned_from)
    if cleaned_to is not None:
        conditions.append("a.assigned_date <= ?")
        params.append(cleaned_to)
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    with db.db_session(db_path) as connection:
        total = connection.execute(
            f"""
            SELECT COUNT(*) AS total
            FROM assignments a
            JOIN students s ON s.id = a.student_id
            LEFT JOIN gradings g ON g.assignment_id = a.id
            {where}
            """,
            params,
        ).fetchone()
        rows = connection.execute(
            f"{_summary_statement()} {where} ORDER BY a.id DESC LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ).fetchall()
    return {
        "items": [_assignment_summary(dict(row)) for row in rows],
        "total": int(total["total"]) if total else 0,
        "limit": limit,
        "offset": offset,
    }


def get_assignment(assignment_id: int, *, db_path: Path | None = None) -> dict[str, Any]:
    """返回作业详情：学生、作业页（含转写行）、批改与错点。"""
    with db.db_session(db_path) as connection:
        row = _assignment_row(connection, assignment_id)
        page_ids = _page_recognition_ids(connection, assignment_id)
        pages: list[dict[str, Any]] = []
        for position, rid in enumerate(page_ids, start=1):
            record = recognition_public(fetch_recognition_row(connection, rid))
            page = connection.execute(
                "SELECT id FROM assignment_pages WHERE assignment_id = ? AND recognition_id = ?",
                (assignment_id, rid),
            ).fetchone()
            record["page_id"] = int(page["id"]) if page else None
            record["position"] = position
            student = record.get("student")
            record["student_mismatch"] = bool(
                student is not None and int(student["id"]) != int(row["student_id"])
            )
            pages.append(record)
        grading = _fetch_grading(connection, assignment_id)
        errors = _fetch_errors(connection, assignment_id)
    error_counts = {
        category: sum(1 for error in errors if error["category"] == category)
        for category in ERROR_TYPE_GROUPS
    }
    by_type: dict[str, int] = {}
    for error in errors:
        by_type[error["error_type"]] = by_type.get(error["error_type"], 0) + 1
    return {
        "id": row["id"],
        "title": row["title"],
        "student": {
            "id": row["student_id"],
            "name": row["student_name"],
            "class_name": row.get("student_class") or "",
            "student_no": row.get("student_no") or "",
        },
        "assigned_date": _existing_date(row.get("assigned_date")),
        "due_date": _existing_date(row.get("due_date")),
        "note": row.get("note") or "",
        "pages": pages,
        "grading": grading,
        "errors": errors,
        "summary": {
            "page_count": len(pages),
            "reviewed_pages": sum(1 for page in pages if page["review_status"] == "reviewed"),
            "error_count": len(errors),
            "system_errors": error_counts["system"],
            "student_errors": error_counts["student"],
            "error_counts_by_type": by_type,
        },
        "created_by": row.get("created_by"),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def create_assignment(
    payload: dict[str, Any], *, actor_id: int, db_path: Path | None = None
) -> dict[str, Any]:
    """创建作业并关联识别页；作业总览按新到旧展示。"""
    title = _text(payload.get("title"), "作业标题", required=True, max_length=120)
    student_id = payload.get("student_id")
    if isinstance(student_id, bool) or not isinstance(student_id, int) or student_id < 1:
        raise InvalidInputError("请选择学生")
    assigned_date = _date_text(payload.get("assigned_date"), "布置日期", required=True)
    due_date = _date_text(payload.get("due_date"), "截止日期")
    if assigned_date and due_date and due_date < assigned_date:
        raise InvalidInputError("截止日期不能早于布置日期")
    note = _text(payload.get("note", ""), "备注", max_length=2000)
    now = _now()
    with db.db_session(db_path) as connection:
        _get_student_row(connection, student_id)
        recognition_ids = _validate_pages(
            connection, payload.get("recognition_ids"), student_id=student_id
        )
        cursor = connection.execute(
            """
            INSERT INTO assignments (title, student_id, assigned_date, due_date, note,
                created_by, updated_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (title, student_id, assigned_date, due_date, note, actor_id, actor_id, now, now),
        )
        assignment_id = int(cursor.lastrowid)
        _replace_pages(connection, assignment_id, recognition_ids, now=now)
        connection.execute(
            "INSERT INTO gradings (assignment_id, grading_status, updated_at) VALUES (?, 'ungraded', ?)",
            (assignment_id, now),
        )
        connection.commit()
    return get_assignment(assignment_id, db_path=db_path)


def update_assignment(
    assignment_id: int,
    payload: dict[str, Any],
    *,
    actor_id: int,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """修改作业资料；传 recognition_ids 时替换页面并清理旧页关联错点。"""
    with db.db_session(db_path) as connection:
        current = _assignment_row(connection, assignment_id)
        title = (
            _text(payload.get("title"), "作业标题", required=True, max_length=120)
            if payload.get("title") is not None
            else current["title"]
        )
        student_id = (
            payload["student_id"]
            if payload.get("student_id") is not None
            else int(current["student_id"])
        )
        if isinstance(student_id, bool) or not isinstance(student_id, int) or student_id < 1:
            raise InvalidInputError("学生编号不合法")
        _get_student_row(connection, student_id)
        assigned_date = (
            _date_text(payload.get("assigned_date"), "布置日期", required=True)
            if payload.get("assigned_date") is not None
            else _existing_date(current.get("assigned_date"))
        )
        due_date = (
            _date_text(payload.get("due_date"), "截止日期")
            if "due_date" in payload
            else _existing_date(current.get("due_date"))
        )
        if assigned_date and due_date and due_date < assigned_date:
            raise InvalidInputError("截止日期不能早于布置日期")
        note = (
            _text(payload.get("note"), "备注", max_length=2000)
            if payload.get("note") is not None
            else current.get("note") or ""
        )
        now = _now()
        existing_ids = _page_recognition_ids(connection, assignment_id)
        if payload.get("recognition_ids") is not None:
            new_ids = _validate_pages(
                connection, payload.get("recognition_ids"), student_id=student_id
            )
        else:
            new_ids = existing_ids
            if int(current["student_id"]) != student_id:
                mismatched = []
                for rid in existing_ids:
                    record = fetch_recognition_row(connection, rid)
                    if (
                        record.get("student_id") is not None
                        and int(record["student_id"]) != student_id
                    ):
                        mismatched.append(rid)
                if mismatched:
                    raise InvalidInputError(
                        "更换学生后，原作业页中存在属于其他学生的识别记录",
                        hint="请同时调整作业页，只保留新学生的识别记录",
                    )
        connection.execute(
            """
            UPDATE assignments SET title = ?, student_id = ?, assigned_date = ?, due_date = ?,
                note = ?, updated_by = ?, updated_at = ? WHERE id = ?
            """,
            (title, student_id, assigned_date, due_date, note, actor_id, now, assignment_id),
        )
        if payload.get("recognition_ids") is not None:
            _replace_pages(connection, assignment_id, new_ids, now=now)
        connection.commit()
    return get_assignment(assignment_id, db_path=db_path)


def delete_assignment(assignment_id: int, *, db_path: Path | None = None) -> dict[str, Any]:
    """删除作业及其页面、批改与错点记录；识别记录本身保留。"""
    with db.db_session(db_path) as connection:
        _assignment_row(connection, assignment_id)
        connection.execute("DELETE FROM assignments WHERE id = ?", (assignment_id,))
        connection.commit()
    return {"deleted": True, "id": assignment_id}


def update_grading(
    assignment_id: int,
    payload: dict[str, Any],
    *,
    actor_id: int,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """更新批改等级、分数、评语与状态；completed 由教师显式提交。"""
    with db.db_session(db_path) as connection:
        _assignment_row(connection, assignment_id)
        current = _fetch_grading(connection, assignment_id)
        grade = payload.get("grade") if "grade" in payload else current["grade"]
        score = payload.get("score") if "score" in payload else current["score"]
        comment = (
            _text(payload.get("comment"), "评语", max_length=3000)
            if "comment" in payload and payload.get("comment") is not None
            else current["comment"]
        )
        if grade is not None and grade not in GRADES:
            raise InvalidInputError("批改等级不合法")
        if score is not None:
            if isinstance(score, bool) or not isinstance(score, (int, float)):
                raise InvalidInputError("分数必须是数字")
            if score < 0 or score > 100:
                raise InvalidInputError("分数必须在 0 到 100 之间")
            score = float(score)
        requested_status = payload.get("grading_status")
        if requested_status is not None and requested_status not in GRADING_STATUSES:
            raise InvalidInputError("批改状态不合法")
        if requested_status is not None:
            status = requested_status
        elif grade is not None and (
            payload.get("grade") is not None or current["grading_status"] != "graded"
        ):
            status = "graded"
        elif current["grading_status"] == "ungraded" and (
            "score" in payload or "comment" in payload
        ):
            status = "in_progress"
        else:
            status = current["grading_status"]
        if status == "graded":
            if grade is None:
                raise InvalidInputError("标记为已批改时必须选择批改等级")
            graded_by = actor_id
            graded_at = current.get("graded_at") or _now()
        elif status == "ungraded":
            grade = None
            score = None
            graded_by = None
            graded_at = None
        else:
            graded_by = None
            graded_at = None
        now = _now()
        _ensure_grading_row(connection, assignment_id, now=now)
        connection.execute(
            """
            UPDATE gradings SET grade = ?, score = ?, comment = ?, grading_status = ?,
                graded_by = ?, graded_at = ?, updated_at = ?
            WHERE assignment_id = ?
            """,
            (grade, score, comment, status, graded_by, graded_at, now, assignment_id),
        )
        connection.execute(
            "UPDATE assignments SET updated_by = ?, updated_at = ? WHERE id = ?",
            (actor_id, now, assignment_id),
        )
        connection.commit()
    return get_assignment(assignment_id, db_path=db_path)


def _touch_grading_in_progress(
    connection: sqlite3.Connection, assignment_id: int, *, actor_id: int
) -> None:
    now = _now()
    _ensure_grading_row(connection, assignment_id, now=now)
    connection.execute(
        """
        UPDATE gradings SET grading_status = 'in_progress', updated_at = ?
        WHERE assignment_id = ? AND grading_status = 'ungraded'
        """,
        (now, assignment_id),
    )
    connection.execute(
        "UPDATE assignments SET updated_by = ?, updated_at = ? WHERE id = ?",
        (actor_id, now, assignment_id),
    )


def _validate_error_type(value: Any) -> str:
    if not isinstance(value, str) or value not in ERROR_TYPE_LABELS:
        raise InvalidInputError("错点类型不合法")
    return value


def _recognition_line_numbers(connection: sqlite3.Connection, recognition_id: int) -> list[int]:
    """读取识别记录转写结果中的行号集合；结果缺失或结构异常时返回空列表。"""
    row = connection.execute(
        "SELECT result_json FROM recognitions WHERE id = ?", (recognition_id,)
    ).fetchone()
    if row is None:
        return []
    raw = row["result_json"]
    if not raw:
        return []
    try:
        result = json.loads(raw)
    except (TypeError, ValueError):
        return []
    lines = result.get("lines") if isinstance(result, dict) else None
    if not isinstance(lines, list):
        return []
    numbers: set[int] = set()
    for item in lines:
        if not isinstance(item, dict):
            continue
        number = item.get("line")
        if isinstance(number, bool) or not isinstance(number, int) or number < 1:
            continue
        numbers.add(number)
    return sorted(numbers)


def _validate_error_refs(
    connection: sqlite3.Connection,
    assignment_id: int,
    *,
    recognition_id: Any,
    line_no: Any,
) -> tuple[int | None, int | None]:
    rid: int | None = None
    if recognition_id is not None:
        if isinstance(recognition_id, bool) or not isinstance(recognition_id, int):
            raise InvalidInputError("识别页编号不合法")
        page = connection.execute(
            "SELECT id FROM assignment_pages WHERE assignment_id = ? AND recognition_id = ?",
            (assignment_id, recognition_id),
        ).fetchone()
        if page is None:
            raise InvalidInputError("所选识别页不在该作业中")
        rid = recognition_id
    line: int | None = None
    if line_no is not None:
        if isinstance(line_no, bool) or not isinstance(line_no, int) or line_no < 1:
            raise InvalidInputError("行号必须是正整数")
        if rid is None:
            raise InvalidInputError(
                "填写行号时必须同时指定所属识别页",
                hint="请选择识别页后再填写行号，或清空行号以记录整页问题",
            )
        line_numbers = _recognition_line_numbers(connection, rid)
        if not line_numbers:
            raise InvalidInputError(
                f"识别页 #{rid} 没有可用的转写行号，无法校验第 {line_no} 行",
                hint="请先完成识别并确认转写结果包含行信息，或不填写行号以记录整页问题",
            )
        if line_no not in line_numbers:
            available = "、".join(str(number) for number in line_numbers)
            raise InvalidInputError(
                f"行号 {line_no} 超出识别页 #{rid} 的转写行号范围",
                hint=f"该识别页的可用行号为 {available}，请选择其中一行或不填行号以记录整页问题",
            )
        line = line_no
    return rid, line


def create_grading_error(
    assignment_id: int,
    payload: dict[str, Any],
    *,
    actor_id: int,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """为作业新增一条错点记录；作业未开始时自动进入批改中。"""
    error_type = _validate_error_type(payload.get("error_type"))
    expected = _text(payload.get("expected", ""), "正确内容", max_length=500)
    actual = _text(payload.get("actual", ""), "实际内容", max_length=500)
    note = _text(payload.get("note", ""), "说明", max_length=1000)
    now = _now()
    with db.db_session(db_path) as connection:
        _assignment_row(connection, assignment_id)
        recognition_id, line_no = _validate_error_refs(
            connection,
            assignment_id,
            recognition_id=payload.get("recognition_id"),
            line_no=payload.get("line_no"),
        )
        page_id = None
        if recognition_id is not None:
            page = connection.execute(
                "SELECT id FROM assignment_pages WHERE assignment_id = ? AND recognition_id = ?",
                (assignment_id, recognition_id),
            ).fetchone()
            page_id = int(page["id"]) if page else None
        cursor = connection.execute(
            """
            INSERT INTO grading_errors (assignment_id, recognition_id, page_id, line_no,
                error_type, expected, actual, note, created_by, updated_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                assignment_id,
                recognition_id,
                page_id,
                line_no,
                error_type,
                expected,
                actual,
                note,
                actor_id,
                actor_id,
                now,
                now,
            ),
        )
        _touch_grading_in_progress(connection, assignment_id, actor_id=actor_id)
        connection.commit()
        error_id = int(cursor.lastrowid)
        row = connection.execute(
            """
            SELECT e.*, r.title AS recognition_title FROM grading_errors e
            LEFT JOIN recognitions r ON r.id = e.recognition_id WHERE e.id = ?
            """,
            (error_id,),
        ).fetchone()
        return _error_public(dict(row))  # type: ignore[arg-type]


def update_grading_error(
    assignment_id: int,
    error_id: int,
    payload: dict[str, Any],
    *,
    actor_id: int,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """修改错点记录；只允许修改当前作业下的错点。"""
    with db.db_session(db_path) as connection:
        _assignment_row(connection, assignment_id)
        current = connection.execute(
            "SELECT * FROM grading_errors WHERE id = ? AND assignment_id = ?",
            (error_id, assignment_id),
        ).fetchone()
        if current is None:
            raise NotFoundError("错点记录不存在")
        current_dict = dict(current)
        error_type = (
            _validate_error_type(payload.get("error_type"))
            if payload.get("error_type") is not None
            else current_dict["error_type"]
        )
        if "recognition_id" in payload:
            rid_value = payload.get("recognition_id")
        else:
            rid_value = current_dict.get("recognition_id")
        line_value = payload.get("line_no") if "line_no" in payload else current_dict.get("line_no")
        recognition_id, line_no = _validate_error_refs(
            connection, assignment_id, recognition_id=rid_value, line_no=line_value
        )
        page_id = None
        if recognition_id is not None:
            page = connection.execute(
                "SELECT id FROM assignment_pages WHERE assignment_id = ? AND recognition_id = ?",
                (assignment_id, recognition_id),
            ).fetchone()
            page_id = int(page["id"]) if page else None
        expected = (
            _text(payload.get("expected"), "正确内容", max_length=500)
            if "expected" in payload and payload.get("expected") is not None
            else current_dict.get("expected") or ""
        )
        actual = (
            _text(payload.get("actual"), "实际内容", max_length=500)
            if "actual" in payload and payload.get("actual") is not None
            else current_dict.get("actual") or ""
        )
        note = (
            _text(payload.get("note"), "说明", max_length=1000)
            if "note" in payload and payload.get("note") is not None
            else current_dict.get("note") or ""
        )
        now = _now()
        connection.execute(
            """
            UPDATE grading_errors SET recognition_id = ?, page_id = ?, line_no = ?,
                error_type = ?, expected = ?, actual = ?, note = ?, updated_by = ?, updated_at = ?
            WHERE id = ? AND assignment_id = ?
            """,
            (
                recognition_id,
                page_id,
                line_no,
                error_type,
                expected,
                actual,
                note,
                actor_id,
                now,
                error_id,
                assignment_id,
            ),
        )
        _touch_grading_in_progress(connection, assignment_id, actor_id=actor_id)
        connection.commit()
        row = connection.execute(
            """
            SELECT e.*, r.title AS recognition_title FROM grading_errors e
            LEFT JOIN recognitions r ON r.id = e.recognition_id WHERE e.id = ?
            """,
            (error_id,),
        ).fetchone()
        return _error_public(dict(row))  # type: ignore[arg-type]


def delete_grading_error(
    assignment_id: int, error_id: int, *, db_path: Path | None = None
) -> dict[str, Any]:
    """删除错点记录并返回删除结果。"""
    with db.db_session(db_path) as connection:
        _assignment_row(connection, assignment_id)
        cursor = connection.execute(
            "DELETE FROM grading_errors WHERE id = ? AND assignment_id = ?",
            (error_id, assignment_id),
        )
        if cursor.rowcount == 0:
            raise NotFoundError("错点记录不存在")
        connection.commit()
    return {"deleted": True, "id": error_id}


def error_meta() -> dict[str, Any]:
    """返回前端需要的错点类型、等级与批改状态选项。"""
    return {
        "error_type_groups": {
            category: [{"code": code, "label": ERROR_TYPE_LABELS[code]} for code in codes]
            for category, codes in ERROR_TYPE_GROUPS.items()
        },
        "grades": list(GRADES),
        "grading_statuses": list(GRADING_STATUSES),
    }


def assignment_for_export(assignment_id: int, *, db_path: Path | None = None) -> dict[str, Any]:
    """导出所需完整作业数据（与 get_assignment 相同）。"""
    return get_assignment(assignment_id, db_path=db_path)
