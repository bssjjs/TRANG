"""系统参数：置信度阈值、NMS、最大检测数与点距先验的校验、读写和恢复默认。"""

from __future__ import annotations

import math
import sqlite3
from pathlib import Path
from typing import Any

from odplatform.web import db
from odplatform.web.errors import InvalidInputError

SETTING_KEYS = ("conf_threshold", "iou_threshold", "max_detections", "row_pitch", "col_pitch")

_FLOAT_RULES: dict[str, tuple[float, float]] = {
    "conf_threshold": (0.01, 0.99),
    "iou_threshold": (0.05, 0.95),
    "row_pitch": (0.0, 100.0),
    "col_pitch": (0.0, 200.0),
}
_INT_RULES: dict[str, tuple[int, int]] = {"max_detections": (100, 5000)}


def default_settings() -> dict[str, Any]:
    """返回按类型解析后的默认设置。"""
    result: dict[str, Any] = {}
    for key in SETTING_KEYS:
        result[key] = (
            float(db.DEFAULT_SETTINGS[key])
            if key not in _INT_RULES
            else int(db.DEFAULT_SETTINGS[key])
        )
    return result


def _parse_value(key: str, raw: str) -> Any:
    """把设置字符串解析为数值；格式损坏时回退默认值。"""
    try:
        if key in _INT_RULES:
            return int(float(raw))
        return float(raw)
    except (TypeError, ValueError):
        return default_settings()[key]


def get_settings(connection: sqlite3.Connection) -> dict[str, Any]:
    """读取全部系统设置并解析类型，缺失项回退默认值。"""
    result = default_settings()
    rows = connection.execute("SELECT key, value FROM settings").fetchall()
    for row in rows:
        key = str(row["key"])
        if key in SETTING_KEYS:
            result[key] = _parse_value(key, str(row["value"]))
    return result


def read_settings(db_path: Path | None = None) -> dict[str, Any]:
    """独立连接读取全部系统设置。"""
    with db.db_session(db_path) as connection:
        return get_settings(connection)


def _validate(key: str, value: Any) -> Any:
    """校验单个设置项，返回规范化后的值。"""
    if key in _INT_RULES:
        low, high = _INT_RULES[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise InvalidInputError(f"{key} 必须是整数")
        number = int(value)
        if number != value or number < low or number > high:
            raise InvalidInputError(f"{key} 必须在 {low} 到 {high} 之间")
        return number
    if key in _FLOAT_RULES:
        low, high = _FLOAT_RULES[key]
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(float(value))
        ):
            raise InvalidInputError(f"{key} 必须是有限数值")
        number = float(value)
        if number < low or number > high:
            raise InvalidInputError(f"{key} 必须在 {low:g} 到 {high:g} 之间")
        return round(number, 6)
    raise InvalidInputError(f"未知设置项：{key}")


def describe_settings(settings: dict[str, Any]) -> list[dict[str, Any]]:
    """给出可在前端展示的参数说明与合法范围。"""
    ranges: dict[str, tuple[float, float] | tuple[int, int]] = {**_FLOAT_RULES, **_INT_RULES}
    labels = {
        "conf_threshold": ("凸点置信度阈值", "低于该值的检测只作为漏检候选，不直接确认凸点。"),
        "iou_threshold": ("NMS IoU 阈值", "重叠框合并阈值，越大保留的密集候选越多。"),
        "max_detections": ("最大候选数", "单张图片允许进入网格拟合的凸点候选上限。"),
        "row_pitch": ("行距先验（像素）", "0 表示自动估计；实拍页面可手动指定同格上下点距。"),
        "col_pitch": ("列距先验（像素）", "0 表示自动估计；即同一盲符格左右两列凸点的水平距离。"),
    }
    items = []
    for key in SETTING_KEYS:
        low, high = ranges[key]
        label, description = labels[key]
        items.append(
            {
                "key": key,
                "label": label,
                "description": description,
                "value": settings[key],
                "default": default_settings()[key],
                "min": low,
                "max": high,
                "type": "int" if key in _INT_RULES else "float",
            }
        )
    return items


def update_settings(payload: dict[str, Any], *, db_path: Path | None = None) -> dict[str, Any]:
    """校验并保存设置；返回更新后的全部设置。"""
    cleaned = {key: _validate(key, value) for key, value in payload.items() if key in SETTING_KEYS}
    with db.db_session(db_path) as connection:
        for key, value in cleaned.items():
            db.set_setting(
                connection, key, f"{value:g}" if isinstance(value, float) else str(value)
            )
        connection.commit()
        return get_settings(connection)


def reset_settings(connection: sqlite3.Connection) -> dict[str, Any]:
    """在当前连接上把全部参数恢复默认（不自动提交）。"""
    for key, value in db.DEFAULT_SETTINGS.items():
        db.set_setting(connection, key, value)
    return get_settings(connection)
