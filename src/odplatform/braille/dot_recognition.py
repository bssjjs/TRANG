"""凸点网格拟合与盲符识别：从凸点框恢复 2×3 点阵、疑似漏点，再解码为拼音候选。

输入图像应已摆正（手机照片先由预处理纠偏）；检测框坐标位于该图像坐标系。
本模块只用凸点坐标拟合点阵，不依赖原始 63 类盲符检测模型。
"""

from __future__ import annotations

import itertools
from typing import Any

import cv2
import numpy as np

from odplatform.braille.candidates import common_char_candidates
from odplatform.braille.decode import decode_detections
from odplatform.braille.errors import BrailleError

#: 候选凸点（进入网格拟合/漏点判断）的最低置信度。
CANDIDATE_CONFIDENCE = 0.03
#: 生产环境判定为已检测凸点的默认置信度阈值；Web 设置可覆盖。
DEFAULT_CONFIDENCE_THRESHOLD = 0.25
#: 可选的局部凸点响应阈值；默认关闭（像素纹理与背面压痕会干扰，疑似漏点优先依据低置信度候选）。
DEFAULT_MISSING_RESPONSE: float | None = None
#: 页面上预期单个凸点的物理点距下限/上限（像素），仅作为自动估计的兜底。
DEFAULT_ROW_PITCH = 22.0
DEFAULT_COL_PITCH = 21.6


def _centers(detections: list[dict[str, Any]]) -> np.ndarray:
    """把检测框列表转成 Nx2 的中心坐标与置信度。"""
    rows: list[list[float]] = []
    for det in detections:
        box = det.get("box")
        if not box or len(box) != 4:
            continue
        x1, y1, x2, y2 = (float(v) for v in box)
        if x2 <= x1 or y2 <= y1:
            continue
        rows.append([(x1 + x2) / 2.0, (y1 + y2) / 2.0, float(det.get("confidence", 0.0))])
    if not rows:
        return np.zeros((0, 3), dtype=np.float64)
    return np.asarray(rows, dtype=np.float64)


def estimate_dot_geometry(centers: np.ndarray) -> tuple[float, float, float]:
    """由凸点中心估计行点距（行内上下）、列点距（同格左右）与最近邻点距。

    Returns:
        (row_pitch, col_pitch, nearest_pitch)，单位像素；数据不足时返回默认值。
    """
    n = len(centers)
    if n < 2:
        return DEFAULT_ROW_PITCH, DEFAULT_COL_PITCH, DEFAULT_ROW_PITCH
    pts = centers[:, :2]
    diff = pts[:, None, :] - pts[None, :, :]
    dist = np.sqrt((diff**2).sum(axis=-1))
    np.fill_diagonal(dist, np.inf)
    nn_all = dist.min(axis=1)
    nn_valid = nn_all[(nn_all > 3.0) & (nn_all < 90.0)]
    nearest = float(np.median(nn_valid)) if nn_valid.size else DEFAULT_ROW_PITCH
    nearest = float(np.clip(nearest, 6.0, 80.0))
    # 同行最近邻的水平间距：|dy| 很小、dx 约为点距。
    dx_list: list[float] = []
    dy_list: list[float] = []
    low = 0.55 * nearest
    high = 1.45 * nearest
    for i in range(n):
        same_row = (
            (np.abs(pts[:, 1] - pts[i, 1]) < 0.22 * nearest)
            & (dist[i] > 4.0)
            & (dist[i] < high * 1.6)
        )
        if np.any(same_row):
            dxs = np.abs(pts[same_row, 0] - pts[i, 0])
            dxs = dxs[(dxs >= low) & (dxs <= high)]
            if dxs.size:
                dx_list.append(float(dxs.min()))
        same_col = (
            (np.abs(pts[:, 0] - pts[i, 0]) < 0.22 * nearest)
            & (dist[i] > 4.0)
            & (dist[i] < high * 1.6)
        )
        if np.any(same_col):
            dys = np.abs(pts[same_col, 1] - pts[i, 1])
            dys = dys[(dys >= low) & (dys <= high)]
            if dys.size:
                dy_list.append(float(dys.min()))
    col_pitch = float(np.median(dx_list)) if len(dx_list) >= 3 else nearest * 0.98
    row_pitch = float(np.median(dy_list)) if len(dy_list) >= 3 else nearest
    col_pitch = float(np.clip(col_pitch, 6.0, 80.0))
    row_pitch = float(np.clip(row_pitch, 6.0, 80.0))
    return row_pitch, col_pitch, nearest


def _cluster_bands(centers: np.ndarray, row_pitch: float) -> list[dict[str, Any]]:
    """按 y 坐标把中心聚成单行点带；返回每带的 y 均值与成员索引。"""
    order = np.argsort(centers[:, 1])
    bands: list[dict[str, Any]] = []
    if order.size == 0:
        return bands
    start = 0
    for pos in range(1, len(order) + 1):
        boundary = pos == len(order)
        if not boundary:
            gap = centers[order[pos], 1] - centers[order[pos - 1], 1]
            boundary = gap > 0.62 * row_pitch
        if boundary:
            members = order[start:pos]
            ys = centers[members, 1]
            bands.append({"y": float(np.median(ys)), "members": [int(i) for i in members]})
            start = pos
    return bands


def _group_lines(bands: list[dict[str, Any]], row_pitch: float) -> list[dict[str, Any]]:
    """把相邻点带合成文本行并推断每条带属于行内第几行（0/1/2）。"""
    if not bands:
        return []
    ordered = sorted(bands, key=lambda item: item["y"])
    raw_groups: list[list[dict[str, Any]]] = [[ordered[0]]]
    for band in ordered[1:]:
        if band["y"] - raw_groups[-1][-1]["y"] > 1.48 * row_pitch:
            raw_groups.append([band])
        else:
            raw_groups[-1].append(band)
    # 第一遍：有 3 条带的组可以直接确定基准线，并估计行间距。
    triple_bases: list[float] = []
    for group in raw_groups:
        if len(group) == 3:
            base = float(np.mean([group[i]["y"] - i * row_pitch for i in range(3)]))
            triple_bases.append(base)
    triple_bases.sort()
    if len(triple_bases) >= 2:
        diffs = [b - a for a, b in itertools.pairwise(triple_bases) if b - a > 2.5 * row_pitch]
        line_step = float(np.median(diffs)) if diffs else 4.0 * row_pitch
    else:
        line_step = 4.0 * row_pitch
    line_step = max(line_step, 2.8 * row_pitch)
    ref_base = triple_bases[0] if triple_bases else None
    lines: list[dict[str, Any]] = []
    for group in raw_groups:
        group = sorted(group, key=lambda item: item["y"])
        if len(group) >= 3:
            # 超过 3 条带几乎只可能是噪点；取点最多的 3 条带。
            group = sorted(group, key=lambda item: len(item["members"]), reverse=True)[:3]
            group = sorted(group, key=lambda item: item["y"])
        row_assign: dict[int, int] = {}
        if len(group) == 3:
            base = float(np.mean([group[i]["y"] - i * row_pitch for i in range(3)]))
            for i, band in enumerate(group):
                row_assign[id(band)] = i
        else:
            y0 = group[0]["y"]
            best: tuple[float, float, dict[int, int]] | None = None
            for first_row in range(3):
                candidate_base = y0 - first_row * row_pitch
                mapping: dict[int, int] = {}
                residual = 0.0
                valid = True
                for band in group:
                    raw_row = (band["y"] - candidate_base) / row_pitch
                    row = round(raw_row)
                    if row < 0 or row > 2 or abs(raw_row - row) > 0.55:
                        valid = False
                        break
                    if row in mapping.values():
                        valid = False
                        break
                    mapping[id(band)] = row
                    residual += abs(band["y"] - (candidate_base + row * row_pitch))
                if not valid:
                    continue
                lattice_penalty = 0.0
                if ref_base is not None:
                    phase = (
                        (candidate_base - ref_base + line_step / 2.0) % line_step
                    ) - line_step / 2.0
                    lattice_penalty = abs(phase) * 0.7
                score = residual + lattice_penalty
                if best is None or score < best[0]:
                    best = (score, candidate_base, mapping)
            if best is None:
                # 退化情况：至少把首带放在第 0 行，避免丢整行。
                base = y0
                row_assign = {id(group[0]): 0}
            else:
                _score, base, row_assign = best
        members: list[tuple[int, int]] = []
        for band in group:
            row = row_assign[id(band)]
            for idx in band["members"]:
                members.append((idx, row))
        lines.append({"base": float(base), "members": members})
    lines.sort(key=lambda item: item["base"])
    return lines


def _fit_cell_lattice(xs: np.ndarray, col_pitch: float) -> tuple[float, float, float]:
    """对一行的 x 坐标拟合“格距 S + 起始相位 φ”，返回 (S, φ, 平均对齐度)。"""
    if len(xs) < 2:
        return float(max(2.2 * col_pitch, col_pitch * 2.0)), float(xs[0] if len(xs) else 0.0), 0.0
    q = max(col_pitch, 1.0)
    # 抽样控制计算量，同时保留全行的相位信息。
    if len(xs) > 90:
        pick = np.linspace(0, len(xs) - 1, 90).astype(int)
        sample = np.sort(xs)[pick]
    else:
        sample = np.sort(xs)

    def alignment(period: float, phase_values: np.ndarray) -> np.ndarray:
        """返回每个候选相位在 sample 上的平均对齐分数。"""
        # 相位候选裁剪到 [0, period)。
        base_phase = np.mod(phase_values, period)
        # 对每个相位，计算 sample 到“左列 φ+kS 或右列 φ+q+kS”的最小距离。
        rel = sample[None, :] - base_phase[:, None]
        wrapped = np.abs(((rel + period / 2.0) % period) - period / 2.0)
        wrapped_q = np.abs(((rel - q + period / 2.0) % period) - period / 2.0)
        dist = np.minimum(wrapped, wrapped_q)
        values = np.clip(1.0 - dist / (0.42 * q), 0.0, 1.0)
        return values.mean(axis=1)

    low = 1.9 * q
    high = 3.25 * q
    best_score = -1.0
    best_s = 2.3 * q
    best_phase = 0.0
    # 粗略扫描：相位候选用“sample 的相对位置”，周期变化时重新取模即可。
    raw_phases = np.concatenate([sample, sample - q])
    for period in np.linspace(low, high, 28):
        unique_phases = np.unique(np.round(np.mod(raw_phases, period), 2))
        if unique_phases.size > 90:
            unique_phases = unique_phases[np.linspace(0, unique_phases.size - 1, 90).astype(int)]
        scores = alignment(float(period), unique_phases)
        idx = int(np.argmax(scores))
        if float(scores[idx]) > best_score:
            best_score = float(scores[idx])
            best_s = float(period)
            best_phase = float(unique_phases[idx])
    # 精细扫描：在最优格距附近细化，相位用全量 x 候选。
    full_phases = np.concatenate([xs, xs - q])
    fine_best_score = -1.0
    fine_s = best_s
    fine_phase = best_phase
    for period in np.linspace(best_s - 0.5, best_s + 0.5, 9):
        unique_phases = np.unique(np.round(np.mod(full_phases, period), 2))
        if unique_phases.size > 140:
            unique_phases = unique_phases[np.linspace(0, unique_phases.size - 1, 140).astype(int)]
        scores = alignment(float(period), unique_phases)
        idx = int(np.argmax(scores))
        if float(scores[idx]) > fine_best_score:
            fine_best_score = float(scores[idx])
            fine_s = float(period)
            fine_phase = float(unique_phases[idx])
    return fine_s, float(np.mod(fine_phase, fine_s)), fine_best_score


def _highpass(gray: np.ndarray) -> np.ndarray:
    """计算局部亮度高通响应，用于判断空槽位是否仍有凸点痕迹。"""
    blurred = cv2.GaussianBlur(gray.astype(np.float32), (0, 0), 6.0)
    return cv2.GaussianBlur(gray.astype(np.float32), (0, 0), 1.0) - blurred


def _slot_response(highpass: np.ndarray, cx: float, cy: float, radius: float) -> float:
    """读取槽位中心小窗口内的最大绝对高通响应。"""
    h, w = highpass.shape[:2]
    r = max(1, round(radius))
    x1 = max(0, round(cx) - r)
    x2 = min(w, round(cx) + r + 1)
    y1 = max(0, round(cy) - r)
    y2 = min(h, round(cy) + r + 1)
    if x2 <= x1 or y2 <= y1:
        return 0.0
    patch = highpass[y1:y2, x1:x2]
    return float(np.max(np.abs(patch)))


def _mask_label(mask: int) -> str:
    """把六位点阵掩码转成解码器使用的 b01–b63 标签。"""
    return f"b{mask:02d}" if 0 < mask < 64 else ""


def recognize_dots(
    image_bgr: np.ndarray | None,
    detections: list[dict[str, Any]],
    *,
    confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
    missing_response_threshold: float | None = DEFAULT_MISSING_RESPONSE,
    candidate_confidence: float = CANDIDATE_CONFIDENCE,
    row_pitch_hint: float | None = None,
    col_pitch_hint: float | None = None,
) -> dict[str, Any]:
    """从凸点检测框拟合六点网格、识别凸点缺失并解码为拼音与常用字候选。

    Args:
        image_bgr: 已摆正的 BGR 图像；仅用于空槽位的局部凸点响应与疑似漏点判断，
            可为 None（此时只依据低置信度候选判断，不读取像素）。
        detections: 凸点候选列表，每项包含 box=[x1,y1,x2,y2] 与 confidence。
        confidence_threshold: 判定为“已检测凸点”的置信度阈值。
        missing_response_threshold: 可选；空槽位高通响应达到该值时也标记疑似漏点。
            默认关闭，只依据低置信度候选判断，避免把纸张纹理或背面压痕当成漏点。
        candidate_confidence: 参与网格拟合的最低置信度。
        row_pitch_hint / col_pitch_hint: 人工指定的点距（像素）；None 表示自动估计。

    Returns:
        包含 dots、lines、cells、tokens、pinyin、text、stats、outliers 的字典；``dots``
        为拟合进六点网格的凸点，逐项带原图/工作图坐标 ``(x, y)``、框与置信度。
    """
    threshold = float(confidence_threshold)
    candidate_floor = min(float(candidate_confidence), threshold)
    all_centers = _centers(detections)
    result: dict[str, Any] = {
        "schema": "odp.dots.recognition.v1",
        "confidence_threshold": threshold,
        "missing_response_threshold": (
            None if missing_response_threshold is None else float(missing_response_threshold)
        ),
        "row_pitch": float(row_pitch_hint or DEFAULT_ROW_PITCH),
        "col_pitch": float(col_pitch_hint or DEFAULT_COL_PITCH),
        "lines": [],
        "cells": [],
        "dots": [],
        "tokens": [],
        "pinyin": "",
        "text": "",
        "outliers": [],
        "stats": {
            "dot_count": 0,
            "cell_count": 0,
            "line_count": 0,
            "suspected_missing_slots": 0,
            "suspected_missing_cells": 0,
            "outliers": 0,
            "duplicate_dots": 0,
            "low_confidence_dots": 0,
        },
        "decode_error": "",
    }
    if len(all_centers) == 0:
        return result
    high_mask = all_centers[:, 2] >= threshold
    low_mask = (all_centers[:, 2] >= candidate_floor) & ~high_mask
    high = all_centers[high_mask]
    low = all_centers[low_mask]
    result["stats"]["low_confidence_dots"] = len(low)
    if len(high) == 0:
        result["outliers"] = [
            {
                "box": det.get("box"),
                "confidence": round(float(det.get("confidence", 0.0)), 4),
                "reason": "低于置信度阈值",
            }
            for det in detections
            if float(det.get("confidence", 0.0)) >= candidate_floor
        ]
        result["stats"]["outliers"] = len(result["outliers"])
        return result

    auto_row, auto_col, _nearest = estimate_dot_geometry(high)
    row_pitch = float(row_pitch_hint) if row_pitch_hint else auto_row
    col_pitch = float(col_pitch_hint) if col_pitch_hint else auto_col
    row_pitch = float(np.clip(row_pitch, 4.0, 120.0))
    col_pitch = float(np.clip(col_pitch, 4.0, 120.0))
    result["row_pitch"] = round(row_pitch, 3)
    result["col_pitch"] = round(col_pitch, 3)
    result["stats"]["dot_count"] = len(high)

    high_pts = high[:, :2]
    bands = _cluster_bands(high_pts, row_pitch)
    raw_lines = _group_lines(bands, row_pitch)
    highpass = None
    if (
        missing_response_threshold is not None
        and image_bgr is not None
        and getattr(image_bgr, "size", 0) > 0
    ):
        gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY) if image_bgr.ndim == 3 else image_bgr
        highpass = _highpass(gray)
    half = max(2.0, 0.22 * row_pitch)
    used_indices: set[int] = set()
    duplicate_count = 0
    total_suspect_slots = 0
    suspect_cells = 0

    lines_out: list[dict[str, Any]] = []
    cells_out: list[dict[str, Any]] = []
    for line_no, line in enumerate(raw_lines, start=1):
        base = float(line["base"])
        members = line["members"]
        if not members:
            continue
        xs = np.asarray([high_pts[idx, 0] for idx, _row in members], dtype=np.float64)
        cell_pitch, phase, fit_score = _fit_cell_lattice(xs, col_pitch)
        if cell_pitch <= max(col_pitch, 1.0):
            cell_pitch = max(2.2 * col_pitch, col_pitch + 1.0)
        # 把该行凸点分配到格子槽位。
        buckets: dict[int, dict[int, dict[str, Any]]] = {}
        band_row_by_index = {idx: row for idx, row in members}
        for idx, _band_row in members:
            x, y = float(high_pts[idx, 0]), float(high_pts[idx, 1])
            k = round((x - phase) / cell_pitch)
            left_x = phase + k * cell_pitch
            right_x = left_x + col_pitch
            left_dist = abs(x - left_x)
            right_dist = abs(x - right_x)
            resid = min(left_dist, right_dist)
            side = 0 if left_dist <= right_dist else 1
            if resid > 0.42 * col_pitch:
                result["outliers"].append(
                    {
                        "box": _box_of(high[idx]),
                        "confidence": round(float(high[idx, 2]), 4),
                        "reason": "偏离点阵（疑似背面干扰或杂点）",
                    }
                )
                continue
            # y 方向也核对行内点距，偏离过大的点丢掉。
            row = band_row_by_index[idx]
            y_expected = base + row * row_pitch
            if abs(y - y_expected) > 0.6 * row_pitch:
                result["outliers"].append(
                    {
                        "box": _box_of(high[idx]),
                        "confidence": round(float(high[idx, 2]), 4),
                        "reason": "偏离点阵行",
                    }
                )
                continue
            cell = buckets.setdefault(k, {})
            slot = row * 2 + side + 1
            previous = cell.get(slot)
            if previous is not None:
                duplicate_count += 1
                if float(high[idx, 2]) > previous["cond"]:
                    cell[slot] = {
                        "cond": float(high[idx, 2]),
                        "box": _box_of(high[idx]),
                        "index": idx,
                    }
            else:
                cell[slot] = {"cond": float(high[idx, 2]), "box": _box_of(high[idx]), "index": idx}
            used_indices.add(idx)
        if not buckets:
            continue
        # 低置信度候选按同一网格归类，用于空槽位的“疑似漏点”证据。
        low_by_cell_slot: dict[tuple[int, int], float] = {}
        if len(low):
            for row in low:
                x, y = float(row[0]), float(row[1])
                raw_r = (y - base) / row_pitch
                r_idx = round(raw_r)
                if r_idx < 0 or r_idx > 2 or abs(y - (base + r_idx * row_pitch)) > 0.5 * row_pitch:
                    continue
                k = round((x - phase) / cell_pitch)
                if k not in buckets:
                    continue
                left_x = phase + k * cell_pitch
                side = 0 if abs(x - left_x) <= abs(x - (left_x + col_pitch)) else 1
                resid = min(abs(x - left_x), abs(x - (left_x + col_pitch)))
                if resid > 0.42 * col_pitch:
                    continue
                slot = r_idx * 2 + side + 1
                low_by_cell_slot[(k, slot)] = max(
                    low_by_cell_slot.get((k, slot), 0.0), float(row[2])
                )
        line_cells: list[dict[str, Any]] = []
        prev_k: int | None = None
        for k in sorted(buckets):
            slot_map = buckets[k]
            bits = [False] * 6
            slots_info: list[dict[str, Any]] = []
            detected_confs: list[float] = []
            suspected_slots: list[int] = []
            suspicion_sources: dict[str, str] = {}
            for slot in range(1, 7):
                row_i = (slot - 1) % 3
                col_i = (slot - 1) // 2
                cx = phase + k * cell_pitch + (col_pitch if col_i == 1 else 0.0)
                cy = base + row_i * row_pitch
                slot_box = [
                    round(cx - half, 2),
                    round(cy - half, 2),
                    round(cx + half, 2),
                    round(cy + half, 2),
                ]
                dot = slot_map.get(slot)
                if dot is not None:
                    bits[slot - 1] = True
                    detected_confs.append(dot["cond"])
                    slots_info.append(
                        {
                            "slot": slot,
                            "present": True,
                            "status": "detected",
                            "confidence": round(dot["cond"], 4),
                            "box": slot_box,
                            "dot_box": [round(float(v), 2) for v in dot["box"]],
                        }
                    )
                    continue
                sources: list[str] = []
                low_conf = low_by_cell_slot.get((k, slot))
                if low_conf is not None:
                    sources.append(f"低置信度检测 {low_conf:.2f}")
                if highpass is not None and missing_response_threshold is not None:
                    response = _slot_response(highpass, cx, cy, max(2.0, 0.22 * row_pitch))
                    if response >= float(missing_response_threshold):
                        sources.append(f"局部凸点响应 {response:.1f}")
                if sources:
                    suspected_slots.append(slot)
                    suspicion_sources[str(slot)] = "；".join(sources)
                slots_info.append(
                    {
                        "slot": slot,
                        "present": False,
                        "status": "suspect_missing" if sources else "empty",
                        "box": slot_box,
                        "sources": sources,
                    }
                )
            mask = 0
            for bit_index, present in enumerate(bits):
                if present:
                    mask |= 1 << bit_index
            if mask == 0:
                continue
            label = _mask_label(mask)
            if suspected_slots:
                suspect_cells += 1
                total_suspect_slots += len(suspected_slots)
            reasons = [
                f"槽位{slot}疑似漏检（{suspicion_sources[str(slot)]}）" for slot in suspected_slots
            ]
            left_x = phase + k * cell_pitch
            right_x = left_x + col_pitch
            cell_dict = {
                "line": line_no,
                "column": len(line_cells) + 1,
                "cell_index": int(k),
                "gap_before": bool(prev_k is not None and k - prev_k > 1),
                "label": label,
                "mask": int(mask),
                "dots": [bool(v) for v in bits],
                "cell_box": [
                    round(left_x - 0.12 * cell_pitch, 2),
                    round(base - 0.65 * row_pitch, 2),
                    round(right_x + 0.12 * cell_pitch, 2),
                    round(base + 2.0 * row_pitch + 0.65 * row_pitch, 2),
                ],
                "confidence": round(float(np.mean(detected_confs)), 4),
                "status": "suspect_missing" if suspected_slots else "detected",
                "suspected_slots": suspected_slots,
                "suspicion_sources": suspicion_sources,
                "reasons": reasons,
                "slots": slots_info,
            }
            prev_k = k
            line_cells.append(cell_dict)
        if not line_cells:
            continue
        lines_out.append(
            {
                "line": line_no,
                "y_base": round(base, 2),
                "cell_pitch": round(cell_pitch, 3),
                "phase": round(phase, 2),
                "fit_score": round(fit_score, 4),
                "cells": line_cells,
            }
        )
        cells_out.extend(line_cells)

    result["stats"]["duplicate_dots"] = duplicate_count
    result["stats"]["outliers"] = len(result["outliers"])
    result["stats"]["cell_count"] = len(cells_out)
    result["stats"]["line_count"] = len(lines_out)
    result["stats"]["suspected_missing_slots"] = total_suspect_slots
    result["stats"]["suspected_missing_cells"] = suspect_cells
    # 行号按最终保留的行重排（丢掉空行后保证连续）。
    for idx, line in enumerate(lines_out, start=1):
        line["line"] = idx
        for cell in line["cells"]:
            cell["line"] = idx
    result["lines"] = lines_out
    result["cells"] = cells_out
    result["dots"] = dots_from_cells(cells_out)
    if cells_out:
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
        try:
            decoded = decode_detections(decode_input)
            tokens = []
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
            result["tokens"] = tokens
            result["pinyin"] = " ".join(str(t.get("pinyin")) for t in tokens if t.get("pinyin"))
            # 自动阶段不替用户定字：还没有选定常用字时，音节以拼音占位，
            # 由用户在界面点选候选字后再替换；数字、标点直接使用解码文本。
            text_parts = [
                str(t.get("selected_char") or t.get("text") or t.get("pinyin") or "").strip()
                for t in tokens
            ]
            result["text"] = " ".join(part for part in text_parts if part)
        except BrailleError as exc:
            result["decode_error"] = str(exc)
    return result


def _box_of(center_row: np.ndarray) -> list[float]:
    """从中心点与估计尺寸还原近似凸点框（用于离群点展示）。"""
    half = 4.6
    cx, cy = float(center_row[0]), float(center_row[1])
    return [round(cx - half, 2), round(cy - half, 2), round(cx + half, 2), round(cy + half, 2)]


def dots_from_cells(cells: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """从已拟合的盲符格槽位整理出凸点的坐标、置信度与所属行列。

    只收录由凸点模型真实检测并匹配到槽位的凸点；版面模型在缺少凸点证据时的
    保底槽位（``source == "layout_cell_model"``）只参与解码，不作为凸点定位结果，
    避免把零置信度的兜底位置误报为已定位的凸点。坐标取工作图（通常为纠偏图）
    中凸点框的中心，流水线随后会在纠偏时统一映射回原图坐标。
    """
    dots: list[dict[str, Any]] = []
    for cell in cells:
        for slot in cell.get("slots", []):
            if slot.get("status") != "detected":
                continue
            if slot.get("source") == "layout_cell_model":
                continue
            box = slot.get("dot_box")
            if not isinstance(box, (list, tuple)) or len(box) != 4:
                continue
            confidence = round(float(slot.get("confidence", 0.0)), 4)
            if confidence <= 0.0:
                continue
            x1, y1, x2, y2 = (float(value) for value in box)
            dots.append(
                {
                    "index": len(dots),
                    "x": round((x1 + x2) / 2.0, 2),
                    "y": round((y1 + y2) / 2.0, 2),
                    "box": [round(x1, 2), round(y1, 2), round(x2, 2), round(y2, 2)],
                    "confidence": confidence,
                    "source": str(slot.get("source") or "dot_model"),
                    "status": "matched",
                    "line": int(cell.get("line", 0)),
                    "column": int(cell.get("column", 0)),
                    "cell_index": int(cell.get("cell_index", 0)),
                    "slot": int(slot.get("slot", 0)),
                }
            )
    return dots
