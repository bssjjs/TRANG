"""评估结果的纯计算：预测与标注匹配、阈值扫描、分书/分域/点位/混淆分析。

这里不加载模型、不读写文件，输入都是普通字典与列表，方便单独测试。
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

Box = tuple[float, float, float, float]


def box_iou(first: Sequence[float], second: Sequence[float]) -> float:
    """计算两个 xyxy 框的交并比；没有重叠或面积为 0 时返回 0。"""
    x1 = max(float(first[0]), float(second[0]))
    y1 = max(float(first[1]), float(second[1]))
    x2 = min(float(first[2]), float(second[2]))
    y2 = min(float(first[3]), float(second[3]))
    width = x2 - x1
    height = y2 - y1
    if width <= 0 or height <= 0:
        return 0.0
    intersection = width * height
    area_first = max(0.0, float(first[2]) - float(first[0])) * max(
        0.0, float(first[3]) - float(first[1])
    )
    area_second = max(0.0, float(second[2]) - float(second[0])) * max(
        0.0, float(second[3]) - float(second[1])
    )
    union = area_first + area_second - intersection
    if union <= 0:
        return 0.0
    return intersection / union


def class_aware_match(
    gt_objects: Sequence[Mapping[str, Any]],
    predictions: Sequence[Mapping[str, Any]],
    iou_threshold: float = 0.5,
) -> dict[str, Any]:
    """按置信度从高到低做类别感知的一对一匹配，IoU ≥ 阈值且类别相同才算命中。

    Returns:
        ``matches``（gt 下标, 预测下标）列表、``unmatched_gt`` 与 ``unmatched_preds`` 下标列表。
    """
    matched_gt: set[int] = set()
    matches: list[tuple[int, int]] = []
    unmatched_preds: list[int] = []
    order = sorted(
        range(len(predictions)), key=lambda i: float(predictions[i]["conf"]), reverse=True
    )
    for pred_index in order:
        prediction = predictions[pred_index]
        best_index = -1
        best_iou = iou_threshold
        for gt_index, truth in enumerate(gt_objects):
            if gt_index in matched_gt or truth["cls"] != prediction["cls"]:
                continue
            overlap = box_iou(truth["box"], prediction["box"])
            if overlap >= best_iou and (best_index < 0 or overlap > best_iou):
                best_index = gt_index
                best_iou = overlap
        if best_index >= 0:
            matched_gt.add(best_index)
            matches.append((best_index, pred_index))
        else:
            unmatched_preds.append(pred_index)
    unmatched_gt = [index for index in range(len(gt_objects)) if index not in matched_gt]
    return {"matches": matches, "unmatched_gt": unmatched_gt, "unmatched_preds": unmatched_preds}


def any_class_match(
    gt_objects: Sequence[Mapping[str, Any]],
    predictions: Sequence[Mapping[str, Any]],
    iou_threshold: float = 0.5,
) -> dict[str, Any]:
    """不看类别、只按位置做的一对一匹配，用来统计定位召回与点位/混淆。"""
    matched_gt: set[int] = set()
    matches: list[tuple[int, int]] = []
    unmatched_preds: list[int] = []
    order = sorted(
        range(len(predictions)), key=lambda i: float(predictions[i]["conf"]), reverse=True
    )
    for pred_index in order:
        prediction = predictions[pred_index]
        best_index = -1
        best_iou = iou_threshold
        for gt_index, truth in enumerate(gt_objects):
            if gt_index in matched_gt:
                continue
            overlap = box_iou(truth["box"], prediction["box"])
            if overlap >= best_iou and (best_index < 0 or overlap > best_iou):
                best_index = gt_index
                best_iou = overlap
        if best_index >= 0:
            matched_gt.add(best_index)
            matches.append((best_index, pred_index))
        else:
            unmatched_preds.append(pred_index)
    unmatched_gt = [index for index in range(len(gt_objects)) if index not in matched_gt]
    return {"matches": matches, "unmatched_gt": unmatched_gt, "unmatched_preds": unmatched_preds}


def _ratio(numerator: float, denominator: float) -> float:
    """安全除法：分母为 0 时按 0.0 处理，避免报告里出现 NaN。"""
    return float(numerator) / float(denominator) if denominator else 0.0


def _prf(tp: int, fp: int, fn: int) -> dict[str, float]:
    """由 TP/FP/FN 计算精确率、召回率与 F1。"""
    precision = _ratio(tp, tp + fp)
    recall = _ratio(tp, tp + fn)
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0
    return {
        "precision": round(precision, 6),
        "recall": round(recall, 6),
        "f1": round(f1, 6),
    }


def threshold_sweep(
    gt_by_image: Mapping[str, Sequence[Mapping[str, Any]]],
    pred_by_image: Mapping[str, Sequence[Mapping[str, Any]]],
    image_ids: Iterable[str],
    thresholds: Iterable[float],
    iou_threshold: float = 0.5,
) -> list[dict[str, Any]]:
    """在一组置信度阈值上统计验证集的整体 P/R/F1（类别感知，IoU≥0.5）。

    传入的预测应是低置信度阈值（例如 0.001）下 NMS 之后的结果；这里只按置信度过滤，
    与“把 conf 设为该阈值再跑 NMS”的结果在高分框上一致，但速度快得多。
    """
    ids = list(image_ids)
    rows: list[dict[str, Any]] = []
    for threshold in thresholds:
        tp = fp = fn = 0
        localized = gt_total = 0
        for image_id in ids:
            truths = list(gt_by_image.get(image_id, []))
            preds = [p for p in pred_by_image.get(image_id, []) if float(p["conf"]) >= threshold]
            gt_total += len(truths)
            class_match = class_aware_match(truths, preds, iou_threshold)
            tp += len(class_match["matches"])
            fp += len(class_match["unmatched_preds"])
            fn += len(class_match["unmatched_gt"])
            localized += len(any_class_match(truths, preds, iou_threshold)["matches"])
        rows.append(
            {
                "threshold": round(float(threshold), 4),
                "tp": tp,
                "fp": fp,
                "fn": fn,
                **_prf(tp, fp, fn),
                "localization_recall": round(_ratio(localized, gt_total), 6),
            }
        )
    return rows


def choose_threshold(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """从阈值扫描结果里选 F1 最高的一档；并列时取精确率更高、阈值更高的一档。"""
    if not rows:
        raise ValueError("阈值扫描结果为空")
    return max(
        rows,
        key=lambda row: (
            float(row["f1"]),
            float(row["precision"]),
            float(row["threshold"]),
        ),
    )


def _new_counter() -> dict[str, int]:
    """一个分组计数器：图片、标注、预测、命中、误检、漏检与定位命中。"""
    return {"images": 0, "gt": 0, "pred": 0, "tp": 0, "fp": 0, "fn": 0, "localized": 0}
