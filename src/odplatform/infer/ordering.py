"""推理结果整理：把模型输出整理成带阅读顺序的盲符检测记录。"""

from __future__ import annotations

import math
import statistics
from collections.abc import Mapping, Sequence
from typing import Any

from odplatform.infer.errors import InferError


def braille_dots(class_id: int) -> list[int]:
    """把 0–62 的类别号还原成 6 个凸点是否存在的列表（按点 1、2、3、4、5、6）。

    类别号 0–62 对应盲文点位掩码 1–63：第 i 个点（从 1 开始）对应掩码的第 i−1 位。
    例如 b27（掩码 27）对应点 1、2、4、5，返回 ``[1, 1, 0, 1, 1, 0]``。
    """
    if isinstance(class_id, bool) or not isinstance(class_id, int):
        raise InferError(f"类别号必须是整数，当前为 {class_id!r}", hint="请检查模型输出的类别号")
    if not 0 <= class_id <= 62:
        raise InferError(
            f"类别号 {class_id} 超出 b01–b63 的范围",
            hint="请确认模型类别表与训练数据一致，盲符类别应为 63 类",
        )
    mask = class_id + 1
    return [(mask >> bit) & 1 for bit in range(6)]


def order_detections(
    predictions: Sequence[Mapping[str, Any]], classes: Sequence[str]
) -> list[dict[str, Any]]:
    """把一张图的原始预测整理为带行号、行内位置与全局阅读顺序的检测列表。

    原始预测每项含 ``cls``（整数类别号）、``conf``、``box``（xyxy）。
    排序规则：先按检测框中心 y 聚成文本行（容差为框高中位数的 0.6 倍），
    行按中心 y 从小到大，行内按中心 x 从左到右；同一坐标时保持输入顺序。
    该排序面向已经摆正的盲文页面，便于后续按盲文方阅读顺序做转写。

    Args:
        predictions: 模型对单张图片的原始预测列表。
        classes: 按类别号排列的类别名，长度必须为 63。

    Returns:
        每项含 ``order``、``line``、``position_in_line``、``class_id``、``label``、
        ``dots``、``confidence``、``box`` 的字典列表。

    Raises:
        InferError: 类别表长度不是 63，或预测项缺字段、坐标非法、类别号越界。
    """
    names = tuple(str(name) for name in classes)
    if len(names) != 63:
        raise InferError(
            f"盲文盲符类别表应有 63 项，当前为 {len(names)} 项",
            hint="请重新执行 odp model build 生成正确的模型卡与类别表",
        )
    items: list[dict[str, Any]] = []
    for index, raw in enumerate(predictions):
        try:
            class_id = int(raw["cls"])
            confidence = float(raw["conf"])
            raw_box = raw["box"]
            if len(raw_box) != 4:
                raise ValueError("box 长度不是 4")
            x1, y1, x2, y2 = (float(value) for value in raw_box)
        except (KeyError, TypeError, ValueError) as exc:
            raise InferError(
                f"第 {index + 1} 个预测的格式不合法：{raw!r}",
                hint="预测应包含 cls、conf 与 xyxy 的 box；请检查推理后端输出",
            ) from exc
        if not 0 <= class_id < 63:
            raise InferError(
                f"第 {index + 1} 个预测的类别号 {class_id} 超出 b01–b63 的范围",
                hint="请确认模型类别数与模型卡的 63 类类别表一致",
            )
        values = (x1, y1, x2, y2, confidence)
        if not all(math.isfinite(value) for value in values):
            raise InferError(
                f"第 {index + 1} 个预测含有非有限数值：{raw!r}",
                hint="请检查模型权重与输入图片是否正常",
            )
        if x2 < x1 or y2 < y1:
            raise InferError(
                f"第 {index + 1} 个预测的检测框坐标顺序不合法：{raw_box!r}",
                hint="检测框应为 (x1, y1, x2, y2) 且 x2>=x1、y2>=y1",
            )
        if not 0.0 <= confidence <= 1.0:
            raise InferError(
                f"第 {index + 1} 个预测的置信度 {confidence!r} 不在 [0, 1] 范围内",
                hint="请检查模型输出与推理后端",
            )
        items.append(
            {
                "index": index,
                "class_id": class_id,
                "confidence": confidence,
                "box": (x1, y1, x2, y2),
                "cx": (x1 + x2) / 2.0,
                "cy": (y1 + y2) / 2.0,
                "height": y2 - y1,
            }
        )
    if not items:
        return []

    tolerance = max(1.0, statistics.median(item["height"] for item in items) * 0.6)
    items.sort(key=lambda item: (item["cy"], item["cx"], item["index"]))
    rows: list[dict[str, Any]] = []
    for item in items:
        if rows and abs(item["cy"] - rows[-1]["center"]) <= tolerance:
            rows[-1]["items"].append(item)
            row_items = rows[-1]["items"]
            rows[-1]["center"] = sum(entry["cy"] for entry in row_items) / len(row_items)
        else:
            rows.append({"center": item["cy"], "items": [item]})
    rows.sort(key=lambda row: row["center"])

    ordered: list[dict[str, Any]] = []
    for line_number, row in enumerate(rows, start=1):
        row["items"].sort(key=lambda item: (item["cx"], item["cy"], item["index"]))
        for position, item in enumerate(row["items"], start=1):
            ordered.append(
                {
                    "order": len(ordered) + 1,
                    "line": line_number,
                    "position_in_line": position,
                    "class_id": item["class_id"],
                    "label": names[item["class_id"]],
                    "dots": braille_dots(item["class_id"]),
                    "confidence": round(item["confidence"], 6),
                    "box": [round(value, 2) for value in item["box"]],
                }
            )
    return ordered
