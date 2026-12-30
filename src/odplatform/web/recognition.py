"""Web 识别服务：上传预检、真实流水线、识别结果与人工校对。

一次 Web 识别按顺序调用阶段 3 的现有服务：预处理 → 推理 → 转写 → 校对稿；
不改动模型卡与测试集，也不把 Web 校对结果写回模型或原始数据。
"""

from __future__ import annotations

import dataclasses
import json
import logging
import math
import uuid
from pathlib import Path
from typing import Any

from odplatform.braille.errors import BrailleInputError
from odplatform.braille.preprocess import (
    PreprocessParams,
    assess_framing,
    preprocess_image,
    read_image,
)
from odplatform.braille.proofread import apply_proofread, create_proofread
from odplatform.braille.service import preprocess_path, transcribe_run
from odplatform.common import fileio, paths
from odplatform.common.errors import OdpError
from odplatform.infer.service import run_inference
from odplatform.model.config import load_model_config
from odplatform.web import db
from odplatform.web.errors import (
    ConflictError,
    InvalidInputError,
    NotFoundError,
    PayloadTooLargeError,
    QualityError,
    RecognitionFailedError,
    WebError,
)
from odplatform.web.model_info import resolve_threshold
from odplatform.web.textbooks import phrases_for_recognition

logger = logging.getLogger(__name__)

ALLOWED_IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff"}
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_TITLE_LENGTH = 120
MAX_LINE_LENGTH = 2000
MAX_NOTE_LENGTH = 2000
MEDIA_FILES = {
    "original": ("image_path", "original"),
    "annotated": ("annotated_path", "annotated"),
    "enhanced": ("enhanced_path", "enhanced"),
    "binary": ("binary_path", "binary"),
}


def _json_loads(raw: str | None, default: Any = None) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        logger.warning("数据库中的 JSON 字段无法解析，已按空值处理")
        return default


def _quality_public(report: Any) -> dict[str, Any]:
    if dataclasses.is_dataclass(report):
        return dataclasses.asdict(report)
    if isinstance(report, dict):
        return dict(report)
    return {}


def _validate_title(title: str | None, fallback: str) -> str:
    text = (title or "").strip() or fallback.strip() or "未命名识别"
    if len(text) > MAX_TITLE_LENGTH:
        raise InvalidInputError(f"标题不能超过 {MAX_TITLE_LENGTH} 个字符")
    return text


def _validate_upload(image_bytes: bytes, filename: str) -> str:
    suffix = Path(filename or "").suffix.lower()
    if suffix not in ALLOWED_IMAGE_SUFFIXES:
        raise InvalidInputError(
            "仅支持 JPG、PNG、BMP、WEBP、TIFF 图片",
            hint="请选择常见的盲文照片或扫描件",
        )
    if not image_bytes:
        raise InvalidInputError("上传的图片为空", hint="请重新选择图片")
    if len(image_bytes) > MAX_UPLOAD_BYTES:
        raise PayloadTooLargeError(
            f"图片大小超过 {MAX_UPLOAD_BYTES // (1024 * 1024)} MB 上限",
            hint="请压缩图片后重新上传",
        )
    return suffix


def _preflight_quality(image_bytes: bytes, suffix: str) -> dict[str, Any]:
    tmp_dir = db.var_api_dir() / "tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = tmp_dir / f"upload-{uuid.uuid4().hex}{suffix}"
    try:
        fileio.atomic_write_bytes(tmp_path, image_bytes)
        try:
            image = read_image(tmp_path)
            result = preprocess_image(image, params=PreprocessParams())
        except BrailleInputError as exc:
            raise InvalidInputError(
                f"无法读取图片：{exc.message}",
                hint="请确认文件是完整、可打开的图片后重新上传",
            ) from exc
        except Exception as exc:
            raise InvalidInputError(
                "无法读取或解析这张图片",
                hint="请确认文件是完整、可打开的图片后重新上传",
            ) from exc
        quality = result.quality
        framing_issues = assess_framing(result.grayscale)
        if framing_issues:
            quality.issues.extend(framing_issues)
            quality.ok = False
        if not quality.ok:
            detail = "、".join(quality.issues) if quality.issues else "未达到最低质量要求"
            raise QualityError(
                f"图片质量未通过校验：{detail}",
                hint="请调整光线、对焦或角度，或裁剪后进行重新上传；本次未进入检测与转写",
                extra={"quality": _quality_public(quality)},
            )
        return _quality_public(quality)
    finally:
        tmp_path.unlink(missing_ok=True)


def _get_student(connection: Any, student_id: int) -> dict[str, Any]:
    row = connection.execute(
        "SELECT id, name, class_name FROM students WHERE id = ?", (student_id,)
    ).fetchone()
    if row is None:
        raise NotFoundError("学生不存在")
    return dict(row)


def _finite_number(value: Any) -> float | None:
    """把有限数值转成浮点数；布尔值、空值和 NaN/Inf 一律视为无效。"""
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _normalize_box(raw: Any) -> list[float] | None:
    """校验并规范化 ``[x1, y1, x2, y2]``；坐标无效时返回 None。"""
    if not isinstance(raw, (list, tuple)) or len(raw) != 4:
        return None
    values = [_finite_number(item) for item in raw]
    if any(value is None for value in values):
        return None
    x1, y1, x2, y2 = values  # type: ignore[misc]
    if x2 <= x1 or y2 <= y1:
        return None
    return [round(float(x1), 2), round(float(y1), 2), round(float(x2), 2), round(float(y2), 2)]


def _union_box(boxes: list[list[float]]) -> list[float] | None:
    """返回一组框的包围框；没有有效框时返回 None。"""
    if not boxes:
        return None
    return [
        min(box[0] for box in boxes),
        min(box[1] for box in boxes),
        max(box[2] for box in boxes),
        max(box[3] for box in boxes),
    ]


def _index_detection_cells(detections: Any) -> dict[int, dict[str, Any]]:
    """按检测列表的 0 基索引建立盲符格与坐标映射。"""
    cells: dict[int, dict[str, Any]] = {}
    if not isinstance(detections, list):
        return cells
    for index, item in enumerate(detections):
        if not isinstance(item, dict):
            continue
        box = _normalize_box(item.get("box"))
        if box is None:
            continue
        line_value = item.get("line")
        line_no: int | None
        if isinstance(line_value, bool):
            line_no = None
        else:
            try:
                line_no = int(line_value) if line_value is not None else None
            except (TypeError, ValueError):
                line_no = None
        confidence = _finite_number(item.get("confidence"))
        cells[index] = {
            "cell": index,
            "line": line_no,
            "label": str(item.get("label") or ""),
            "confidence": round(confidence, 4) if confidence is not None else None,
            "box": box,
        }
    return cells


def _public_token(
    item: dict[str, Any] | str,
    *,
    cell_map: dict[int, dict[str, Any]],
    char_start: int | None = None,
    char_end: int | None = None,
) -> dict[str, Any]:
    """把转写 token 转为带字符区间和图像框的公开结构。"""
    if isinstance(item, str):
        return {
            "text": item,
            "pinyin": None,
            "labels": [],
            "reasons": [],
            "cells": [],
            "char_start": None,
            "char_end": None,
            "box": None,
            "cell_boxes": [],
        }
    raw_cells = item.get("cells")
    cell_indexes: list[int] = []
    if isinstance(raw_cells, list):
        for raw_cell in raw_cells:
            if isinstance(raw_cell, bool) or not isinstance(raw_cell, int):
                continue
            if raw_cell not in cell_indexes:
                cell_indexes.append(raw_cell)
    cell_boxes = [
        {
            "cell": cell_map[index]["cell"],
            "label": cell_map[index]["label"],
            "confidence": cell_map[index]["confidence"],
            "box": list(cell_map[index]["box"]),
        }
        for index in cell_indexes
        if index in cell_map
    ]
    labels_value = item.get("labels")
    reasons_value = item.get("reasons")
    return {
        "text": str(item.get("text") or ""),
        "pinyin": item.get("pinyin"),
        "labels": [str(label) for label in labels_value] if isinstance(labels_value, list) else [],
        "reasons": [str(reason) for reason in reasons_value]
        if isinstance(reasons_value, list)
        else [],
        "cells": cell_indexes,
        "char_start": char_start,
        "char_end": char_end,
        "box": _union_box([cell["box"] for cell in cell_boxes]),
        "cell_boxes": cell_boxes,
    }


def _legacy_suspicious_items(record: dict[str, Any]) -> list[dict[str, Any] | str]:
    """兼容旧转写结果里以字符串或字典列出的可疑项。"""
    raw = record.get("suspicious_tokens")
    if isinstance(raw, list):
        return [item for item in raw if isinstance(item, (dict, str))]
    raw_tokens = record.get("tokens")
    if isinstance(raw_tokens, list):
        return [
            item for item in raw_tokens if isinstance(item, dict) and bool(item.get("suspicious"))
        ]
    return []


def build_recognition_lines(
    image_record: dict[str, Any],
    *,
    detections: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """把 transcribe.json 的单张图片记录转换为带坐标联动的 Web 可编辑行。

    ``detections`` 是同一张图的推理框列表；``token.cells`` 记录的是该列表的
    0 基索引。行内保存全部检测框，可疑词保存所属盲符框与在原文中的字符区间。
    """
    lines: list[dict[str, Any]] = []
    raw_lines = image_record.get("lines")
    if not isinstance(raw_lines, list):
        return lines
    cell_map = _index_detection_cells(detections)
    for index, entry in enumerate(raw_lines):
        if not isinstance(entry, dict):
            continue
        text = str(entry.get("text", ""))
        unknown_cells = entry.get("unknown_cells", 0)
        try:
            unknown_cells = max(0, int(unknown_cells or 0))
        except (TypeError, ValueError):
            unknown_cells = 0
        try:
            line_no = int(entry.get("line", index + 1))
        except (TypeError, ValueError):
            line_no = index + 1

        suspicious_tokens: list[dict[str, Any]] = []
        raw_tokens = entry.get("tokens")
        if isinstance(raw_tokens, list) and raw_tokens:
            cursor = 0
            for token in raw_tokens:
                if not isinstance(token, dict):
                    continue
                token_text = str(token.get("text") or "")
                start, end = cursor, cursor + len(token_text)
                cursor = end
                if bool(token.get("suspicious")):
                    suspicious_tokens.append(
                        _public_token(token, cell_map=cell_map, char_start=start, char_end=end)
                    )
        else:
            for item in _legacy_suspicious_items(entry):
                suspicious_tokens.append(_public_token(item, cell_map=cell_map))

        line_boxes = [
            {
                "cell": cell["cell"],
                "label": cell["label"],
                "confidence": cell["confidence"],
                "box": list(cell["box"]),
            }
            for cell in cell_map.values()
            if cell.get("line") == line_no
        ]
        raw_count = entry.get("suspicious_tokens")
        legacy_count = (
            raw_count
            if isinstance(raw_count, int) and not isinstance(raw_count, bool) and raw_count > 0
            else 0
        )
        lines.append(
            {
                "line": line_no,
                "text": text,
                "original": text,
                "suspicious": bool(suspicious_tokens) or unknown_cells > 0 or legacy_count > 0,
                "suspicious_tokens": suspicious_tokens,
                "changed": False,
                "boxes": line_boxes,
                "line_box": _union_box([box["box"] for box in line_boxes]),
            }
        )
    return lines


def recognition_stats(lines: list[dict[str, Any]]) -> dict[str, int]:
    """统计行数、可疑行/词数、已修改行数与字数。"""
    return {
        "line_count": len(lines),
        "suspicious_lines": sum(1 for line in lines if line.get("suspicious")),
        "suspicious_tokens": sum(len(line.get("suspicious_tokens") or []) for line in lines),
        "changed_lines": sum(1 for line in lines if line.get("changed")),
        "char_count": sum(len(str(line.get("text", ""))) for line in lines),
    }


def _copy_media(source: Path | None, destination: Path) -> str | None:
    if source is None or not source.is_file():
        logger.warning("识别产物缺失，跳过复制：%s", source)
        return None
    destination.parent.mkdir(parents=True, exist_ok=True)
    fileio.link_or_copy(source, destination)
    return destination.relative_to(db.var_api_dir()).as_posix()


def _execute_pipeline(
    image_path: Path,
    *,
    threshold: float,
    preferred_phrases: list[str],
) -> dict[str, Any]:
    """调用阶段 3 服务完成一次识别，返回产物的源路径与转写图片记录。"""
    preprocess = preprocess_path(
        image_path,
        params=PreprocessParams(),
        dataset="dsbi",
        recursive=False,
    )
    if not preprocess.images:
        raise OdpError("预处理未产生图片结果")
    pre_image = preprocess.images[0]
    outputs = pre_image.get("outputs") or {}
    pre_dir = Path(preprocess.run_dir)
    enhanced_src = pre_dir / outputs["enhanced"] if outputs.get("enhanced") else None
    binary_src = pre_dir / outputs["binary"] if outputs.get("binary") else None

    cfg = load_model_config()
    inference = run_inference(
        cfg,
        image_path,
        conf=threshold,
        dedupe_iou=0.8,
        save_annotated=True,
    )
    infer_ref = f"{inference['dataset']}/infer/{inference['run_id']}"
    transcribe = transcribe_run(
        infer_ref,
        preferred_phrases=preferred_phrases or None,
    )
    trans_payload = fileio.read_json(transcribe.json_path)
    trans_images = trans_payload.get("images") or []
    if not trans_images or not isinstance(trans_images[0], dict):
        raise OdpError("转写结果中没有图片记录")
    image_record = trans_images[0]

    proofread = create_proofread(transcribe.run_ref)
    infer_images = inference["payload"].get("images") or []
    infer_image = infer_images[0] if infer_images and isinstance(infer_images[0], dict) else {}
    detections = infer_image.get("detections")
    if not isinstance(detections, list):
        detections = []
    annotated_rel = infer_image.get("annotated")
    annotated_src = Path(inference["run_dir"]) / annotated_rel if annotated_rel else None
    return {
        "preprocess_ref": preprocess.run_ref,
        "infer_ref": infer_ref,
        "transcribe_ref": transcribe.run_ref,
        "proofread_ref": proofread.run_ref,
        "image_record": image_record,
        "detections": detections,
        "annotated_src": annotated_src,
        "enhanced_src": enhanced_src,
        "binary_src": binary_src,
    }


def _mark_failed(recognition_id: int, message: str, db_path: Path | None) -> None:
    try:
        with db.db_session(db_path) as connection:
            connection.execute(
                "UPDATE recognitions SET status = 'failed', error_message = ?, updated_at = ? WHERE id = ?",
                (message[:2000], db.utc_now(), recognition_id),
            )
            connection.commit()
    except Exception:
        logger.exception("标记识别失败状态时出错，recognition_id=%s", recognition_id)


def _fetch_row(connection: Any, recognition_id: int) -> dict[str, Any]:
    row = connection.execute(
        """
        SELECT r.*, s.name AS student_name, s.class_name AS student_class,
               u.display_name AS creator_name
        FROM recognitions r
        LEFT JOIN students s ON s.id = r.student_id
        LEFT JOIN users u ON u.id = r.created_by
        WHERE r.id = ?
        """,
        (recognition_id,),
    ).fetchone()
    if row is None:
        raise NotFoundError("识别记录不存在")
    return dict(row)


def _get_row(recognition_id: int, db_path: Path | None) -> dict[str, Any]:
    with db.db_session(db_path) as connection:
        return _fetch_row(connection, recognition_id)


def _media_url(recognition_id: int, kind: str, relative: str | None) -> str | None:
    if not relative:
        return None
    return f"/api/recognitions/{recognition_id}/media/{kind}"


def recognition_public(row: dict[str, Any]) -> dict[str, Any]:
    """把识别记录行转换为接口返回结构。"""
    result = _json_loads(row.get("result_json"), {}) or {}
    quality = _json_loads(row.get("quality_json"), {}) or {}
    lines = result.get("lines") if isinstance(result.get("lines"), list) else []
    stats = (
        result.get("stats") if isinstance(result.get("stats"), dict) else recognition_stats(lines)
    )
    student = None
    if row.get("student_id") is not None and row.get("student_name"):
        student = {
            "id": row["student_id"],
            "name": row["student_name"],
            "class_name": row.get("student_class") or "",
        }
    return {
        "id": row["id"],
        "title": row["title"],
        "original_filename": row["original_filename"],
        "width": result.get("width"),
        "height": result.get("height"),
        "status": row["status"],
        "review_status": row["review_status"],
        "student": student,
        "threshold": row["threshold"],
        "use_textbook": bool(row["use_textbook"]),
        "textbook_id": row.get("textbook_id"),
        "note": row.get("note") or "",
        "error_message": row.get("error_message"),
        "quality": quality,
        "runs": {
            "preprocess": row.get("preprocess_ref"),
            "infer": row.get("infer_ref"),
            "transcribe": row.get("transcribe_ref"),
            "proofread": row.get("proofread_ref"),
            "reviewed": row.get("reviewed_ref"),
        },
        "images": {
            "original": _media_url(row["id"], "original", row.get("image_path")),
            "annotated": _media_url(row["id"], "annotated", row.get("annotated_path")),
            "enhanced": _media_url(row["id"], "enhanced", row.get("enhanced_path")),
            "binary": _media_url(row["id"], "binary", row.get("binary_path")),
        },
        "lines": lines,
        "summary": stats,
        "created_by": {"id": row["created_by"], "display_name": row.get("creator_name") or ""},
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def recognition_summary(row: dict[str, Any]) -> dict[str, Any]:
    """列表卡片所需的识别摘要。"""
    result = _json_loads(row.get("result_json"), {}) or {}
    lines = result.get("lines") if isinstance(result.get("lines"), list) else []
    stats = (
        result.get("stats") if isinstance(result.get("stats"), dict) else recognition_stats(lines)
    )
    student = None
    if row.get("student_id") is not None and row.get("student_name"):
        student = {
            "id": row["student_id"],
            "name": row["student_name"],
            "class_name": row.get("student_class") or "",
        }
    return {
        "id": row["id"],
        "title": row["title"],
        "original_filename": row["original_filename"],
        "status": row["status"],
        "review_status": row["review_status"],
        "student": student,
        "threshold": row["threshold"],
        "use_textbook": bool(row["use_textbook"]),
        "textbook_id": row.get("textbook_id"),
        "summary": stats,
        "images": {
            "original": _media_url(row["id"], "original", row.get("image_path")),
            "annotated": _media_url(row["id"], "annotated", row.get("annotated_path")),
        },
        "error_message": row.get("error_message"),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _like_pattern(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def list_recognitions(
    *,
    q: str | None = None,
    student_id: int | None = None,
    status: str | None = None,
    review_status: str | None = None,
    limit: int = 50,
    offset: int = 0,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """按标题、学生、状态筛选识别记录，按新到旧分页返回。"""
    if status not in (None, "processing", "completed", "failed"):
        raise InvalidInputError("status 只能是 processing、completed 或 failed")
    if review_status not in (None, "auto", "reviewed"):
        raise InvalidInputError("review_status 只能是 auto 或 reviewed")
    if limit < 1 or limit > 200:
        raise InvalidInputError("limit 必须在 1 到 200 之间")
    if offset < 0:
        raise InvalidInputError("offset 不能为负数")
    conditions: list[str] = []
    params: list[Any] = []
    if q and q.strip():
        pattern = _like_pattern(q.strip())
        conditions.append(
            "(r.title LIKE ? ESCAPE '\\' OR r.original_filename LIKE ? ESCAPE '\\' "
            "OR COALESCE(s.name, '') LIKE ? ESCAPE '\\' OR COALESCE(s.class_name, '') LIKE ? ESCAPE '\\')"
        )
        params.extend([pattern, pattern, pattern, pattern])
    if student_id is not None:
        conditions.append("r.student_id = ?")
        params.append(student_id)
    if status is not None:
        conditions.append("r.status = ?")
        params.append(status)
    if review_status is not None:
        conditions.append("r.review_status = ?")
        params.append(review_status)
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    with db.db_session(db_path) as connection:
        total_row = connection.execute(
            f"""
            SELECT COUNT(*) AS total
            FROM recognitions r
            LEFT JOIN students s ON s.id = r.student_id
            {where}
            """,
            params,
        ).fetchone()
        rows = connection.execute(
            f"""
            SELECT r.*, s.name AS student_name, s.class_name AS student_class,
                   u.display_name AS creator_name
            FROM recognitions r
            LEFT JOIN students s ON s.id = r.student_id
            LEFT JOIN users u ON u.id = r.created_by
            {where}
            ORDER BY r.id DESC
            LIMIT ? OFFSET ?
            """,
            [*params, limit, offset],
        ).fetchall()
    return {
        "items": [recognition_summary(dict(row)) for row in rows],
        "total": int(total_row["total"]) if total_row else 0,
        "limit": limit,
        "offset": offset,
    }


def get_recognition(recognition_id: int, *, db_path: Path | None = None) -> dict[str, Any]:
    """返回单条识别详情（含行级文本、图片地址、运行引用）。"""
    return recognition_public(_get_row(recognition_id, db_path))


def create_recognition(
    *,
    image_bytes: bytes,
    filename: str,
    created_by: int,
    title: str | None = None,
    student_id: int | None = None,
    threshold: float | None = None,
    use_textbook: bool = True,
    textbook_id: int | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """校验上传图片、执行真实识别流水线并保存结果。"""
    suffix = _validate_upload(image_bytes, filename)
    clean_title = _validate_title(title, Path(filename).stem)
    original_filename = Path(filename).name[:255]
    quality = _preflight_quality(image_bytes, suffix)
    with db.db_session(db_path) as connection:
        threshold_value, threshold_source = resolve_threshold(connection, threshold)
        if student_id is not None:
            _get_student(connection, student_id)
        phrases, recorded_textbook_id, _used_ids = phrases_for_recognition(
            connection,
            created_by,
            use_textbook=bool(use_textbook),
            textbook_id=textbook_id,
        )
    upload_name = f"{uuid.uuid4().hex}{suffix}"
    upload_path = db.var_api_dir() / "uploads" / upload_name
    upload_path.parent.mkdir(parents=True, exist_ok=True)
    fileio.atomic_write_bytes(upload_path, image_bytes)
    image_rel = upload_path.relative_to(db.var_api_dir()).as_posix()
    now = db.utc_now()
    try:
        with db.db_session(db_path) as connection:
            cursor = connection.execute(
                """
                INSERT INTO recognitions (
                    student_id, title, original_filename, image_path, status, review_status,
                    threshold, use_textbook, textbook_id, quality_json, created_by, updated_by,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, 'processing', 'auto', ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    student_id,
                    clean_title,
                    original_filename,
                    image_rel,
                    threshold_value,
                    1 if use_textbook else 0,
                    recorded_textbook_id,
                    json.dumps(quality, ensure_ascii=False),
                    created_by,
                    created_by,
                    now,
                    now,
                ),
            )
            recognition_id = int(cursor.lastrowid)
            connection.commit()
    except Exception:
        upload_path.unlink(missing_ok=True)
        raise

    try:
        pipeline = _execute_pipeline(
            upload_path,
            threshold=threshold_value,
            preferred_phrases=phrases,
        )
        lines = build_recognition_lines(
            pipeline["image_record"],
            detections=pipeline.get("detections"),
        )
        stats = recognition_stats(lines)
        media_dir = db.var_api_dir() / "recognitions" / str(recognition_id)
        annotated_path = _copy_media(pipeline["annotated_src"], media_dir / "annotated.jpg")
        enhanced_path = _copy_media(pipeline["enhanced_src"], media_dir / "enhanced.jpg")
        binary_path = _copy_media(pipeline["binary_src"], media_dir / "binary.jpg")
        result = {
            "image_id": pipeline["image_record"].get("id"),
            "width": pipeline["image_record"].get("width"),
            "height": pipeline["image_record"].get("height"),
            "lines": lines,
            "stats": stats,
            "preferred_phrases_count": len(phrases),
            "threshold_source": threshold_source,
        }
        with db.db_session(db_path) as connection:
            connection.execute(
                """
                UPDATE recognitions
                SET status = 'completed', annotated_path = ?, enhanced_path = ?, binary_path = ?,
                    preprocess_ref = ?, infer_ref = ?, transcribe_ref = ?, proofread_ref = ?,
                    result_json = ?, error_message = NULL, updated_at = ?
                WHERE id = ?
                """,
                (
                    annotated_path,
                    enhanced_path,
                    binary_path,
                    pipeline["preprocess_ref"],
                    pipeline["infer_ref"],
                    pipeline["transcribe_ref"],
                    pipeline["proofread_ref"],
                    json.dumps(result, ensure_ascii=False),
                    db.utc_now(),
                    recognition_id,
                ),
            )
            connection.commit()
    except WebError as exc:
        _mark_failed(recognition_id, exc.message, db_path)
        raise
    except OdpError as exc:
        _mark_failed(recognition_id, exc.message, db_path)
        raise RecognitionFailedError(
            f"识别失败：{exc.message}",
            hint=exc.hint,
            extra={"recognition_id": recognition_id},
        ) from exc
    except Exception as exc:
        logger.exception("识别流程失败，recognition_id=%s", recognition_id)
        _mark_failed(recognition_id, "识别流程发生内部错误", db_path)
        raise RecognitionFailedError(
            "识别流程发生内部错误，已记录失败状态",
            hint="请查看服务端日志后重试",
            extra={"recognition_id": recognition_id},
        ) from exc
    return get_recognition(recognition_id, db_path=db_path)


def _normalize_note(value: Any) -> str:
    if not isinstance(value, str):
        raise InvalidInputError("备注必须是文本")
    if len(value) > MAX_NOTE_LENGTH:
        raise InvalidInputError(f"备注不能超过 {MAX_NOTE_LENGTH} 个字符")
    return value.strip()


def _apply_lines(lines: list[dict[str, Any]], submitted: list[Any]) -> tuple[bool, bool]:
    """校验并合并行文本修改，返回 (内容是否变化, 是否有行被修改)。"""
    existing = {
        int(line["line"]): line for line in lines if isinstance(line, dict) and "line" in line
    }
    seen: set[int] = set()
    content_changed = False
    any_changed = False
    for item in submitted:
        if not isinstance(item, dict):
            raise InvalidInputError("lines 中的每一项必须是包含 line 和 text 的对象")
        line_no = item.get("line")
        if isinstance(line_no, bool) or not isinstance(line_no, int):
            raise InvalidInputError("行号必须是整数")
        if line_no not in existing:
            raise InvalidInputError(f"提交了不存在的行号：{line_no}")
        if line_no in seen:
            raise InvalidInputError(f"第 {line_no} 行重复提交")
        seen.add(line_no)
        text = item.get("text")
        if not isinstance(text, str):
            raise InvalidInputError(f"第 {line_no} 行文本必须是字符串")
        if "\n" in text or "\r" in text:
            raise InvalidInputError(f"第 {line_no} 行不能包含换行符")
        if len(text) > MAX_LINE_LENGTH:
            raise InvalidInputError(f"第 {line_no} 行不能超过 {MAX_LINE_LENGTH} 个字符")
        line = existing[line_no]
        if text != line.get("text"):
            content_changed = True
        line["text"] = text
        line["changed"] = text != line.get("original")
        any_changed = any_changed or bool(line["changed"])
    if submitted and not any_changed:
        # 若已有修改被全部改回原文，保留 changed=False 的准确状态。
        pass
    return content_changed, any_changed


def _write_reviewed_run(row: dict[str, Any], lines: list[dict[str, Any]], note: str) -> str | None:
    """尝试把 Web 校对结果写入阶段 3 reviewed 运行；失败只记日志，不阻塞保存。"""
    proofread_ref = row.get("proofread_ref")
    if not proofread_ref:
        return None
    parts = str(proofread_ref).split("/")
    if len(parts) != 3 or parts[1] != "proofread":
        return None
    sheet_path = paths.runs_dir() / parts[0] / "proofread" / parts[2] / "proofread.json"
    if not sheet_path.is_file():
        logger.warning("校对稿不存在，跳过 reviewed 运行：%s", sheet_path)
        return None
    tmp_dir = db.var_api_dir() / "tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = tmp_dir / f"review-{uuid.uuid4().hex}.json"
    try:
        sheet = fileio.read_json(sheet_path)
        images = sheet.get("images") if isinstance(sheet, dict) else None
        if not isinstance(images, list) or not images:
            return None
        first = images[0]
        by_line = {int(line["line"]): line["text"] for line in lines if isinstance(line, dict)}
        edited_lines = []
        for line in first.get("lines") or []:
            edited_lines.append(
                {
                    "line": line["line"],
                    "text": by_line.get(int(line["line"]), line["text"]),
                }
            )
        first["lines"] = edited_lines
        first["text"] = "\n".join(item["text"] for item in edited_lines)
        first["notes"] = note
        fileio.write_json(tmp_path, sheet)
        reviewed = apply_proofread(str(proofread_ref), tmp_path)
        return reviewed.run_ref
    except OdpError as exc:
        logger.warning("保存 reviewed 运行失败（已保留 Web 校对结果）：%s", exc)
        return None
    except Exception:
        logger.exception("保存 reviewed 运行时发生异常（已保留 Web 校对结果）")
        return None
    finally:
        tmp_path.unlink(missing_ok=True)


def update_recognition(
    recognition_id: int,
    payload: dict[str, Any],
    *,
    user_id: int,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """保存人工校对（行文本、备注、标记已校对），并生成 reviewed 运行。"""
    row = _get_row(recognition_id, db_path)
    if row["status"] != "completed":
        raise ConflictError("只有识别完成的记录才能校对", hint="请等待识别完成或重新识别")
    result = _json_loads(row.get("result_json"), {}) or {}
    lines = result.get("lines") if isinstance(result.get("lines"), list) else []
    if not lines:
        raise ConflictError("该记录没有可编辑的转写行")
    submitted_lines = payload.get("lines")
    note_provided = "note" in payload
    note = row.get("note") or ""
    if note_provided:
        note = "" if payload.get("note") is None else _normalize_note(payload.get("note"))
    if submitted_lines is not None:
        if not isinstance(submitted_lines, list):
            raise InvalidInputError("lines 必须是数组")
        content_changed, _any_changed = _apply_lines(lines, submitted_lines)
    else:
        content_changed = False
    mark_reviewed = bool(payload.get("mark_reviewed", False))
    if submitted_lines is None and not note_provided and not mark_reviewed:
        raise InvalidInputError("没有可保存的修改", hint="请修改至少一行文本、备注，或标记为已校对")
    if mark_reviewed:
        review_status = "reviewed"
    elif content_changed:
        review_status = "auto"
    else:
        review_status = row["review_status"]
    stats = recognition_stats(lines)
    result["lines"] = lines
    result["stats"] = stats
    reviewed_ref = row.get("reviewed_ref")
    if content_changed or mark_reviewed:
        reviewed_ref = _write_reviewed_run(row, lines, note) or reviewed_ref
    with db.db_session(db_path) as connection:
        connection.execute(
            """
            UPDATE recognitions
            SET result_json = ?, note = ?, review_status = ?, reviewed_ref = ?,
                updated_by = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                json.dumps(result, ensure_ascii=False),
                note,
                review_status,
                reviewed_ref,
                user_id,
                db.utc_now(),
                recognition_id,
            ),
        )
        connection.commit()
    return get_recognition(recognition_id, db_path=db_path)


def rerun_recognition(
    recognition_id: int,
    *,
    user_id: int,
    threshold: float | None = None,
    use_textbook: bool | None = None,
    textbook_id: int | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """用同一张原图、新的阈值或教材设置重新识别，生成一条新记录。"""
    row = _get_row(recognition_id, db_path)
    if row["status"] == "processing":
        raise ConflictError("原识别尚未完成，不能重新识别")
    image_path = resolve_media_path(row["image_path"])
    image_bytes = fileio.read_bytes(image_path)
    suffix = image_path.suffix.lower() or ".jpg"
    title_base = row["title"]
    suffix_title = "（重识别）"
    if len(title_base) + len(suffix_title) > MAX_TITLE_LENGTH:
        title_base = title_base[: MAX_TITLE_LENGTH - len(suffix_title)]
    effective_use_textbook = row["use_textbook"] if use_textbook is None else bool(use_textbook)
    effective_textbook = row.get("textbook_id") if textbook_id is None else textbook_id
    return create_recognition(
        image_bytes=image_bytes,
        filename=f"{Path(row['original_filename']).stem or 'image'}{suffix}",
        created_by=user_id,
        title=f"{title_base}{suffix_title}",
        student_id=row.get("student_id"),
        threshold=threshold,
        use_textbook=bool(effective_use_textbook),
        textbook_id=effective_textbook,
        db_path=db_path,
    )


def resolve_media_path(relative: str | None) -> Path:
    """把数据库中的相对媒体路径安全解析为 var/api 下的绝对路径。"""
    if not relative:
        raise NotFoundError("图片不存在")
    root = db.var_api_dir().resolve()
    rel_text = str(relative).replace("\\", "/")
    if rel_text.startswith("/") or ".." in Path(rel_text).parts:
        raise NotFoundError("图片不存在")
    candidate = (root / rel_text).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise NotFoundError("图片不存在") from exc
    if not candidate.is_file():
        raise NotFoundError("图片不存在")
    return candidate


def recognition_media_path(recognition_id: int, kind: str, *, db_path: Path | None = None) -> Path:
    """返回识别记录某类媒体（original/annotated/enhanced/binary）的路径。"""
    if kind not in MEDIA_FILES:
        raise NotFoundError("图片不存在")
    row = _get_row(recognition_id, db_path)
    column = MEDIA_FILES[kind][0]
    return resolve_media_path(row.get(column))
