"""凸点检测与盲符识别评估：YOLO 与图像处理基线的统一对比口径。

评估流程模拟生产：原图先按预处理估计倾斜并摆正 → 检测凸点 → 凸点网格拟合与
2×3 点阵识别；最后把预测坐标映射回原图，与真值逐点/逐格一对一匹配。
"""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from odplatform.braille.dot_detector import OnnxDotDetector, TorchDotDetector
from odplatform.braille.dot_recognition import CANDIDATE_CONFIDENCE as DEFAULT_CANDIDATE_CONFIDENCE
from odplatform.braille.dot_recognition import (
    DEFAULT_CONFIDENCE_THRESHOLD,
    recognize_dots,
)
from odplatform.braille.errors import BrailleInputError
from odplatform.braille.preprocess import PreprocessParams, _choose_polarity, estimate_skew
from odplatform.braille.traditional import detect_traditional_dots
from odplatform.common.fileio import read_json, read_jsonl
from odplatform.common.paths import processed_dir


def prepare_upright(image_bgr: np.ndarray) -> tuple[np.ndarray, np.ndarray | None, float]:
    """估计倾斜角并在 8° 内摆正图像，返回（摆正图，正变换矩阵或 None，角度）。"""
    gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY) if image_bgr.ndim == 3 else image_bgr
    params = PreprocessParams(max_side=0)
    polarity = _choose_polarity(gray, params.polarity)
    angle = float(estimate_skew(gray, max_angle=params.max_skew_deg, polarity=polarity))
    h, w = gray.shape[:2]
    if 0.05 <= abs(angle) <= params.max_skew_deg:
        matrix = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), angle, 1.0)
        upright = cv2.warpAffine(
            image_bgr, matrix, (w, h), flags=cv2.INTER_LINEAR, borderValue=(255, 255, 255)
        )
        return upright, matrix, angle
    return image_bgr.copy(), None, 0.0


def _inverse_affine(matrix: np.ndarray | None) -> np.ndarray | None:
    """返回 2×3 仿射矩阵的逆矩阵；None 时返回 None。"""
    if matrix is None:
        return None
    return cv2.invertAffineTransform(matrix)


def _map_box_to_original(box: list[float], inverse: np.ndarray | None) -> list[float]:
    """把摆正坐标系中的框映射回原图（取四角仿射后的外接框）。"""
    if inverse is None:
        return [round(float(v), 2) for v in box]
    x1, y1, x2, y2 = (float(v) for v in box)
    corners = np.asarray(
        [[x1, y1, 1.0], [x2, y1, 1.0], [x2, y2, 1.0], [x1, y2, 1.0]], dtype=np.float64
    )
    mapped = corners @ inverse.T
    return [
        round(float(mapped[:, 0].min()), 2),
        round(float(mapped[:, 1].min()), 2),
        round(float(mapped[:, 0].max()), 2),
        round(float(mapped[:, 1].max()), 2),
    ]


def _map_point_to_original(x: float, y: float, inverse: np.ndarray | None) -> tuple[float, float]:
    """把单个点从摆正坐标系映射回原图。"""
    if inverse is None:
        return float(x), float(y)
    out = inverse @ np.asarray([x, y, 1.0], dtype=np.float64)
    return float(out[0]), float(out[1])


def _load_dataset(dataset: str) -> tuple[dict[str, Any], dict[str, Any], dict[str, str], Path]:
    """读取派生凸点数据集的样本、格记录、划分与根目录。"""
    base = processed_dir(dataset)
    manifest_path = base / "manifest.jsonl"
    cells_path = base / "dots_cells.jsonl"
    split_path = base / "split.json"
    if not (manifest_path.is_file() and cells_path.is_file() and split_path.is_file()):
        raise BrailleInputError(
            f"找不到凸点数据集 {dataset} 的 manifest/dots_cells/split",
            hint="先运行 odp dots derive --source dsbi --name dsbi_dots",
        )
    samples = {row["id"]: row for row in read_jsonl(manifest_path)}
    records = {row["id"]: row for row in read_jsonl(cells_path)}
    split = read_json(split_path)
    assignments = split.get("assignments") or {}
    return samples, records, assignments, base


def _median_neighbor_distance(points: np.ndarray) -> float:
    """计算点集最近邻距离的中位数（用于自动设定匹配容差）。"""
    if len(points) < 2:
        return 22.0
    diff = points[:, None, :] - points[None, :, :]
    dist = np.sqrt((diff**2).sum(axis=-1))
    np.fill_diagonal(dist, np.inf)
    values = dist.min(axis=1)
    values = values[(values > 2.0) & (values < 120.0)]
    return float(np.median(values)) if values.size else 22.0


def _match_points(
    gt_points: np.ndarray,
    pred_points: np.ndarray,
    tolerance: float,
) -> tuple[list[tuple[int, int]], list[int], list[int]]:
    """一对一最近邻匹配（距离 ≤ 容差），返回匹配对、未匹配真值与未匹配预测索引。"""
    if len(gt_points) == 0 or len(pred_points) == 0:
        return [], list(range(len(gt_points))), list(range(len(pred_points)))
    diff = gt_points[:, None, :] - pred_points[None, :, :]
    dist = np.sqrt((diff**2).sum(axis=-1))
    candidates: list[tuple[float, int, int]] = []
    near_gt = dist.min(axis=1)
    dist.min(axis=0)
    for gi in np.where(near_gt <= tolerance)[0]:
        for pi in np.where(dist[gi] <= tolerance)[0]:
            candidates.append((float(dist[gi, pi]), int(gi), int(pi)))
    candidates.sort()
    used_gt: set[int] = set()
    used_pred: set[int] = set()
    pairs: list[tuple[int, int]] = []
    for _d, gi, pi in candidates:
        if gi in used_gt or pi in used_pred:
            continue
        used_gt.add(gi)
        used_pred.add(pi)
        pairs.append((gi, pi))
    unmatched_gt = [i for i in range(len(gt_points)) if i not in used_gt]
    unmatched_pred = [i for i in range(len(pred_points)) if i not in used_pred]
    return pairs, unmatched_gt, unmatched_pred


def _box_center(box: list[float]) -> tuple[float, float]:
    """返回框的中心坐标。"""
    return (float(box[0]) + float(box[2])) / 2.0, (float(box[1]) + float(box[3])) / 2.0


def _make_detector(
    kind: str, weights: str | Path | None, device: str, input_size: int
) -> tuple[Any, Callable[[np.ndarray], list[dict[str, Any]]]]:
    """按类型创建检测函数。"""
    if kind == "traditional":
        return None, lambda image: detect_traditional_dots(image)
    if weights is None:
        raise BrailleInputError("YOLO 评估必须提供 --weights 权重路径")
    weights_path = Path(weights)
    if kind == "yolo":
        detector = TorchDotDetector(weights_path, input_size=input_size, device=device)
        return detector, lambda image: detector.detect(image)
    if kind == "yolo_onnx":
        detector = OnnxDotDetector(weights_path, input_size=input_size)
        return detector, lambda image: detector.detect(image)
    raise BrailleInputError(f"未知的检测器类型：{kind}", hint="可选 yolo / yolo_onnx / traditional")


def _summarize(entries: list[dict[str, Any]]) -> dict[str, Any]:
    """汇总总体与分变体的凸点/盲符指标。"""

    def aggregate(rows: list[dict[str, Any]]) -> dict[str, Any]:
        gt_dots = sum(item["gt_dots"] for item in rows)
        pred_dots = sum(item["pred_dots"] for item in rows)
        tp_dots = sum(item["tp_dots"] for item in rows)
        gt_cells = sum(item["gt_cells"] for item in rows)
        matched_cells = sum(item["matched_cells"] for item in rows)
        correct_cells = sum(item["correct_cells"] for item in rows)
        pred_cells = sum(item["pred_cells"] for item in rows)
        precision = tp_dots / pred_dots if pred_dots else 0.0
        recall = tp_dots / gt_dots if gt_dots else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        return {
            "images": len(rows),
            "gt_dots": int(gt_dots),
            "pred_dots": int(pred_dots),
            "tp_dots": int(tp_dots),
            "fp_dots": int(pred_dots - tp_dots),
            "fn_dots": int(gt_dots - tp_dots),
            "dot_precision": round(precision, 4),
            "dot_recall": round(recall, 4),
            "dot_f1": round(f1, 4),
            "gt_cells": int(gt_cells),
            "pred_cells": int(pred_cells),
            "matched_cells": int(matched_cells),
            "correct_cells": int(correct_cells),
            "cell_recall": round(matched_cells / gt_cells, 4) if gt_cells else 0.0,
            "char_accuracy": round(correct_cells / gt_cells, 4) if gt_cells else 0.0,
            "cell_precision": round(correct_cells / pred_cells, 4) if pred_cells else 0.0,
        }

    overall = aggregate(entries)
    variants: dict[str, Any] = {}
    by_variant: dict[str, list[dict[str, Any]]] = {}
    for entry in entries:
        variant = entry.get("variant")
        if variant:
            by_variant.setdefault(str(variant), []).append(entry)
    for variant, rows in sorted(by_variant.items()):
        variants[variant] = aggregate(rows)
    return {"overall": overall, "variants": variants}


def evaluate_dataset(
    kind: str,
    dataset: str,
    part: str,
    *,
    weights: str | Path | None = None,
    confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
    device: str = "0",
    input_size: int = 1280,
    limit: int | None = None,
    progress_callback: Callable[[int, int, str], None] | None = None,
) -> dict[str, Any]:
    """在指定派生凸点数据集的划分上评估一种检测方法。

    Args:
        kind: ``"yolo"``（PyTorch 权重）、``"yolo_onnx"``（ONNX 权重）或 ``"traditional"``。
        dataset: 派生凸点数据集名（如 dsbi_dots、dsbi_dots_mobile）。
        part: ``train`` / ``val`` / ``test``。
        weights: YOLO 权重路径；traditional 时忽略。
        confidence_threshold: 判定已检测凸点的置信度阈值。
        device: PyTorch 设备。
        input_size: YOLO 推理输入边长。
        limit: 仅评估前 N 张（调试用）。
        progress_callback: 进度回调 (已处理数, 总数, 当前样本 id)。

    Returns:
        包含 method、dataset、part、threshold、metrics、per_image 的报告字典。
    """
    _samples, records, assignments, base = _load_dataset(dataset)
    ids = [sample_id for sample_id, assigned in assignments.items() if assigned == part]
    if not ids:
        raise BrailleInputError(f"数据集 {dataset} 的 {part} 划分为空")
    if limit is not None and limit > 0:
        ids = ids[:limit]
    image_root = base / "yolo" / "images" / part
    detector, detect_fn = _make_detector(kind, weights, device, input_size)
    del detector
    started = time.perf_counter()
    entries: list[dict[str, Any]] = []
    total = len(ids)
    for index, sample_id in enumerate(ids, start=1):
        record = records.get(sample_id)
        if record is None:
            raise BrailleInputError(f"样本缺少凸点真值记录：{sample_id}")
        image_path = image_root / sample_id
        image = cv2.imdecode(np.fromfile(image_path, dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            raise BrailleInputError(f"无法读取图片：{image_path}")
        upright, matrix, angle = prepare_upright(image)
        inverse = _inverse_affine(matrix)
        predictions_upright = detect_fn(upright)
        predictions_upright = [
            det
            for det in predictions_upright
            if float(det.get("confidence", 0.0)) >= confidence_threshold
        ]
        # 映射回原图后用于与真值比较。
        predictions_original = []
        for det in predictions_upright:
            cx, cy = _box_center(det["box"])
            ocx, ocy = _map_point_to_original(cx, cy, inverse)
            predictions_original.append(
                {
                    "box": _map_box_to_original(det["box"], inverse),
                    "confidence": float(det.get("confidence", 0.0)),
                    "center": (ocx, ocy),
                }
            )
        gt_dots: list[tuple[float, float]] = []
        gt_cells: list[tuple[float, float, int]] = []
        for cell in record.get("cells", []):
            cb = cell["cell_box"]
            ccx, ccy = _box_center(cb)
            gt_cells.append((ccx, ccy, int(cell["mask"])))
            for slot in cell.get("slots", []):
                if slot.get("present"):
                    sx, sy = _box_center(slot["box"])
                    gt_dots.append((sx, sy))
        gt_dot_arr = np.asarray(gt_dots, dtype=np.float64).reshape(-1, 2)
        gt_cell_arr = np.asarray([(c[0], c[1]) for c in gt_cells], dtype=np.float64).reshape(-1, 2)
        pred_dot_arr = np.asarray(
            [p["center"] for p in predictions_original], dtype=np.float64
        ).reshape(-1, 2)
        dot_nn = _median_neighbor_distance(gt_dot_arr)
        dot_tol = max(4.0, 0.35 * dot_nn)
        dot_pairs, unmatched_gt_dots, unmatched_pred_dots = _match_points(
            gt_dot_arr, pred_dot_arr, dot_tol
        )
        tp_dots = len(dot_pairs)
        # 网格拟合与识别在摆正坐标系执行（与生产一致）。
        recognition = recognize_dots(
            upright,
            predictions_upright,
            confidence_threshold=confidence_threshold,
            candidate_confidence=min(DEFAULT_CANDIDATE_CONFIDENCE, confidence_threshold),
        )
        pred_cells_original: list[tuple[float, float, int]] = []
        for line in recognition.get("lines", []):
            for cell in line.get("cells", []):
                cb = cell["cell_box"]
                ccx, ccy = _box_center(cb)
                ocx, ocy = _map_point_to_original(ccx, ccy, inverse)
                pred_cells_original.append((ocx, ocy, int(cell["mask"])))
        pred_cell_arr = np.asarray(
            [(c[0], c[1]) for c in pred_cells_original], dtype=np.float64
        ).reshape(-1, 2)
        # 估计真值格距（同页相邻格中心中位数），格匹配容差取其 0.45 倍。
        cell_pitch_est = 52.0
        if len(gt_cell_arr) >= 4:
            sorted_x = np.sort(gt_cell_arr[:, 0])
            dxs = np.diff(sorted_x)
            dxs = dxs[(dxs > 25.0) & (dxs < 90.0)]
            if dxs.size:
                # 同列不同行的 x 几乎相同，取显著间隔的下四分位更接近格距。
                cell_pitch_est = (
                    float(np.median(dxs[dxs > 35.0]))
                    if np.any(dxs > 35.0)
                    else float(np.median(dxs))
                )
        cell_tol = max(12.0, 0.45 * cell_pitch_est)
        cell_pairs, _unmatched_gt_cells, _unmatched_pred_cells = _match_points(
            gt_cell_arr, pred_cell_arr, cell_tol
        )
        matched_cells = len(cell_pairs)
        correct_cells = sum(
            1 for gi, pi in cell_pairs if gt_cells[gi][2] == pred_cells_original[pi][2]
        )
        entry = {
            "id": sample_id,
            "variant": record.get("variant", ""),
            "angle_deg": round(float(angle), 3),
            "gt_dots": len(gt_dots),
            "pred_dots": len(predictions_original),
            "tp_dots": tp_dots,
            "gt_cells": len(gt_cells),
            "pred_cells": len(pred_cells_original),
            "matched_cells": matched_cells,
            "correct_cells": correct_cells,
            "dot_tolerance_px": round(dot_tol, 2),
            "cell_tolerance_px": round(cell_tol, 2),
        }
        entries.append(entry)
        del record, unmatched_gt_dots, unmatched_pred_dots
        if progress_callback is not None:
            progress_callback(index, total, sample_id)
    elapsed = time.perf_counter() - started
    summary = _summarize(entries)
    method_label = {
        "yolo": "YOLO（PyTorch）",
        "yolo_onnx": "YOLO（ONNX）",
        "traditional": "传统图像处理（高斯差分+连通域）",
    }.get(kind, kind)
    report = {
        "schema": "odp.dots.eval.v1",
        "method": kind,
        "method_label": method_label,
        "dataset": dataset,
        "part": part,
        "weights": str(weights) if weights is not None else None,
        "confidence_threshold": float(confidence_threshold),
        "input_size": int(input_size),
        "matching": {
            "dot": "中心点一对一最近邻，容差 = max(4, 0.35 × 真值最近邻点距中位数)",
            "cell": "格中心一对一最近邻（容差≈0.45×格距），掩码完全相同记为正确",
        },
        "elapsed_seconds": round(elapsed, 2),
        "metrics": summary["overall"],
        "variants": summary["variants"],
        "per_image": entries,
    }
    return report
