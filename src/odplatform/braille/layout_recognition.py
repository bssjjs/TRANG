"""正面凸点版面的格识别：从格检测结果中筛出真实凸点行、恢复逐格点阵并解码。

手机或扫描仪拍摄的盲文正面会同时呈现前景凸点与背面压痕形成的内外层交错点阵。
格检测器对两层点阵都会给出较可信的候选框；本模块优先用凸点检测器对各候选格
“应有凸点槽位”的支持度筛出真实凸点行，不依赖页面照明方向；当凸点候选不足时
再退回按每行“上暗下亮”的成像极性筛选。随后把同行候选按水平点距排序并标记
词语间隔，凸点候选同时为每个槽位补充坐标、置信度与疑似漏点证据。

输出结构与 ``recognize_dots`` 保持一致，供 Web、导出与标注图共用。
"""

from __future__ import annotations

from typing import Any

import cv2
import numpy as np

from odplatform.braille.candidates import common_char_candidates
from odplatform.braille.decode import decode_detections
from odplatform.braille.dot_recognition import (
    DEFAULT_COL_PITCH,
    DEFAULT_ROW_PITCH,
    dots_from_cells,
)
from odplatform.braille.errors import BrailleError
from odplatform.data.dots import cell_dot_slots

#: 保留下来的正面凸点行必须满足的平均明暗极性上限（顶边减底边，负值表示上暗下亮）。
RAISED_ROW_POLARITY = -0.8
#: 一格候选的“应有槽位”中至少该比例被高置信凸点覆盖，才视为真实正面行。
ROW_DOT_SUPPORT = 0.5
#: 计算行凸点支持度时使用的凸点置信度下限，不随展示阈值变化。
ROW_DOT_CONFIDENCE = 0.25
#: 行内至少需要的候选框数量，用于排除零星噪声框。
MIN_ROW_CELLS = 4
#: 槽位局部对比度高于该值时，缺失的凸点更可能是真实漏检而非凸点模型漏检。
SUSPECT_SLOT_POLARITY = 10.0


def _row_polarity(gray: np.ndarray, box: list[float], *, inner_x: float = 0.25) -> float:
    """计算单个候选框内部的明暗极性：顶部窄条均值减底部窄条均值。"""
    height, width = gray.shape[:2]
    x1, y1, x2, y2 = [float(v) for v in box]
    bw = max(1.0, x2 - x1)
    left = max(0, min(width - 1, round(x1 + inner_x * bw)))
    right = max(left + 1, min(width, round(x2 - inner_x * bw)))
    top = max(0, min(height - 1, round(y1)))
    bottom = max(top + 1, min(height, round(y2)))
    patch = gray[top:bottom, left:right]
    if patch.shape[0] < 2:
        return 0.0
    band = max(1, round(0.28 * patch.shape[0]))
    return float(patch[:band].mean() - patch[-band:].mean())


def _slot_polarity(gray: np.ndarray, box: list[float]) -> float:
    """计算单个凸点槽位附近的局部明暗极性，用来判断是否有真实凸起迹象。"""
    return _row_polarity(gray, box, inner_x=0.15)


def _cluster_rows(items: list[dict[str, Any]], gap: float) -> list[list[dict[str, Any]]]:
    """按候选框中心 y 坐标把检测聚成行；相邻中心差超过 gap 即换行。"""
    ordered = sorted(items, key=lambda item: item["cy"])
    rows: list[list[dict[str, Any]]] = []
    for item in ordered:
        if not rows:
            rows.append([item])
            continue
        mean_y = float(np.mean([entry["cy"] for entry in rows[-1]]))
        if item["cy"] - mean_y > gap:
            rows.append([item])
        else:
            rows[-1].append(item)
    return rows


def _estimate_cell_pitch(xs: list[float], box_width: float) -> float:
    """由同一行候选框中心 x 的相邻差值估计正常格距（像素）。"""
    diffs = np.diff(np.asarray(xs, dtype=np.float64))
    if diffs.size == 0:
        return max(1.0, 1.15 * box_width)
    lower = 0.45 * box_width
    upper = 1.9 * box_width
    adjacent = diffs[(diffs >= lower) & (diffs <= upper)]
    if adjacent.size >= 2:
        return float(np.median(adjacent))
    positive = diffs[diffs > 1.0]
    if positive.size:
        return float(np.median(positive))
    return max(1.0, 1.15 * box_width)


def _extract_raised_rows(
    cell_detections: list[dict[str, Any]],
    gray: np.ndarray,
    dot_candidates: list[tuple[float, float, float]] | None = None,
) -> tuple[list[list[dict[str, Any]]], list[dict[str, Any]]]:
    """筛出正面凸点行；返回保留行及其余被排除的候选框。

    优先按候选格应有槽位被高置信凸点覆盖的比例选择，解决页面局部照明导致
    极性符号反转的问题；凸点候选缺失或整页都无法形成支持时退回极性规则。
    """
    items: list[dict[str, Any]] = []
    for det in cell_detections:
        box = det.get("box")
        mask = det.get("mask")
        if not isinstance(box, (list, tuple)) or len(box) != 4:
            continue
        if not isinstance(mask, int) or not 1 <= mask <= 63:
            continue
        x1, y1, x2, y2 = (float(v) for v in box)
        polarity = _row_polarity(gray, [x1, y1, x2, y2])
        items.append(
            {
                "box": [x1, y1, x2, y2],
                "mask": mask,
                "confidence": float(det.get("confidence", 0.0)),
                "cx": (x1 + x2) / 2.0,
                "cy": (y1 + y2) / 2.0,
                "width": x2 - x1,
                "height": y2 - y1,
                "polarity": polarity,
            }
        )
    if not items:
        return [], []
    median_height = float(np.median([item["height"] for item in items]))
    # 相邻点阵行的框中心通常只错开 10–16 像素，约为框高的 0.15–0.35 倍。
    rows = _cluster_rows(items, gap=max(3.0, 0.16 * median_height))
    eligible = [row for row in rows if len(row) >= MIN_ROW_CELLS]
    support_scores: dict[int, float] = {}
    if dot_candidates and eligible:
        dots = np.asarray(dot_candidates, dtype=np.float64)
        for row in eligible:
            present = supported = 0
            for entry in row:
                for slot in cell_dot_slots(entry["box"], entry["mask"], y_offset=-1.0):
                    if not slot["present"]:
                        continue
                    present += 1
                    sx1, sy1, sx2, sy2 = (float(v) for v in slot["box"])
                    sx = (sx1 + sx2) / 2.0
                    sy = (sy1 + sy2) / 2.0
                    radius = max(4.0, 0.24 * min(sx2 - sx1, sy2 - sy1))
                    near = (
                        (np.abs(dots[:, 0] - sx) <= radius)
                        & (np.abs(dots[:, 1] - sy) <= radius)
                        & (dots[:, 2] >= ROW_DOT_CONFIDENCE)
                    )
                    if near.any():
                        supported += 1
            if present:
                support_scores[id(row)] = supported / present
    use_dot_support = any(support_scores.get(id(row), 0.0) >= ROW_DOT_SUPPORT for row in eligible)
    kept: list[list[dict[str, Any]]] = []
    rejected: list[dict[str, Any]] = []
    for row in rows:
        mean_polarity = float(np.mean([item["polarity"] for item in row]))
        if len(row) < MIN_ROW_CELLS:
            rejected.extend(row)
            continue
        if use_dot_support:
            accepted = support_scores.get(id(row), 0.0) >= ROW_DOT_SUPPORT
        else:
            accepted = mean_polarity <= RAISED_ROW_POLARITY
        if accepted:
            kept.append(row)
        else:
            rejected.extend(row)
    return kept, rejected


def _decode_cells(cells_out: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], str, str]:
    """把逐格标签交给现行盲文规则解码，并补充常用字候选。"""
    if not cells_out:
        return [], "", ""
    decode_input = [
        {
            "label": cell["label"],
            "line": cell["line"],
            "gap_before": cell["gap_before"],
            "suspicious": cell["status"] == "suspect_missing",
            "reasons": list(cell["reasons"]),
        }
        for cell in cells_out
    ]
    decoded = decode_detections(decode_input)
    tokens: list[dict[str, Any]] = []
    for token in decoded.tokens:
        item = token.to_dict()
        for cell_index in item.get("cells", []):
            if not isinstance(cell_index, int) or not 0 <= cell_index < len(cells_out):
                continue
            cell = cells_out[cell_index]
            if cell.get("status") != "suspect_missing":
                continue
            item["suspicious"] = True
            for reason in cell.get("reasons", []):
                if reason not in item["reasons"]:
                    item["reasons"].append(str(reason))
        pinyin = item.get("pinyin")
        if pinyin:
            item["candidates"] = [
                {"char": char}
                for char in common_char_candidates(str(pinyin), item.get("tone"), limit=12)
            ]
        tokens.append(item)
    pinyin_text = " ".join(str(token.get("pinyin")) for token in tokens if token.get("pinyin"))
    # 未人工选字时音节以拼音占位；数字、标点直接显示其解码文本。
    text_parts = [
        str(token.get("selected_char") or token.get("text") or token.get("pinyin") or "").strip()
        for token in tokens
    ]
    return tokens, pinyin_text, " ".join(part for part in text_parts if part)


def recognize_layout(
    image_bgr: np.ndarray,
    cell_detections: list[dict[str, Any]],
    dot_detections: list[dict[str, Any]],
    *,
    confidence_threshold: float = 0.25,
    candidate_confidence: float = 0.03,
    row_pitch_hint: float | None = None,
    col_pitch_hint: float | None = None,
) -> dict[str, Any]:
    """识别正面凸点页面的盲符格、凸点槽位与文字，返回与 ``recognize_dots`` 同构的结果。

    Args:
        image_bgr: 已摆正的 BGR 图像。
        cell_detections: 格检测器输出，每项含 ``box``、``mask``、``confidence``。
        dot_detections: 凸点检测器候选，每项含 ``box``、``confidence``。
        confidence_threshold: 凸点确认阈值；槽位附近有达到该阈值的凸点才算已检测。
        candidate_confidence: 进入结果的凸点候选下限。
        row_pitch_hint: 行距先验（像素）；当前版面路径由格框直接定位，仅记录展示。
        col_pitch_hint: 列距先验（像素）；同上。

    Returns:
        含 ``dots``、``lines``、``cells``、``tokens``、``pinyin``、``text``、``stats``、
        ``outliers`` 的字典；``dots`` 只包含凸点模型确认并匹配到槽位的凸点。
    """
    threshold = float(confidence_threshold)
    gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY) if image_bgr.ndim == 3 else image_bgr
    result: dict[str, Any] = {
        "schema": "odp.dots.recognition.v1",
        "method": "raised_side_layout_yolo",
        "confidence_threshold": threshold,
        "missing_response_threshold": None,
        "row_pitch": float(row_pitch_hint or DEFAULT_ROW_PITCH),
        "col_pitch": float(col_pitch_hint or DEFAULT_COL_PITCH),
        "lines": [],
        "cells": [],
        "dots": [],
        "tokens": [],
        "pinyin": "",
        "text": "",
        "outliers": [],
        "decode_error": "",
        "stats": {
            "dot_count": 0,
            "candidate_dots": 0,
            "cell_count": 0,
            "line_count": 0,
            "suspected_missing_slots": 0,
            "suspected_missing_cells": 0,
            "outliers": 0,
            "duplicate_dots": 0,
            "low_confidence_dots": 0,
            "rejected_cells": 0,
        },
    }
    candidates: list[tuple[float, float, float, list[float]]] = []
    for det in dot_detections:
        box = det.get("box")
        if not isinstance(box, (list, tuple)) or len(box) != 4:
            continue
        conf = float(det.get("confidence", 0.0))
        if conf < float(candidate_confidence):
            continue
        x1, y1, x2, y2 = (float(v) for v in box)
        candidates.append(((x1 + x2) / 2.0, (y1 + y2) / 2.0, conf, [float(v) for v in box]))
    dot_xy = (
        np.asarray([[c[0], c[1]] for c in candidates], dtype=np.float64)
        if candidates
        else np.zeros((0, 2), dtype=np.float64)
    )
    result["stats"]["candidate_dots"] = len(candidates)

    raised_rows, rejected = _extract_raised_rows(
        cell_detections,
        gray,
        [(c[0], c[1], c[2]) for c in candidates],
    )
    result["stats"]["rejected_cells"] = len(rejected)

    cells_out: list[dict[str, Any]] = []
    lines_out: list[dict[str, Any]] = []
    total_suspect_slots = 0
    suspect_cells = 0
    matched_dots = 0
    for line_no, row in enumerate(raised_rows, start=1):
        ordered = sorted(row, key=lambda entry: entry["cx"])
        # 同一位置若出现多个类别框，保留置信度最高的一个。
        box_width = float(np.median([entry["width"] for entry in ordered]))
        before = len(ordered)
        deduped: list[dict[str, Any]] = []
        for entry in ordered:
            if deduped and entry["cx"] - deduped[-1]["cx"] < 0.35 * box_width:
                if entry["confidence"] > deduped[-1]["confidence"]:
                    deduped[-1] = entry
                continue
            deduped.append(entry)
        ordered = deduped
        result["stats"]["duplicate_dots"] += before - len(ordered)
        if not ordered:
            continue
        xs = [entry["cx"] for entry in ordered]
        cell_pitch = _estimate_cell_pitch(xs, box_width)
        line_cells: list[dict[str, Any]] = []
        previous_x: float | None = None
        for column, entry in enumerate(ordered, start=1):
            gap_before = bool(
                previous_x is not None and entry["cx"] - previous_x > 1.45 * cell_pitch
            )
            previous_x = entry["cx"]
            mask = int(entry["mask"])
            box = [round(float(v), 2) for v in entry["box"]]
            slots_raw = cell_dot_slots(box, mask, y_offset=-1.0)
            dots_bits: list[bool] = []
            slots_info: list[dict[str, Any]] = []
            suspected_slots: list[int] = []
            suspicion_sources: dict[str, str] = {}
            detected_confs: list[float] = []
            slot_w = max(1.0, box[2] - box[0])
            slot_h = max(1.0, box[3] - box[1])
            radius = max(4.0, 0.24 * min(slot_w, slot_h))
            for slot_raw in slots_raw:
                slot_no = int(slot_raw["slot"])
                present = bool(slot_raw["present"])
                dots_bits.append(present)
                slot_box = [float(v) for v in slot_raw["box"]]
                if not present:
                    slots_info.append(
                        {
                            "slot": slot_no,
                            "present": False,
                            "status": "empty",
                            "box": [round(v, 2) for v in slot_box],
                        }
                    )
                    continue
                sx = (slot_box[0] + slot_box[2]) / 2.0
                sy = (slot_box[1] + slot_box[3]) / 2.0
                best_conf = 0.0
                best_box: list[float] | None = None
                if dot_xy.size:
                    dist = np.sqrt(((dot_xy - np.asarray([sx, sy])) ** 2).sum(axis=1))
                    near = np.where(dist <= radius)[0]
                    for index in near:
                        conf = candidates[int(index)][2]
                        if conf > best_conf:
                            best_conf = conf
                            best_box = candidates[int(index)][3]
                if best_conf >= threshold and best_box is not None:
                    matched_dots += 1
                    detected_confs.append(best_conf)
                    slots_info.append(
                        {
                            "slot": slot_no,
                            "present": True,
                            "status": "detected",
                            "confidence": round(best_conf, 4),
                            "box": [round(v, 2) for v in slot_box],
                            "dot_box": [round(v, 2) for v in best_box],
                            "source": "dot_model",
                        }
                    )
                    continue
                local_polarity = _slot_polarity(gray, slot_box)
                if local_polarity > SUSPECT_SLOT_POLARITY:
                    suspected_slots.append(slot_no)
                    suspicion_sources[str(slot_no)] = (
                        f"凸点模型未在该槽位检出凸点，局部对比度 {local_polarity:.1f}"
                    )
                    slots_info.append(
                        {
                            "slot": slot_no,
                            "present": True,
                            "status": "suspect_missing",
                            "box": [round(v, 2) for v in slot_box],
                            "sources": [suspicion_sources[str(slot_no)]],
                        }
                    )
                else:
                    slots_info.append(
                        {
                            "slot": slot_no,
                            "present": True,
                            "status": "detected",
                            "confidence": 0.0,
                            "box": [round(v, 2) for v in slot_box],
                            "dot_box": [round(v, 2) for v in slot_box],
                            "source": "layout_cell_model",
                        }
                    )
            if suspected_slots:
                suspect_cells += 1
                total_suspect_slots += len(suspected_slots)
            reasons = [
                f"槽位{slot_no}疑似漏检（{suspicion_sources[str(slot_no)]}）"
                for slot_no in suspected_slots
            ]
            label = f"b{mask:02d}"
            cell_dict: dict[str, Any] = {
                "line": line_no,
                "column": column,
                "cell_index": column - 1,
                "gap_before": gap_before,
                "label": label,
                "mask": mask,
                "dots": dots_bits,
                "cell_box": box,
                "confidence": round(float(entry["confidence"]), 4),
                "status": "suspect_missing" if suspected_slots else "detected",
                "suspected_slots": suspected_slots,
                "suspicion_sources": suspicion_sources,
                "reasons": reasons,
                "slots": slots_info,
            }
            line_cells.append(cell_dict)
        if not line_cells:
            continue
        lines_out.append(
            {
                "line": line_no,
                "y_base": round(float(np.mean([entry["cy"] for entry in ordered])), 2),
                "cell_pitch": round(cell_pitch, 3),
                "phase": round(float(ordered[0]["cx"] - cell_pitch / 2.0), 2),
                "fit_score": 1.0,
                "polarity": round(float(np.mean([entry["polarity"] for entry in ordered])), 3),
                "cells": line_cells,
            }
        )
        cells_out.extend(line_cells)

    result["lines"] = lines_out
    result["cells"] = cells_out
    result["dots"] = dots_from_cells(cells_out)
    result["stats"]["dot_count"] = matched_dots
    result["stats"]["cell_count"] = len(cells_out)
    result["stats"]["line_count"] = len(lines_out)
    result["stats"]["suspected_missing_slots"] = total_suspect_slots
    result["stats"]["suspected_missing_cells"] = suspect_cells
    result["stats"]["outliers"] = len(result["outliers"])
    try:
        tokens, pinyin_text, text = _decode_cells(cells_out)
        result["tokens"] = tokens
        result["pinyin"] = pinyin_text
        result["text"] = text
    except BrailleError as exc:
        result["decode_error"] = str(exc)
    return result
