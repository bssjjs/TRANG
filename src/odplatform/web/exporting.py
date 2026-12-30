"""Web 导出服务：作业批改结果与统计报告的 TXT、Word 和标注图压缩包。"""

from __future__ import annotations

import io
import json
import math
import re
import uuid
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

from docx import Document
from docx.oxml.ns import qn
from docx.shared import Pt

from odplatform.common import fileio
from odplatform.web import db
from odplatform.web.assignments import get_assignment
from odplatform.web.errors import InvalidInputError, NotFoundError
from odplatform.web.recognition import recognition_media_path
from odplatform.web.statistics import statistics_overview

EXPORT_FORMATS = ("txt", "docx", "images")
STATS_FORMATS = ("txt", "docx")
MIME_TYPES = {
    "txt": "text/plain; charset=utf-8",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "images": "application/zip",
}
GRADING_STATUS_LABELS = {
    "ungraded": "未批改",
    "in_progress": "批改中",
    "graded": "已批改",
}
REVIEW_STATUS_LABELS = {"auto": "自动转写（未人工校对）", "reviewed": "已人工校对"}


def _safe_name(text: str, fallback: str = "export") -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", text).strip(" ._")
    return cleaned[:60] or fallback


def _now_local() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def _done_label(page: dict[str, Any]) -> str:
    return REVIEW_STATUS_LABELS.get(page.get("review_status", "auto"), "自动转写（未人工校对）")


def format_score(value: Any) -> str:
    """把分数或平均分格式化为最多两位小数并去掉尾零。

    与前端 ``formatScore`` 保持一致：95 → "95"，92.5 → "92.5"，
    92.55 → "92.55"，92.0 → "92"，0 → "0"；空值、非数字与非有限数
    返回 "—"，由调用方按上下文决定是否替换为“未填写”“暂无”等文案。
    """
    if value is None:
        return "—"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "—"
    if not math.isfinite(number):
        return "—"
    rounded = round(number, 2)
    if rounded == 0:
        return "0"
    return f"{rounded:.2f}".rstrip("0").rstrip(".")


def _grading_line(assignment: dict[str, Any]) -> str:
    grading = assignment.get("grading") or {}
    status = GRADING_STATUS_LABELS.get(grading.get("grading_status", "ungraded"), "未批改")
    parts = [f"批改状态：{status}"]
    if grading.get("grade"):
        parts.append(f"等级：{grading['grade']}")
    if grading.get("score") is not None:
        parts.append(f"分数：{format_score(grading['score'])}")
    return "；".join(parts)


def _assignment_meta_rows(assignment: dict[str, Any]) -> list[tuple[str, str]]:
    student = assignment["student"]
    summary = assignment["summary"]
    grading = assignment.get("grading") or {}
    class_name = student.get("class_name") or "未填写"
    student_no = student.get("student_no") or "未填写"
    due = assignment.get("due_date") or "未填写"
    rows = [
        ("作业标题", assignment["title"]),
        ("学生", f"{student['name']}（班级：{class_name}；学号：{student_no}）"),
        ("布置日期", assignment["assigned_date"]),
        ("截止日期", due),
        (
            "页面与校对",
            f"共 {summary['page_count']} 页，其中已人工校对 {summary['reviewed_pages']} 页",
        ),
        ("批改状态", _grading_line(assignment).removeprefix("批改状态：")),
        ("批改等级", grading.get("grade") or "未填写"),
        (
            "分数",
            format_score(grading["score"]) if grading.get("score") is not None else "未填写",
        ),
        ("评语", grading.get("comment") or "无"),
        (
            "错点统计",
            f"共 {summary['error_count']} 条：系统识别类 {summary['system_errors']} 条，"
            f"学生类 {summary['student_errors']} 条",
        ),
        ("作业备注", assignment.get("note") or "无"),
    ]
    return rows


def _error_plain(error: dict[str, Any]) -> str:
    page = (
        f"识别页《{error['recognition_title']}》" if error.get("recognition_title") else "整份作业"
    )
    line_no = f"第 {error['line_no']} 行" if error.get("line_no") else "行号未指定"
    category = "系统识别类" if error["category"] == "system" else "学生类"
    return (
        f"  - {page}，{line_no}｜{category}/{error['error_label']}｜"
        f"正确：{error['expected'] or '—'}｜实际：{error['actual'] or '—'}｜"
        f"说明：{error['note'] or '—'}"
    )


def _assignment_text(assignment: dict[str, Any]) -> str:
    lines: list[str] = ["作业批改结果", "=" * 48, ""]
    for label, value in _assignment_meta_rows(assignment):
        lines.append(f"{label}：{value}")
    lines.extend(["", "一、错点明细", "-" * 48])
    errors = assignment.get("errors") or []
    if errors:
        for index, error in enumerate(errors, start=1):
            lines.append(f"{index}、{_error_plain(error).lstrip(' -')}")
    else:
        lines.append("（无）")
    lines.extend(["", "二、各页转写文本", "-" * 48])
    for page in assignment.get("pages") or []:
        lines.append(f"【第 {page['position']} 页】{page['title']}（{_done_label(page)}）")
        page_lines = page.get("lines") or []
        if not page_lines:
            lines.append("（无转写文本）")
        for line in page_lines:
            mark = "（已修改）" if line.get("changed") else ""
            suspicious = "【可疑】" if line.get("suspicious") else ""
            lines.append(f"[{line['line']}] {suspicious}{line['text']}{mark}")
        lines.append("")
    lines.extend(
        [
            "=" * 48,
            "说明：自动转写仅用于辅助批改，系统识别类错点与学生类错点请分别核对。",
        ]
    )
    return "\n".join(lines).rstrip() + "\n"


def _set_document_font(document: Document) -> None:
    for name in ("Normal", "Title", "Heading 1", "Heading 2"):
        try:
            style = document.styles[name]
        except KeyError:
            continue
        style.font.name = "Microsoft YaHei"
        rpr = style.element.get_or_add_rPr()
        rfonts = rpr.find(qn("w:rFonts"))
        if rfonts is None:
            rfonts = rpr.makeelement(qn("w:rFonts"), {})
            rpr.append(rfonts)
        rfonts.set(qn("w:eastAsia"), "Microsoft YaHei")
        if name == "Normal":
            style.font.size = Pt(10.5)


def _add_docx_table(
    document: Document,
    headers: list[str],
    rows: list[list[str]],
) -> None:
    table = document.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    for index, text in enumerate(headers):
        table.rows[0].cells[index].text = text
    for row in rows:
        cells = table.add_row().cells
        for index, text in enumerate(row):
            cells[index].text = text


def _assignment_docx(assignment: dict[str, Any]) -> bytes:
    document = Document()
    _set_document_font(document)
    document.add_heading("作业批改结果", level=0)
    document.add_paragraph(f"作业：{assignment['title']}")
    _add_docx_table(
        document, ["项目", "内容"], [list(row) for row in _assignment_meta_rows(assignment)]
    )

    document.add_heading("一、错点明细", level=1)
    errors = assignment.get("errors") or []
    if errors:
        _add_docx_table(
            document,
            ["序号", "所在页", "行号", "类型", "分类", "正确内容", "实际内容", "说明"],
            [
                [
                    str(index),
                    error.get("recognition_title") or "整份作业",
                    str(error["line_no"]) if error.get("line_no") else "—",
                    error["error_label"],
                    "系统识别类" if error["category"] == "system" else "学生类",
                    error.get("expected") or "—",
                    error.get("actual") or "—",
                    error.get("note") or "—",
                ]
                for index, error in enumerate(errors, start=1)
            ],
        )
    else:
        document.add_paragraph("（无）")

    document.add_heading("二、各页转写文本", level=1)
    for page in assignment.get("pages") or []:
        document.add_heading(f"第 {page['position']} 页：{page['title']}", level=2)
        document.add_paragraph(f"校对状态：{_done_label(page)}")
        page_lines = page.get("lines") or []
        if not page_lines:
            document.add_paragraph("（无转写文本）")
        for line in page_lines:
            text = str(line.get("text", ""))
            if line.get("suspicious"):
                text = f"【可疑】{text}"
            if line.get("changed"):
                text = f"{text}（已修改）"
            document.add_paragraph(f"[{line['line']}] {text}")
    document.add_paragraph("说明：自动转写仅用于辅助批改，系统识别类错点与学生类错点请分别核对。")
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _assignment_images_zip(assignment: dict[str, Any], *, db_path: Path | None) -> bytes:
    buffer = io.BytesIO()
    missing: list[str] = []
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for page in assignment.get("pages") or []:
            rid = int(page["id"])
            source: Path | None = None
            kind = "annotated"
            try:
                source = recognition_media_path(rid, "annotated", db_path=db_path)
            except NotFoundError:
                try:
                    source = recognition_media_path(rid, "original", db_path=db_path)
                    kind = "original"
                except NotFoundError:
                    source = None
            if source is None:
                missing.append(f"第 {page['position']} 页《{page['title']}》缺少图片")
                continue
            data = fileio.read_bytes(source)
            suffix = source.suffix.lower() or ".jpg"
            label = "annotated" if kind == "annotated" else "original"
            filename = f"{page['position']:02d}_{_safe_name(page['title'], 'page')}_{label}{suffix}"
            archive.writestr(filename, data)
        if missing:
            archive.writestr("导出说明.txt", "\n".join(missing) + "\n")
    return buffer.getvalue()


def _format_export(row: dict[str, Any]) -> dict[str, Any]:
    try:
        files = json.loads(row.get("files") or "[]")
    except ValueError:
        files = []
    if not isinstance(files, list):
        files = []
    public_files = []
    for item in files:
        if not isinstance(item, dict):
            continue
        public_files.append(
            {
                **item,
                "download_url": f"/api/exports/{row['id']}/files/{item.get('format', 'txt')}",
            }
        )
    return {
        "id": row["id"],
        "assignment_id": row.get("assignment_id"),
        "kind": row["kind"],
        "formats": [item["format"] for item in public_files],
        "files": public_files,
        "created_by": row.get("created_by"),
        "created_at": row["created_at"],
    }


def _create_export(
    *,
    assignment_id: int | None,
    kind: str,
    outputs: dict[str, tuple[str, bytes]],
    actor_id: int,
    db_path: Path | None = None,
) -> dict[str, Any]:
    export_dir = db.var_api_dir() / "exports" / uuid.uuid4().hex
    export_dir.mkdir(parents=True, exist_ok=True)
    files_meta: list[dict[str, Any]] = []
    for fmt, (filename, data) in outputs.items():
        path = export_dir / filename
        fileio.atomic_write_bytes(path, data)
        files_meta.append(
            {
                "format": fmt,
                "filename": filename,
                "path": path.relative_to(db.var_api_dir()).as_posix(),
                "size": len(data),
                "mime": MIME_TYPES[fmt],
            }
        )
    formats = ",".join(outputs.keys())
    with db.db_session(db_path) as connection:
        cursor = connection.execute(
            """
            INSERT INTO exports (assignment_id, kind, formats, files, created_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                assignment_id,
                kind,
                formats,
                json.dumps(files_meta, ensure_ascii=False),
                actor_id,
                db.utc_now(),
            ),
        )
        connection.commit()
        export_id = int(cursor.lastrowid)
        row = connection.execute("SELECT * FROM exports WHERE id = ?", (export_id,)).fetchone()
    return _format_export(dict(row))  # type: ignore[arg-type]


def export_assignment(
    assignment_id: int,
    *,
    formats: list[str] | tuple[str, ...] | None = None,
    actor_id: int,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """导出作业的 TXT、Word 与标注图 ZIP；返回各格式的下载地址。"""
    requested = list(formats) if formats is not None else ["txt", "docx", "images"]
    if not requested:
        raise InvalidInputError("至少选择一种导出格式")
    unique: list[str] = []
    for fmt in requested:
        if fmt not in EXPORT_FORMATS:
            raise InvalidInputError("导出格式只支持 txt、docx、images")
        if fmt not in unique:
            unique.append(fmt)
    assignment = get_assignment(assignment_id, db_path=db_path)
    stamp = _now_local()
    outputs: dict[str, tuple[str, bytes]] = {}
    for fmt in unique:
        if fmt == "txt":
            outputs[fmt] = (
                f"assignment-{assignment_id}-{stamp}.txt",
                _assignment_text(assignment).encode("utf-8"),
            )
        elif fmt == "docx":
            outputs[fmt] = (
                f"assignment-{assignment_id}-{stamp}.docx",
                _assignment_docx(assignment),
            )
        else:
            outputs[fmt] = (
                f"assignment-{assignment_id}-{stamp}-pages.zip",
                _assignment_images_zip(assignment, db_path=db_path),
            )
    return _create_export(
        assignment_id=assignment_id,
        kind="assignment",
        outputs=outputs,
        actor_id=actor_id,
        db_path=db_path,
    )


def _stats_text(stats: dict[str, Any]) -> str:
    filters = stats.get("filters") or {}
    summary = stats["summary"]
    lines = ["批改统计报告", "=" * 48]
    scope_parts = []
    if filters.get("date_from") or filters.get("date_to"):
        scope_parts.append(
            f"日期：{filters.get('date_from') or '不限'} 至 {filters.get('date_to') or '不限'}"
        )
    if filters.get("class_name"):
        scope_parts.append(f"班级：{filters['class_name']}")
    if filters.get("student_id") is not None:
        scope_parts.append(f"学生编号：{filters['student_id']}")
    lines.append("筛选条件：" + ("；".join(scope_parts) if scope_parts else "全部作业"))
    lines.append("")
    lines.append("一、总体概况")
    lines.append(f"作业总数：{summary['assignment_count']}")
    lines.append(
        f"批改状态：已批改 {summary['graded_count']}，批改中 {summary['in_progress_count']}，"
        f"未批改 {summary['ungraded_count']}"
    )
    lines.append(f"页面总数：{summary['page_count']}，已人工校对：{summary['reviewed_page_count']}")
    average = summary["average_score"]
    lines.append(f"平均分：{format_score(average)}" if average is not None else "平均分：暂无")
    lines.append(
        f"错点总数：{summary['error_count']}（系统识别类 {summary['system_errors']} 条，"
        f"占比 {summary['system_error_ratio'] * 100:.1f}%；学生类 {summary['student_errors']} 条，"
        f"占比 {summary['student_error_ratio'] * 100:.1f}%）"
    )
    lines.extend(["", "二、错点类型分布", "-" * 48])
    for category, label in (("system", "系统识别类"), ("student", "学生类")):
        lines.append(f"【{label}】")
        items = [item for item in stats["error_types"] if item["category"] == category]
        for item in items:
            lines.append(f"  {item['label']}（{item['code']}）：{item['count']}")
    lines.extend(["", "三、按班级统计", "-" * 48])
    by_class = stats.get("by_class") or []
    if not by_class:
        lines.append("（暂无数据）")
    for item in by_class:
        average_text = format_score(item["average_score"])
        lines.append(
            f"  {item['class_name']}：作业 {item['assignment_count']}，已批改 {item['graded_count']}，"
            f"平均分 {average_text}，系统识别类错点 {item['system_errors']}，"
            f"学生类错点 {item['student_errors']}"
        )
    lines.extend(["", "四、按学生统计", "-" * 48])
    by_student = stats.get("by_student") or []
    if not by_student:
        lines.append("（暂无数据）")
    for item in by_student:
        average_text = format_score(item["average_score"])
        lines.append(
            f"  {item['class_name'] or '未填写班级'} / {item['name']}：作业 {item['assignment_count']}，"
            f"已批改 {item['graded_count']}，平均分 {average_text}，系统识别类错点 "
            f"{item['system_errors']}，学生类错点 {item['student_errors']}"
        )
    lines.extend(["", "五、作业明细", "-" * 48])
    assignments = stats.get("assignments") or []
    if not assignments:
        lines.append("（暂无数据）")
    for item in assignments:
        status = GRADING_STATUS_LABELS.get(item["grading_status"], "未批改")
        score = format_score(item.get("score"))
        lines.append(
            f"  #{item['id']} {item['title']}｜{item['student']['class_name'] or '未填写班级'}/"
            f"{item['student']['name']}｜{item['assigned_date']}｜{status}｜等级："
            f"{item.get('grade') or '—'}｜分数：{score}｜页数：{item['page_count']}｜"
            f"已校对页：{item['reviewed_pages']}｜错点：{item['error_count']}"
        )
    lines.extend(["", "=" * 48, "说明：统计只基于当前已录入的作业、批改与错点记录。"])
    return "\n".join(lines).rstrip() + "\n"


def _stats_docx(stats: dict[str, Any]) -> bytes:
    filters = stats.get("filters") or {}
    summary = stats["summary"]
    document = Document()
    _set_document_font(document)
    document.add_heading("批改统计报告", level=0)
    scope_parts = []
    if filters.get("date_from") or filters.get("date_to"):
        scope_parts.append(
            f"日期：{filters.get('date_from') or '不限'} 至 {filters.get('date_to') or '不限'}"
        )
    if filters.get("class_name"):
        scope_parts.append(f"班级：{filters['class_name']}")
    if filters.get("student_id") is not None:
        scope_parts.append(f"学生编号：{filters['student_id']}")
    document.add_paragraph("筛选条件：" + ("；".join(scope_parts) if scope_parts else "全部作业"))

    document.add_heading("一、总体概况", level=1)
    average = summary["average_score"]
    _add_docx_table(
        document,
        ["指标", "数值"],
        [
            ["作业总数", str(summary["assignment_count"])],
            [
                "批改状态",
                f"已批改 {summary['graded_count']}，批改中 {summary['in_progress_count']}，"
                f"未批改 {summary['ungraded_count']}",
            ],
            [
                "页面与校对",
                f"共 {summary['page_count']} 页，已人工校对 {summary['reviewed_page_count']} 页",
            ],
            ["平均分", format_score(average) if average is not None else "暂无"],
            [
                "错点总数",
                f"{summary['error_count']}（系统识别类 {summary['system_errors']} 条，"
                f"学生类 {summary['student_errors']} 条）",
            ],
        ],
    )

    document.add_heading("二、错点类型分布", level=1)
    _add_docx_table(
        document,
        ["分类", "错点类型", "编码", "数量"],
        [
            [
                "系统识别类" if item["category"] == "system" else "学生类",
                item["label"],
                item["code"],
                str(item["count"]),
            ]
            for item in stats["error_types"]
        ],
    )

    document.add_heading("三、按班级统计", level=1)
    by_class = stats.get("by_class") or []
    if by_class:
        _add_docx_table(
            document,
            ["班级", "作业数", "已批改", "平均分", "系统识别类错点", "学生类错点"],
            [
                [
                    item["class_name"],
                    str(item["assignment_count"]),
                    str(item["graded_count"]),
                    format_score(item["average_score"]),
                    str(item["system_errors"]),
                    str(item["student_errors"]),
                ]
                for item in by_class
            ],
        )
    else:
        document.add_paragraph("（暂无数据）")

    document.add_heading("四、按学生统计", level=1)
    by_student = stats.get("by_student") or []
    if by_student:
        _add_docx_table(
            document,
            ["班级", "学生", "作业数", "已批改", "平均分", "系统识别类错点", "学生类错点"],
            [
                [
                    item["class_name"] or "未填写班级",
                    item["name"],
                    str(item["assignment_count"]),
                    str(item["graded_count"]),
                    format_score(item["average_score"]),
                    str(item["system_errors"]),
                    str(item["student_errors"]),
                ]
                for item in by_student
            ],
        )
    else:
        document.add_paragraph("（暂无数据）")

    document.add_heading("五、作业明细", level=1)
    assignments = stats.get("assignments") or []
    if assignments:
        _add_docx_table(
            document,
            [
                "编号",
                "作业",
                "学生",
                "布置日期",
                "批改状态",
                "等级",
                "分数",
                "页数",
                "已校对页",
                "错点",
            ],
            [
                [
                    str(item["id"]),
                    item["title"],
                    f"{item['student']['class_name'] or '未填写班级'}/{item['student']['name']}",
                    item["assigned_date"],
                    GRADING_STATUS_LABELS.get(item["grading_status"], "未批改"),
                    item.get("grade") or "—",
                    format_score(item.get("score")),
                    str(item["page_count"]),
                    str(item["reviewed_pages"]),
                    str(item["error_count"]),
                ]
                for item in assignments
            ],
        )
    else:
        document.add_paragraph("（暂无数据）")
    document.add_paragraph("说明：统计只基于当前已录入的作业、批改与错点记录。")
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def export_statistics(
    *,
    fmt: str = "txt",
    date_from: str | None = None,
    date_to: str | None = None,
    student_id: int | None = None,
    class_name: str | None = None,
    actor_id: int,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """导出统计报告为 TXT 或 Word。"""
    if fmt not in STATS_FORMATS:
        raise InvalidInputError("统计导出格式只支持 txt 或 docx")
    stats = statistics_overview(
        date_from=date_from,
        date_to=date_to,
        student_id=student_id,
        class_name=class_name,
        db_path=db_path,
    )
    stamp = _now_local()
    if fmt == "txt":
        output = (f"statistics-{stamp}.txt", _stats_text(stats).encode("utf-8"))
    else:
        output = (f"statistics-{stamp}.docx", _stats_docx(stats))
    return _create_export(
        assignment_id=None,
        kind="stats",
        outputs={fmt: output},
        actor_id=actor_id,
        db_path=db_path,
    )


def get_export(export_id: int, *, db_path: Path | None = None) -> dict[str, Any]:
    """读取导出记录（含文件下载地址）。"""
    with db.db_session(db_path) as connection:
        row = connection.execute("SELECT * FROM exports WHERE id = ?", (export_id,)).fetchone()
    if row is None:
        raise NotFoundError("导出记录不存在")
    return _format_export(dict(row))


def get_export_file(
    export_id: int, fmt: str | None = None, *, db_path: Path | None = None
) -> tuple[Path, str, str]:
    """解析导出文件的磁盘路径、下载文件名与 MIME 类型。"""
    record = get_export(export_id, db_path=db_path)
    files = record.get("files") or []
    if not files:
        raise NotFoundError("导出文件不存在")
    selected = None
    for item in files:
        if fmt is None or item.get("format") == fmt:
            selected = item
            break
    if selected is None:
        raise NotFoundError("导出文件不存在")
    rel = str(selected.get("path") or "")
    root = db.var_api_dir().resolve()
    candidate = (root / rel).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise NotFoundError("导出文件不存在") from exc
    if not candidate.is_file():
        raise NotFoundError("导出文件不存在")
    return (
        candidate,
        str(selected.get("filename") or candidate.name),
        str(selected.get("mime") or "application/octet-stream"),
    )
