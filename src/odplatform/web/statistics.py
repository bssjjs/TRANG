"""Web 批改统计：按日期、班级、学生汇总批改进度与错点分布。

错点按“系统识别类”和“学生类”分组；系统类包括漏检、误识、转写错误、
标点错误与其他识别问题，学生类包括漏写、多写、点位错误、错字与其他学生问题。
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from odplatform.web import db
from odplatform.web.assignments import (
    ERROR_CATEGORY_BY_TYPE,
    ERROR_TYPE_GROUPS,
    ERROR_TYPE_LABELS,
)
from odplatform.web.errors import InvalidInputError

ALL_ERROR_TYPES = [code for codes in ERROR_TYPE_GROUPS.values() for code in codes]


def _filters(
    *,
    date_from: str | None,
    date_to: str | None,
    student_id: int | None,
    class_name: str | None,
) -> tuple[str, list[Any], dict[str, Any]]:
    cleaned_from = None
    cleaned_to = None
    if date_from:
        try:
            cleaned_from = date.fromisoformat(date_from.strip()).isoformat()
        except ValueError as exc:
            raise InvalidInputError("开始日期必须是 YYYY-MM-DD 格式") from exc
    if date_to:
        try:
            cleaned_to = date.fromisoformat(date_to.strip()).isoformat()
        except ValueError as exc:
            raise InvalidInputError("结束日期必须是 YYYY-MM-DD 格式") from exc
    if cleaned_from and cleaned_to and cleaned_from > cleaned_to:
        raise InvalidInputError("开始日期不能晚于结束日期")
    if student_id is not None and (
        isinstance(student_id, bool) or not isinstance(student_id, int) or student_id < 1
    ):
        raise InvalidInputError("学生编号不合法")
    cleaned_class = class_name.strip() if class_name else None
    if student_id is not None and cleaned_class:
        raise InvalidInputError("学生与班级筛选不能同时使用")
    conditions: list[str] = []
    params: list[Any] = []
    if cleaned_from:
        conditions.append("a.assigned_date >= ?")
        params.append(cleaned_from)
    if cleaned_to:
        conditions.append("a.assigned_date <= ?")
        params.append(cleaned_to)
    if student_id is not None:
        conditions.append("a.student_id = ?")
        params.append(student_id)
    if cleaned_class:
        conditions.append("s.class_name = ?")
        params.append(cleaned_class)
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    return (
        where,
        params,
        {
            "date_from": cleaned_from,
            "date_to": cleaned_to,
            "student_id": student_id,
            "class_name": cleaned_class,
        },
    )


def _assignment_filter_sql(where: str) -> str:
    """把作业筛选条件转换为带学生表别名的 FROM 片段。"""
    return f"""
        FROM assignments a
        JOIN students s ON s.id = a.student_id
        LEFT JOIN gradings g ON g.assignment_id = a.id
        {where}
    """


def _overview_assignments(connection: Any, where: str, params: list[Any]) -> list[dict[str, Any]]:
    rows = connection.execute(
        f"""
        SELECT a.*, s.name AS student_name, s.class_name AS student_class,
               s.student_no AS student_no,
               g.grade AS grade, g.score AS score, g.comment AS comment,
               g.grading_status AS grading_status, g.graded_by AS graded_by,
               g.graded_at AS graded_at,
               (SELECT COUNT(*) FROM assignment_pages ap WHERE ap.assignment_id = a.id) AS page_count,
               (SELECT COUNT(*) FROM assignment_pages ap
                  JOIN recognitions r ON r.id = ap.recognition_id
                  WHERE ap.assignment_id = a.id AND r.review_status = 'reviewed') AS reviewed_pages,
               (SELECT COUNT(*) FROM grading_errors ge WHERE ge.assignment_id = a.id) AS error_count
        {_assignment_filter_sql(where)}
        ORDER BY a.id DESC
        """,
        params,
    ).fetchall()
    items: list[dict[str, Any]] = []
    for row in rows:
        record = dict(row)
        items.append(
            {
                "id": record["id"],
                "title": record["title"],
                "student": {
                    "id": record["student_id"],
                    "name": record.get("student_name") or "",
                    "class_name": record.get("student_class") or "",
                    "student_no": record.get("student_no") or "",
                },
                "assigned_date": record["assigned_date"],
                "due_date": record.get("due_date"),
                "page_count": int(record.get("page_count") or 0),
                "reviewed_pages": int(record.get("reviewed_pages") or 0),
                "error_count": int(record.get("error_count") or 0),
                "grade": record.get("grade"),
                "score": record.get("score"),
                "grading_status": record.get("grading_status") or "ungraded",
                "graded_at": record.get("graded_at"),
            }
        )
    return items


def _error_counts(connection: Any, where: str, params: list[Any]) -> dict[str, int]:
    rows = connection.execute(
        f"""
        SELECT e.error_type AS error_type, COUNT(*) AS count
        FROM grading_errors e
        JOIN assignments a ON a.id = e.assignment_id
        JOIN students s ON s.id = a.student_id
        {where}
        GROUP BY e.error_type
        """,
        params,
    ).fetchall()
    actual = {str(row["error_type"]): int(row["count"]) for row in rows}
    return {code: actual.get(code, 0) for code in ALL_ERROR_TYPES}


def _error_counts_by_assignment(
    connection: Any, where: str, params: list[Any]
) -> dict[int, dict[str, int]]:
    rows = connection.execute(
        f"""
        SELECT e.assignment_id AS assignment_id, e.error_type AS error_type,
               COUNT(*) AS count
        FROM grading_errors e
        JOIN assignments a ON a.id = e.assignment_id
        JOIN students s ON s.id = a.student_id
        {where}
        GROUP BY e.assignment_id, e.error_type
        """,
        params,
    ).fetchall()
    result: dict[int, dict[str, int]] = {}
    for row in rows:
        bucket = result.setdefault(int(row["assignment_id"]), {})
        bucket[str(row["error_type"])] = int(row["count"])
    return result


def _category_counts(counts: dict[str, int]) -> tuple[int, int, int]:
    system_codes = set(ERROR_TYPE_GROUPS["system"])
    student_codes = set(ERROR_TYPE_GROUPS["student"])
    return (
        sum(counts.values()),
        sum(count for code, count in counts.items() if code in system_codes),
        sum(count for code, count in counts.items() if code in student_codes),
    )


def _by_class(
    assignments: list[dict[str, Any]], errors_by_assignment: dict[int, dict[str, int]]
) -> list[dict[str, Any]]:
    buckets: dict[str, dict[str, Any]] = {}
    for item in assignments:
        class_name = item["student"]["class_name"] or "未填写班级"
        bucket = buckets.setdefault(
            class_name,
            {
                "class_name": class_name,
                "assignment_count": 0,
                "graded_count": 0,
                "scores": [],
                "errors": {},
            },
        )
        bucket["assignment_count"] += 1
        if item["grading_status"] == "graded":
            bucket["graded_count"] += 1
        if item["score"] is not None:
            bucket["scores"].append(item["score"])
        for code, count in errors_by_assignment.get(item["id"], {}).items():
            bucket["errors"][code] = bucket["errors"].get(code, 0) + count
    items: list[dict[str, Any]] = []
    for class_name in sorted(buckets):
        bucket = buckets[class_name]
        total, system_errors, student_errors = _category_counts(bucket["errors"])
        scores = bucket["scores"]
        items.append(
            {
                "class_name": class_name,
                "assignment_count": bucket["assignment_count"],
                "graded_count": bucket["graded_count"],
                "average_score": round(sum(scores) / len(scores), 2) if scores else None,
                "error_count": total,
                "system_errors": system_errors,
                "student_errors": student_errors,
            }
        )
    return items


def _by_student(
    assignments: list[dict[str, Any]], errors_by_assignment: dict[int, dict[str, int]]
) -> list[dict[str, Any]]:
    buckets: dict[int, dict[str, Any]] = {}
    for item in assignments:
        student = item["student"]
        bucket = buckets.setdefault(
            int(student["id"]),
            {
                "student_id": int(student["id"]),
                "name": student["name"],
                "class_name": student["class_name"] or "",
                "assignment_count": 0,
                "graded_count": 0,
                "scores": [],
                "errors": {},
            },
        )
        bucket["assignment_count"] += 1
        if item["grading_status"] == "graded":
            bucket["graded_count"] += 1
        if item["score"] is not None:
            bucket["scores"].append(item["score"])
        for code, count in errors_by_assignment.get(item["id"], {}).items():
            bucket["errors"][code] = bucket["errors"].get(code, 0) + count
    items: list[dict[str, Any]] = []
    for bucket in sorted(
        buckets.values(),
        key=lambda entry: (entry["class_name"], entry["name"], entry["student_id"]),
    ):
        total, system_errors, student_errors = _category_counts(bucket["errors"])
        scores = bucket["scores"]
        items.append(
            {
                "student_id": bucket["student_id"],
                "name": bucket["name"],
                "class_name": bucket["class_name"],
                "assignment_count": bucket["assignment_count"],
                "graded_count": bucket["graded_count"],
                "average_score": round(sum(scores) / len(scores), 2) if scores else None,
                "error_count": total,
                "system_errors": system_errors,
                "student_errors": student_errors,
            }
        )
    return items


def statistics_overview(
    *,
    date_from: str | None = None,
    date_to: str | None = None,
    student_id: int | None = None,
    class_name: str | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """返回批改统计总览：总览指标、按错点类型、按班级、按学生与作业明细。"""
    where, params, filters = _filters(
        date_from=date_from,
        date_to=date_to,
        student_id=student_id,
        class_name=class_name,
    )
    with db.db_session(db_path) as connection:
        assignments = _overview_assignments(connection, where, params)
        error_counts = _error_counts(connection, where, params)
        errors_by_assignment = _error_counts_by_assignment(connection, where, params)
    by_class = _by_class(assignments, errors_by_assignment)
    by_student = _by_student(assignments, errors_by_assignment)
    total_assignments = len(assignments)
    graded = sum(1 for item in assignments if item["grading_status"] == "graded")
    in_progress = sum(1 for item in assignments if item["grading_status"] == "in_progress")
    ungraded = sum(1 for item in assignments if item["grading_status"] == "ungraded")
    scored = [item["score"] for item in assignments if item["score"] is not None]
    average_score = round(sum(scored) / len(scored), 2) if scored else None
    error_types = [
        {
            "code": code,
            "label": ERROR_TYPE_LABELS[code],
            "category": ERROR_CATEGORY_BY_TYPE[code],
            "count": error_counts[code],
        }
        for code in ALL_ERROR_TYPES
    ]
    total_errors = sum(error_counts.values())
    system_errors = sum(error_counts[code] for code in ERROR_TYPE_GROUPS["system"])
    student_errors = sum(error_counts[code] for code in ERROR_TYPE_GROUPS["student"])
    return {
        "filters": filters,
        "summary": {
            "assignment_count": total_assignments,
            "graded_count": graded,
            "in_progress_count": in_progress,
            "ungraded_count": ungraded,
            "page_count": sum(item["page_count"] for item in assignments),
            "reviewed_page_count": sum(item["reviewed_pages"] for item in assignments),
            "average_score": average_score,
            "error_count": total_errors,
            "system_errors": system_errors,
            "student_errors": student_errors,
            "system_error_ratio": round(system_errors / total_errors, 4) if total_errors else 0.0,
            "student_error_ratio": round(student_errors / total_errors, 4) if total_errors else 0.0,
        },
        "error_types": error_types,
        "by_class": by_class,
        "by_student": by_student,
        "assignments": assignments,
    }
