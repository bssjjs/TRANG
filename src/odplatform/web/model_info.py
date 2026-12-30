"""模型信息与 Web 识别阈值。

模型卡只读；Web 阈值保存在数据库设置里，仅影响之后的上传与重识别，不改写已归档的
模型卡、测试报告或历史运行。
"""

import math
import sqlite3
from dataclasses import asdict
from pathlib import Path
from typing import Any

from odplatform.common.errors import OdpError
from odplatform.model.config import load_model_config
from odplatform.model.store import read_model_card
from odplatform.web import db
from odplatform.web.errors import InvalidInputError, ServiceUnavailableError

THRESHOLD_SETTING_KEY = "recognition_threshold"
THRESHOLD_MIN = 0.0001
THRESHOLD_MAX = 1.0


def _valid_threshold(value: float) -> bool:
    """判断阈值是否为有限数值且落在设置源允许的闭区间内。"""
    return math.isfinite(value) and THRESHOLD_MIN <= value <= THRESHOLD_MAX


def _load_card() -> tuple[dict[str, Any], dict[str, Any]]:
    """读取当前生产模型配置与模型卡，并把文件错误转为 Web 错误。"""
    try:
        cfg = load_model_config()
        card = read_model_card(cfg.dataset, cfg.model)
    except OdpError as exc:
        raise ServiceUnavailableError(
            f"模型不可用：{exc.message}",
            hint=exc.hint or "请确认 configs/models.yaml 与 models/ 下的归档模型存在",
        ) from exc
    if not isinstance(card, dict):
        raise ServiceUnavailableError("模型卡格式不可用", hint="请重新归档模型")
    return asdict(cfg), card


def _parse_threshold(raw: str | None) -> float | None:
    if raw is None or not raw.strip():
        return None
    try:
        value = float(raw)
    except ValueError:
        return None
    if not _valid_threshold(value):
        return None
    return value


def get_threshold_override(connection: sqlite3.Connection) -> float | None:
    """读取 Web 阈值覆盖值；没有或格式不对时返回 None。"""
    return _parse_threshold(db.get_setting(connection, THRESHOLD_SETTING_KEY))


def resolve_threshold(
    connection: sqlite3.Connection, requested: float | None = None
) -> tuple[float, str]:
    """计算本次识别使用的阈值与来源（request / web_setting / model_card）。"""
    if requested is not None:
        if not _valid_threshold(requested):
            raise InvalidInputError(
                f"识别阈值必须在 {THRESHOLD_MIN:g} 到 {THRESHOLD_MAX:g} 之间",
                hint="例如填 0.15；数值越大，保留的检测框越少",
            )
        return float(requested), "request"
    override = get_threshold_override(connection)
    if override is not None:
        return override, "web_setting"
    _config, card = _load_card()
    selected = card.get("threshold", {}).get("selected")
    try:
        value = float(selected)
    except (TypeError, ValueError) as exc:
        raise ServiceUnavailableError(
            "模型卡缺少有效的默认阈值", hint="请重新归档模型或检查模型卡的 threshold 字段"
        ) from exc
    if not _valid_threshold(value):
        raise ServiceUnavailableError(
            "模型卡默认阈值不合法",
            hint=(
                "请检查模型卡的 threshold.selected，"
                f"阈值需在 {THRESHOLD_MIN:g} 到 {THRESHOLD_MAX:g} 之间"
            ),
        )
    return value, "model_card"


def model_info(*, db_path: Path | None = None) -> dict[str, Any]:
    """返回前端所需的模型、阈值与评估摘要。"""
    config, card = _load_card()
    with db.db_session(db_path) as connection:
        override = get_threshold_override(connection)
    threshold = card.get("threshold", {}) if isinstance(card.get("threshold"), dict) else {}
    selected = threshold.get("selected")
    effective = override if override is not None else selected
    val = card.get("val", {}) if isinstance(card.get("val"), dict) else {}
    test = card.get("test", {}) if isinstance(card.get("test"), dict) else {}
    onnx = card.get("onnx", {}) if isinstance(card.get("onnx"), dict) else {}
    return {
        "dataset": card.get("dataset", config.get("dataset")),
        "model": card.get("model", config.get("model")),
        "model_dir": card.get("model_dir", f"models/{config.get('dataset')}/{config.get('model')}"),
        "num_classes": card.get("num_classes"),
        "classes": card.get("classes", []),
        "created_at": card.get("created_at"),
        "source_run": card.get("source_run"),
        "aliases": card.get("aliases", []),
        "threshold": {
            "selected": selected,
            "effective": effective,
            "override": override,
            "is_overridden": override is not None,
            "criterion": threshold.get("criterion"),
            "iou": threshold.get("iou"),
            "selected_metrics": threshold.get("selected_metrics", {}),
            "fallback": threshold.get("fallback"),
        },
        "val": {
            "metrics": val.get("metrics", {}),
            "source": val.get("source"),
        },
        "test": {
            "run_id": test.get("run_id"),
            "evaluated_at": test.get("evaluated_at"),
            "threshold": test.get("threshold"),
            "iou_threshold": test.get("iou_threshold"),
            "nms_iou": test.get("nms_iou"),
            "metrics": test.get("metrics", {}),
            "overall": test.get("overall", {}),
            "predictions": test.get("predictions"),
            "note": "测试集仅在阶段 2 最终评估一次，Web 修改阈值不会自动重评测试集。",
        },
        "onnx": {
            "path": onnx.get("path"),
            "input": onnx.get("input"),
            "opset": onnx.get("opset"),
        },
        "note": "指标来自归档模型卡；Web 端不做训练或自动重评。",
    }


def set_threshold(threshold: float | None, *, db_path: Path | None = None) -> dict[str, Any]:
    """设置或清除 Web 识别阈值，返回更新后的模型信息。"""
    with db.db_session(db_path) as connection:
        if threshold is None:
            connection.execute("DELETE FROM settings WHERE key = ?", (THRESHOLD_SETTING_KEY,))
        else:
            if not _valid_threshold(threshold):
                raise InvalidInputError(
                    f"识别阈值必须在 {THRESHOLD_MIN:g} 到 {THRESHOLD_MAX:g} 之间",
                    hint="例如填 0.15；数值越大，保留的检测框越少",
                )
            db.set_setting(connection, THRESHOLD_SETTING_KEY, f"{float(threshold):g}")
        connection.commit()
    return model_info(db_path=db_path)
