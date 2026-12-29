"""推理后处理：对原始预测做类别无关的保守重复框抑制。

盲文页面里每个盲符只应有一个类别，但训练时类别间互斥并不会阻止模型在不同
类别上给出位置重叠的重复框。这里只合并几何上几乎完全重合的框（IoU 高于阈值），
保留置信度更高的一项；不处理错类、错位或漏检，调用方需在结果中如实记录
被抑制框的数量。
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from odplatform.infer.errors import InferError


def _box_iou(first: Sequence[float], second: Sequence[float]) -> float:
    """计算两个 xyxy 框的交并比。"""
    x1 = max(first[0], second[0])
    y1 = max(first[1], second[1])
    x2 = min(first[2], second[2])
    y2 = min(first[3], second[3])
    width = max(0.0, x2 - x1)
    height = max(0.0, y2 - y1)
    intersection = width * height
    area_first = max(0.0, first[2] - first[0]) * max(0.0, first[3] - first[1])
    area_second = max(0.0, second[2] - second[0]) * max(0.0, second[3] - second[1])
    union = area_first + area_second - intersection
    return intersection / union if union > 0 else 0.0


def suppress_duplicate_predictions(
    predictions: Sequence[Mapping[str, Any]],
    iou_threshold: float = 0.8,
) -> tuple[list[dict[str, Any]], int]:
    """抑制类别无关、几何高度重合的重复预测，保留置信度最高者。

    Args:
        predictions: 原始预测列表，每项至少有 ``conf`` 与 xyxy 的 ``box``。
        iou_threshold: 两框 IoU 严格大于该阈值时视为重复，须在 (0, 1] 内。

    Returns:
        ``(保留的预测列表, 被抑制的数量)``；保留项维持输入原顺序，便于追溯。

    Raises:
        InferError: 阈值越界，或预测项缺少字段、坐标/置信度非法。
    """
    if (
        isinstance(iou_threshold, bool)
        or not isinstance(iou_threshold, (int, float))
        or not math.isfinite(float(iou_threshold))
        or not 0.0 < float(iou_threshold) <= 1.0
    ):
        raise InferError(
            f"后处理去重 IoU 阈值必须在 (0, 1] 范围内，当前为 {iou_threshold!r}",
            hint="请使用 0.8 这样的数值；如需关闭后处理请不传该参数或使用 --no-dedupe",
        )
    items: list[tuple[int, float, tuple[float, float, float, float]]] = []
    for index, raw in enumerate(predictions):
        try:
            confidence = float(raw["conf"])
            box = raw["box"]
            if len(box) != 4:
                raise ValueError("box 长度不是 4")
            coords = tuple(float(value) for value in box)
        except (KeyError, TypeError, ValueError) as exc:
            raise InferError(
                f"第 {index + 1} 个原始预测格式不合法：{raw!r}",
                hint="预测应包含 conf 与 xyxy 的 box，请检查推理后端输出",
            ) from exc
        if not math.isfinite(confidence) or not 0.0 <= confidence <= 1.0:
            raise InferError(
                f"第 {index + 1} 个原始预测的置信度不合法：{confidence!r}",
                hint="置信度应在 [0, 1] 范围内，请检查推理后端输出",
            )
        if (
            not all(math.isfinite(value) for value in coords)
            or coords[2] < coords[0]
            or coords[3] < coords[1]
        ):
            raise InferError(
                f"第 {index + 1} 个原始预测的坐标不合法：{box!r}",
                hint="检测框应为 (x1, y1, x2, y2) 且 x2>=x1、y2>=y1",
            )
        items.append((index, confidence, (coords[0], coords[1], coords[2], coords[3])))

    order = sorted(items, key=lambda item: (-item[1], item[0]))
    kept: list[tuple[int, tuple[float, float, float, float]]] = []
    removed = 0
    for index, _confidence, box in order:
        if any(_box_iou(box, other_box) > float(iou_threshold) for _, other_box in kept):
            removed += 1
            continue
        kept.append((index, box))
    kept_ids = {index for index, _ in kept}
    return [
        dict(predictions[index]) for index in range(len(predictions)) if index in kept_ids
    ], removed
