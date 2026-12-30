"""Web 分数与平均分的统一格式化：按十进制表示四舍五入（half-up）到两位小数。"""

from __future__ import annotations

import math
from collections.abc import Iterable
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation, localcontext
from typing import Any

SCORE_QUANTUM = Decimal("0.01")


def _to_decimal(value: Any) -> Decimal | None:
    """把分数值解析为有限十进制数；空值、布尔、非数字与非有限数返回 None。"""
    if value is None or isinstance(value, bool):
        return None
    text = value.strip() if isinstance(value, str) else str(value)
    if not text:
        return None
    try:
        number = float(text)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    try:
        parsed = Decimal(text)
    except InvalidOperation:
        return None
    return parsed if parsed.is_finite() else None


def _quantize(value: Decimal) -> Decimal:
    """按 half-up 把十进制数舍入到两位小数，并把负零归一为 0.00。"""
    with localcontext() as context:
        context.prec = max(28, value.adjusted() + 4)
        rounded = value.quantize(SCORE_QUANTUM, rounding=ROUND_HALF_UP)
    return Decimal("0.00") if rounded == 0 else rounded


def format_score(value: Any) -> str:
    """把分数或平均分格式化为最多两位小数并去掉尾零。

    使用十进制表示做 half-up 舍入（90.125 → "90.13"、1.005 → "1.01"、
    2.675 → "2.68"），与前端 ``formatScore`` 保持一致；空值、非数字与
    非有限数返回 "—"，负零与舍入后为零的极小负数返回 "0"。
    """
    parsed = _to_decimal(value)
    if parsed is None:
        return "—"
    rounded = _quantize(parsed)
    if rounded == 0:
        return "0"
    return format(rounded, "f").rstrip("0").rstrip(".")


def mean_score(scores: Iterable[Any]) -> float | None:
    """按十进制精确求平均分并 half-up 保留两位小数。

    忽略无效分数；没有有效分数时返回 None。
    """
    values: list[Decimal] = []
    for item in scores:
        parsed = _to_decimal(item)
        if parsed is not None:
            values.append(parsed)
    if not values:
        return None
    total = sum(values, Decimal("0"))
    return float(_quantize(total / Decimal(len(values))))
