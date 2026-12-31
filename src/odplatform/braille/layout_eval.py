"""正面版面识别评估：单类凸点 YOLO + 盲符格版面 YOLO 的生产链路统一评测。

与 ``dot_eval`` 的纯凸点网格口径不同，本模块对应 Web 系统实际使用的
``recognize_layout`` 流程：凸点模型给出点级坐标与置信度，版面模型给出盲符格，
再按明暗极性筛出真实正面凸点行并逐格解码。只评估正面（recto）页面，
背面（verso）页面由系统成像假设排除，数量如实记为 ``skipped_verso``。
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from odplatform.braille.cell_detector import (
    DEFAULT_CELL_CONFIDENCE,
    DEFAULT_CELL_NMS_IOU,
    DEFAULT_MAX_CELLS,
    OnnxCellDetector,
)
from odplatform.braille.dot_detector import TorchDotDetector
from odplatform.braille.dot_eval import (
    _box_center,
    _inverse_affine,
    _load_dataset,
    _map_point_to_original,
    _match_points,
    prepare_upright,
)
from odplatform.braille.dot_recognition import DEFAULT_CONFIDENCE_THRESHOLD
from odplatform.braille.errors import BrailleInputError
from odplatform.braille.layout_recognition import recognize_layout


def _is_recto(sample_id: str) -> bool:
    """判断样本文件名是否表示正面页面。"""
    return "recto" in sample_id.lower()


def _summarize(entries: list[dict[str, Any]]) -> dict[str, Any]:
    """汇总逐页统计为盲符格定位与识别指标。"""
    images = len(entries)
    gt_cells = sum(int(item["gt_cells"]) for item in entries)
    pred_cells = sum(int(item["pred_cells"]) for item in entries)
    matched_cells = sum(int(item["matched_cells"]) for item in entries)
    correct_cells = sum(int(item["correct_cells"]) for item in entries)
    suspect_cells = sum(int(item["suspect_cells"]) for item in entries)
    suspect_slots = sum(int(item["suspect_slots"]) for item in entries)
    return {
        "images": images,
        "gt_cells": gt_cells,
        "pred_cells": pred_cells,
        "matched_cells": matched_cells,
        "correct_cells": correct_cells,
        "cell_recall": round(matched_cells / gt_cells, 4) if gt_cells else 0.0,
        "char_accuracy": round(correct_cells / gt_cells, 4) if gt_cells else 0.0,
        "matched_accuracy": round(correct_cells / matched_cells, 4) if matched_cells else 0.0,
        "cell_precision": round(correct_cells / pred_cells, 4) if pred_cells else 0.0,
        "suspect_cells": suspect_cells,
        "suspect_slots": suspect_slots,
        "mean_angle_deg": round(float(np.mean([float(item["angle_deg"]) for item in entries])), 3)
        if entries
        else 0.0,
    }


def evaluate_layout(
    dataset: str = "dsbi_dots",
    part: str = "val",
    *,
    dot_weights: str | Path,
    cell_weights: str | Path,
    confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
    cell_confidence: float = DEFAULT_CELL_CONFIDENCE,
    device: str = "0",
    input_size: int = 1280,
    limit: int | None = None,
) -> dict[str, Any]:
    """在正面页面上评估生产版面识别链路。

    Args:
        dataset: 派生凸点数据集名。
        part: 数据划分（train/val/test）。
        dot_weights: 单类凸点 YOLO 的 PyTorch 权重路径。
        cell_weights: 63 类盲符格版面 YOLO 的 ONNX 路径。
        confidence_threshold: 凸点确认阈值。
        cell_confidence: 盲符格候选的进入阈值。
        device: PyTorch 设备。
        input_size: 凸点模型输入边长。
        limit: 仅评估前 N 张正面页（调试用）。

    Returns:
        含 ``method``、``scope``、``metrics``、``per_image``、``skipped_verso`` 的评估报告。
    """
    samples, records, assignments, base = _load_dataset(dataset)
    all_ids = [sample_id for sample_id, assigned in assignments.items() if assigned == part]
    if not all_ids:
        raise BrailleInputError(f"数据集 {dataset} 的 {part} 划分为空")
    recto_ids = [sample_id for sample_id in all_ids if _is_recto(sample_id)]
    skipped_verso = len(all_ids) - len(recto_ids)
    if limit is not None and limit > 0:
        recto_ids = recto_ids[:limit]
    if not recto_ids:
        raise BrailleInputError(f"数据集 {dataset} 的 {part} 划分中没有正面（recto）页面")

    dot_detector = TorchDotDetector(
        Path(dot_weights),
        input_size=int(input_size),
        iou_threshold=0.3,
        max_detections=4000,
        device=device,
    )
    cell_detector = OnnxCellDetector(
        Path(cell_weights),
        conf_threshold=float(cell_confidence),
        iou_threshold=DEFAULT_CELL_NMS_IOU,
        max_detections=DEFAULT_MAX_CELLS,
    )
    image_root = base / "yolo" / "images" / part
    started = time.perf_counter()
    entries: list[dict[str, Any]] = []
    for index, sample_id in enumerate(recto_ids, start=1):
        _ = samples.get(sample_id)
        record = records.get(sample_id)
        if record is None:
            raise BrailleInputError(f"样本缺少盲符格真值记录：{sample_id}")
        image_path = image_root / sample_id
        image = cv2.imdecode(np.fromfile(image_path, dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            raise BrailleInputError(f"无法读取图片：{image_path}")
        upright, matrix, angle = prepare_upright(image)
        inverse = _inverse_affine(matrix)
        dot_candidates = dot_detector.detect(upright, conf_threshold=0.03)
        cell_candidates = cell_detector.detect(upright)
        result = recognize_layout(
            upright,
            cell_candidates,
            dot_candidates,
            confidence_threshold=float(confidence_threshold),
        )

        gt_cells: list[tuple[float, float, int]] = []
        for cell in record.get("cells", []):
            ccx, ccy = _box_center(cell["cell_box"])
            gt_cells.append((ccx, ccy, int(cell["mask"])))
        pred_cells: list[tuple[float, float, int]] = []
        for cell in result.get("cells", []):
            ccx, ccy = _box_center(cell["cell_box"])
            ocx, ocy = _map_point_to_original(ccx, ccy, inverse)
            pred_cells.append((ocx, ocy, int(cell["mask"])))

        gt_arr = np.asarray([(c[0], c[1]) for c in gt_cells], dtype=np.float64).reshape(-1, 2)
        pred_arr = np.asarray([(c[0], c[1]) for c in pred_cells], dtype=np.float64).reshape(-1, 2)
        cell_pitch_est = 52.0
        if len(gt_arr) >= 4:
            sorted_x = np.sort(gt_arr[:, 0])
            dxs = np.diff(sorted_x)
            dxs = dxs[(dxs > 25.0) & (dxs < 90.0)]
            if dxs.size:
                cell_pitch_est = (
                    float(np.median(dxs[dxs > 35.0]))
                    if np.any(dxs > 35.0)
                    else float(np.median(dxs))
                )
        tolerance = max(12.0, 0.45 * cell_pitch_est)
        pairs, _unmatched_gt, _unmatched_pred = _match_points(gt_arr, pred_arr, tolerance)
        correct_cells = sum(1 for gi, pi in pairs if gt_cells[gi][2] == pred_cells[pi][2])
        stats = result.get("stats", {})
        entries.append(
            {
                "id": sample_id,
                "angle_deg": round(float(angle), 3),
                "gt_cells": len(gt_cells),
                "pred_cells": len(pred_cells),
                "matched_cells": len(pairs),
                "correct_cells": correct_cells,
                "cell_recall": round(len(pairs) / len(gt_cells), 4) if gt_cells else 0.0,
                "char_accuracy": round(correct_cells / len(gt_cells), 4) if gt_cells else 0.0,
                "suspect_cells": int(stats.get("suspected_missing_cells", 0)),
                "suspect_slots": int(stats.get("suspected_missing_slots", 0)),
                "dot_count": int(stats.get("dot_count", 0)),
                "rejected_cells": int(stats.get("rejected_cells", 0)),
                "progress": f"{index}/{len(recto_ids)}",
            }
        )
    return {
        "method": "layout",
        "method_label": "双 YOLO 版面识别（单类凸点 + 63 类盲符格）",
        "dataset": dataset,
        "part": part,
        "confidence_threshold": float(confidence_threshold),
        "scope": "recto_raised_side",
        "scope_note": "仅评估正面（recto）凸点页面；背面（verso）压痕成像不在系统适用范围。",
        "skipped_verso": skipped_verso,
        "elapsed_s": round(time.perf_counter() - started, 2),
        "matching": {
            "cell_tolerance_px": tolerance,
            "rule": "原图坐标一对一最近邻匹配，中心距离不超过容差；标签一致计为识别正确。",
        },
        "metrics": _summarize(entries),
        "per_image": entries,
    }
