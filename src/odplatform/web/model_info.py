"""凸点模型信息：只读模型卡与导出文件状态，不参与训练或改写评估结果。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from odplatform.braille import dot_runtime
from odplatform.common.errors import OdpError
from odplatform.web import settings as settings_service


def model_info(*, db_path: Path | None = None) -> dict[str, Any]:
    """返回前端所需的生产凸点模型信息、指标摘要与当前系统参数。"""
    current = settings_service.read_settings(db_path)
    card: dict[str, Any] = {}
    card_error: str | None = None
    try:
        card = dot_runtime.read_model_card()
    except OdpError as exc:
        card_error = exc.message
    return {
        "model_name": "YOLO 凸点检测模型",
        "dataset": dot_runtime.MODEL_DATASET,
        "model": dot_runtime.MODEL_NAME,
        "model_dir": str(dot_runtime.model_dir()),
        "engine": "ONNX Runtime（CPU）" if dot_runtime.onnx_path().is_file() else "PyTorch（CPU）",
        "model_ready": dot_runtime.model_available(),
        "onnx_ready": dot_runtime.onnx_path().is_file(),
        "weights_ready": dot_runtime.weights_path().is_file(),
        "card_error": card_error,
        "input_size": int(card.get("input_size", 1280)),
        "task": "single-class dot detection",
        "classes": ["dot"],
        "layout": {
            "enabled": dot_runtime.layout_model_available(),
            "model": "models/dsbi/braille-yolo/model.onnx",
            "task": "raised-side braille cell layout (63 cell labels)",
        },
        "metrics": {
            "val": card.get("val", {}),
            "test": card.get("test", {}),
            "traditional": card.get("traditional", {}),
            "layout": card.get("metrics", {}).get("layout", {}),
        },
        "training": card.get("training", {}),
        "notes": card.get("notes", ""),
        "settings": current,
        "settings_schema": settings_service.describe_settings(current),
    }
