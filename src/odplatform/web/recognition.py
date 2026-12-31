"""新流程识别服务：上传图片、质量预检、凸点检测、网格识别、人工校对与示例数据。"""

from __future__ import annotations

import json
import logging
import shutil
import threading
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from odplatform.braille import dot_runtime
from odplatform.braille.pipeline import analyze_image_quality, recognize_image, render_annotation
from odplatform.common.errors import OdpError
from odplatform.common.fileio import atomic_write_bytes
from odplatform.web import db
from odplatform.web import settings as settings_service
from odplatform.web.errors import (
    InvalidInputError,
    NotFoundError,
    PayloadTooLargeError,
    RecognitionFailedError,
    ServiceUnavailableError,
)
from odplatform.web.exporting import _token_display

logger = logging.getLogger(__name__)

MAX_UPLOAD_BYTES = 20 * 1024 * 1024
ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
_seed_lock = threading.Lock()


def _records_root() -> Path:
    """上传原图与标注图的保存根目录：``<工作区>/var/api/recognitions``。"""
    return db.var_api_dir() / "recognitions"


def _record_dir(recognition_id: int) -> Path:
    return _records_root() / str(recognition_id)


def _decode_image(image_bytes: bytes, filename: str) -> np.ndarray:
    """校验扩展名与图片可解码性，并解码为 BGR 数组。"""
    if len(image_bytes) > MAX_UPLOAD_BYTES:
        raise PayloadTooLargeError("图片超过 20 MB 限制", hint="请压缩图片或降低拍照分辨率后重试")
    if not image_bytes:
        raise InvalidInputError("上传的图片为空", hint="请选择有效的盲文图片")
    extension = Path(filename).suffix.lower()
    if extension not in ALLOWED_EXTENSIONS:
        raise InvalidInputError(
            f"不支持的图片格式：{extension or '未知'}",
            hint="请上传 JPG、PNG、BMP 或 WEBP 图片",
        )
    buffer = np.frombuffer(image_bytes, dtype=np.uint8)
    image = cv2.imdecode(buffer, cv2.IMREAD_COLOR)
    if image is None or image.size == 0:
        raise InvalidInputError("图片无法解码", hint="请确认文件是未损坏的 JPG/PNG/BMP/WEBP 图片")
    if min(image.shape[:2]) < 16:
        raise InvalidInputError("图片尺寸过小", hint="请上传完整的盲文页面照片")
    return image


def _dump_json(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False)


def _row_to_public(row: Any, *, include_result: bool) -> dict[str, Any]:
    """把识别记录行转成 API 响应；大字段按需解析。"""
    data = dict(row)
    result: dict[str, Any] | None = None
    if include_result and data.pop("result_json", None):
        raw = row["result_json"]
        try:
            result = json.loads(raw) if isinstance(raw, str) else None
        except json.JSONDecodeError:
            result = None
    else:
        data.pop("result_json", None)
    quality: dict[str, Any] = {}
    raw_quality = data.pop("quality_json", None)
    if raw_quality:
        try:
            parsed = json.loads(raw_quality) if isinstance(raw_quality, str) else raw_quality
            quality = parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            quality = {}
    data["image_path"] = f"/api/recognitions/{data['id']}/media/original"
    data["annotated_path"] = f"/api/recognitions/{data['id']}/media/annotated"
    data["image_url"] = data["image_path"]
    data["annotated_url"] = data["annotated_path"]
    prepared_url = f"/api/recognitions/{data['id']}/media/preprocessed"
    data["preprocessed_path"] = (
        prepared_url if (_record_dir(int(data["id"])) / "preprocessed.png").is_file() else None
    )
    data["preprocessed_url"] = data["preprocessed_path"]
    data["proofread"] = bool(data.get("proofread", 0))
    data["quality"] = quality
    if include_result:
        data["result"] = result or {}
        original_quality = (result or {}).get("quality")
        if original_quality and not quality:
            data["quality"] = original_quality
    return data


def create_recognition(
    *,
    image_bytes: bytes,
    filename: str,
    user_id: int,
    title: str | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """上传图片并同步完成质量检查、凸点检测、网格拟合、解码与标注图生成。"""
    image = _decode_image(image_bytes, filename)
    clean_title = (title or Path(filename).stem or "盲文图片").strip()[:120] or "盲文图片"
    try:
        detector = dot_runtime.get_detector()
    except OdpError as exc:
        raise ServiceUnavailableError(
            f"凸点模型不可用：{exc.message}",
            hint=exc.hint or "请先训练并导出凸点模型到 models/dsbi_dots/braille-dots/",
        ) from exc
    current_settings = settings_service.read_settings(db_path)
    now = db.utc_now()
    extension = Path(filename).suffix.lower()
    with db.db_session(db_path) as connection:
        cursor = connection.execute(
            "INSERT INTO recognitions(user_id, title, original_filename, image_path, status, "
            "conf_threshold, iou_threshold, max_detections, row_pitch, col_pitch, created_at, updated_at) "
            "VALUES (?, ?, ?, '', 'processing', ?, ?, ?, ?, ?, ?, ?)",
            (
                user_id,
                clean_title,
                Path(filename).name[:255],
                current_settings["conf_threshold"],
                current_settings["iou_threshold"],
                current_settings["max_detections"],
                current_settings["row_pitch"],
                current_settings["col_pitch"],
                now,
                now,
            ),
        )
        recognition_id = int(cursor.lastrowid)
    record_dir = _record_dir(recognition_id)
    record_dir.mkdir(parents=True, exist_ok=True)
    original_path = record_dir / f"original{extension}"
    annotated_path = record_dir / "annotated.png"
    preprocessed_path = record_dir / "preprocessed.png"
    try:
        atomic_write_bytes(original_path, image_bytes)
        _quality, prepared_gray, _angle, _matrix = analyze_image_quality(image)
        ok, prepared_buffer = cv2.imencode(".png", prepared_gray)
        if not ok:
            raise RuntimeError("无法编码预处理图")
        atomic_write_bytes(preprocessed_path, prepared_buffer.tobytes())
        result = recognize_image(
            image,
            detector,
            conf_threshold=current_settings["conf_threshold"],
            iou_threshold=current_settings["iou_threshold"],
            max_detections=current_settings["max_detections"],
            row_pitch=current_settings["row_pitch"] or None,
            col_pitch=current_settings["col_pitch"] or None,
        )
        annotated = render_annotation(image, result)
        ok, buffer = cv2.imencode(".png", annotated)
        if not ok:
            raise RuntimeError("无法编码标注图")
        atomic_write_bytes(annotated_path, buffer.tobytes())
        stats = result.get("stats", {})
        quality = result.get("quality", {})
        tokens = result.get("tokens", [])
        done_at = db.utc_now()
        with db.db_session(db_path) as connection:
            connection.execute(
                "UPDATE recognitions SET image_path = ?, annotated_path = ?, status = 'completed', "
                "dot_count = ?, cell_count = ?, line_count = ?, suspected_count = ?, warning_count = ?, "
                "pinyin = ?, text = ?, result_json = ?, quality_json = ?, error_message = NULL, updated_at = ? "
                "WHERE id = ?",
                (
                    str(original_path),
                    str(annotated_path),
                    int(stats.get("dot_count", 0)),
                    int(stats.get("cell_count", 0)),
                    int(stats.get("line_count", 0)),
                    int(stats.get("suspected_missing_slots", 0)),
                    len(quality.get("issues", [])),
                    str(result.get("pinyin") or ""),
                    str(
                        result.get("text")
                        or " ".join(_token_display(t) for t in tokens if _token_display(t) != "□")
                    ),
                    _dump_json(result),
                    _dump_json(quality),
                    done_at,
                    recognition_id,
                ),
            )
        return get_recognition(recognition_id, db_path=db_path)
    except OdpError as exc:
        _mark_failed(recognition_id, exc.message, db_path=db_path)
        raise RecognitionFailedError(
            f"识别失败：{exc.message}", hint=exc.hint or "请检查图片后重试"
        ) from exc
    except Exception as exc:
        logger.exception("识别流水线异常：record=%s", recognition_id)
        _mark_failed(recognition_id, f"内部错误：{exc}", db_path=db_path)
        raise RecognitionFailedError(
            "识别流水线执行失败", hint="请查看服务端日志，或换一张更清晰的盲文图片重试"
        ) from exc


def _mark_failed(recognition_id: int, message: str, *, db_path: Path | None = None) -> None:
    """把识别记录标记为 failed 并写入错误说明。"""
    try:
        with db.db_session(db_path) as connection:
            connection.execute(
                "UPDATE recognitions SET status = 'failed', error_message = ?, updated_at = ? WHERE id = ?",
                (message[:500], db.utc_now(), recognition_id),
            )
    except Exception:
        logger.exception("写入失败状态出错：record=%s", recognition_id)


def list_recognitions(
    *,
    q: str | None = None,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """分页列出识别记录，可按标题/文件名搜索与状态筛选。"""
    conditions: list[str] = []
    params: list[Any] = []
    if q and q.strip():
        conditions.append("(title LIKE ? OR original_filename LIKE ?)")
        like = f"%{q.strip()}%"
        params.extend([like, like])
    if status and status.strip():
        conditions.append("status = ?")
        params.append(status.strip())
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    with db.db_session(db_path) as connection:
        total_row = connection.execute(
            f"SELECT COUNT(*) AS total FROM recognitions {where}", params
        ).fetchone()
        rows = connection.execute(
            f"SELECT id, user_id, title, original_filename, image_path, annotated_path, status, "
            f"dot_count, cell_count, line_count, suspected_count, warning_count, pinyin, text, "
            f"quality_json, error_message, conf_threshold, iou_threshold, max_detections, row_pitch, "
            f"col_pitch, proofread, proofread_at, created_at, updated_at "
            f"FROM recognitions {where} ORDER BY id DESC LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ).fetchall()
    return {
        "items": [_row_to_public(row, include_result=False) for row in rows],
        "total": int(total_row["total"]) if total_row else 0,
        "limit": limit,
        "offset": offset,
    }


def _fetch_row(recognition_id: int, db_path: Path | None = None) -> Any:
    with db.db_session(db_path) as connection:
        row = connection.execute(
            "SELECT * FROM recognitions WHERE id = ?", (recognition_id,)
        ).fetchone()
    if row is None:
        raise NotFoundError("识别记录不存在")
    return row


def get_recognition(recognition_id: int, *, db_path: Path | None = None) -> dict[str, Any]:
    """返回一条识别记录的完整详情（含凸点、盲符格、token、候选字与质量报告）。"""
    return _row_to_public(_fetch_row(recognition_id, db_path), include_result=True)


def update_recognition(
    recognition_id: int,
    payload: dict[str, Any],
    *,
    user_id: int,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """保存人工校对：按 token 修改拼音/文本/常用字点选，可同时标记已校对。"""
    row = _fetch_row(recognition_id, db_path)
    try:
        result = json.loads(row["result_json"]) if row["result_json"] else {}
    except json.JSONDecodeError as exc:
        raise InvalidInputError("识别结果已损坏，无法保存校对") from exc
    tokens = result.get("tokens") or []
    for edit in payload.get("token_edits", []):
        index = int(edit["index"])
        if index < 0 or index >= len(tokens):
            raise InvalidInputError(f"token 序号越界：{index}", hint="请刷新页面后重试")
        token = tokens[index]
        if "pinyin" in edit and edit["pinyin"] is not None:
            token["pinyin"] = str(edit["pinyin"]).strip()[:64]
        if "text" in edit and edit["text"] is not None:
            token["text"] = str(edit["text"]).strip()[:64]
        if "selected_char" in edit and edit["selected_char"] is not None:
            token["selected_char"] = str(edit["selected_char"]).strip()[:8]
    result["tokens"] = tokens
    pinyin_text = " ".join(str(t.get("pinyin")) for t in tokens if t.get("pinyin"))
    display_text = " ".join(_token_display(t) for t in tokens if _token_display(t) != "□")
    result["pinyin"] = pinyin_text
    result["text"] = display_text
    title = payload.get("title")
    mark_value = payload.get("mark_proofread")
    now = db.utc_now()
    with db.db_session(db_path) as connection:
        existing = connection.execute(
            "SELECT title, proofread, proofread_at FROM recognitions WHERE id = ?",
            (recognition_id,),
        ).fetchone()
        new_title = (
            str(title).strip()[:120]
            if title is not None and str(title).strip()
            else existing["title"]
        )
        if mark_value is True:
            proofread = 1
            proofread_at = now
        elif mark_value is False:
            proofread = 0
            proofread_at = None
        else:
            proofread = int(existing["proofread"])
            proofread_at = existing["proofread_at"]
        connection.execute(
            "UPDATE recognitions SET title = ?, pinyin = ?, text = ?, result_json = ?, "
            "proofread = ?, proofread_at = ?, updated_at = ? WHERE id = ?",
            (
                new_title,
                pinyin_text,
                display_text,
                _dump_json(result),
                proofread,
                proofread_at,
                now,
                recognition_id,
            ),
        )
    return get_recognition(recognition_id, db_path=db_path)


def rerun_recognition(
    recognition_id: int, *, user_id: int, db_path: Path | None = None
) -> dict[str, Any]:
    """用原图和当前系统参数重新识别，生成一条新记录。"""
    row = _fetch_row(recognition_id, db_path)
    image_path = Path(str(row["image_path"] or ""))
    if not image_path.is_file():
        raise NotFoundError("原图文件不存在，无法重新识别", hint="请重新上传图片")
    original_bytes = image_path.read_bytes()
    base_title = str(row["title"] or Path(str(row["original_filename"])).stem)
    return create_recognition(
        image_bytes=original_bytes,
        filename=str(row["original_filename"]),
        user_id=user_id,
        title=f"{base_title}（重新识别）"[:120],
        db_path=db_path,
    )


def delete_recognition(recognition_id: int, *, db_path: Path | None = None) -> dict[str, Any]:
    """删除一条识别记录及其原图/标注图目录。"""
    _fetch_row(recognition_id, db_path)
    with db.db_session(db_path) as connection:
        connection.execute("DELETE FROM recognitions WHERE id = ?", (recognition_id,))
    directory = _record_dir(recognition_id)
    root = _records_root().resolve()
    if directory.exists() and directory.resolve().is_relative_to(root):
        shutil.rmtree(directory, ignore_errors=True)
    return {"deleted": True, "id": recognition_id}


def recognition_media_path(recognition_id: int, kind: str, *, db_path: Path | None = None) -> Path:
    """取得原图、预处理图或标注图路径，并确保不会越出该记录的目录。"""
    row = _fetch_row(recognition_id, db_path)
    record_root = _record_dir(recognition_id).resolve()
    if kind in {"original", "image"}:
        field = "image_path"
    elif kind in {"annotated", "annotation"}:
        field = "annotated_path"
    elif kind in {"preprocessed", "preprocess"}:
        path = _record_dir(recognition_id) / "preprocessed.png"
        if not path.is_file() or not path.resolve().is_relative_to(record_root):
            raise NotFoundError(
                "预处理图不存在",
                hint="该记录可能由旧版本生成，请重新识别以生成灰度纠偏预处理图",
            )
        return path
    else:
        raise NotFoundError("不存在的媒体类型", hint="可选 original、preprocessed 或 annotated")
    raw = row[field]
    if not raw:
        raise NotFoundError("该记录没有对应的图片")
    path = Path(str(raw))
    if not path.is_file() or not path.resolve().is_relative_to(record_root):
        raise NotFoundError("图片文件不存在")
    return path


def count_recognitions(db_path: Path | None = None) -> int:
    """返回识别记录总数。"""
    with db.db_session(db_path) as connection:
        row = connection.execute("SELECT COUNT(*) AS total FROM recognitions").fetchone()
    return int(row["total"]) if row else 0


def ensure_examples(db_path: Path | None = None) -> int:
    """首次使用时用随仓库提供的示例盲文图生成两条示例记录；失败不阻断服务。"""
    with _seed_lock:
        with db.db_session(db_path) as connection:
            seeded = db.get_setting(connection, "examples_seeded")
            if seeded == "1":
                return 0
            existing = int(
                connection.execute("SELECT COUNT(*) AS total FROM recognitions").fetchone()["total"]
            )
            admin_row = connection.execute(
                "SELECT id FROM users WHERE role = 'admin' ORDER BY id LIMIT 1"
            ).fetchone()
        if existing > 0 or admin_row is None or not dot_runtime.model_available():
            return 0
        from odplatform.common import paths

        demo_dir = paths.get_workspace() / "models" / dot_runtime.MODEL_DATASET / "demo"
        candidates = (
            sorted(p for p in demo_dir.glob("*") if p.suffix.lower() in {".jpg", ".jpeg", ".png"})
            if demo_dir.is_dir()
            else []
        )
        if not candidates:
            return 0
        created = 0
        for image_path in candidates[:2]:
            try:
                create_recognition(
                    image_bytes=image_path.read_bytes(),
                    filename=image_path.name,
                    user_id=int(admin_row["id"]),
                    title=f"示例：{image_path.stem}",
                    db_path=db_path,
                )
                created += 1
            except Exception:
                logger.exception("生成示例识别记录失败：%s", image_path)
        if created > 0:
            with db.db_session(db_path) as connection:
                db.set_setting(connection, "examples_seeded", "1")
                connection.commit()
        return created
