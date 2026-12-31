"""凸点模型运行时：定位生产模型、懒加载 ONNX/权重检测器并读取模型卡。"""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any

from odplatform.braille.cell_detector import (
    DEFAULT_CELL_CONFIDENCE,
    DEFAULT_CELL_NMS_IOU,
    DEFAULT_MAX_CELLS,
    OnnxCellDetector,
)
from odplatform.braille.dot_detector import OnnxDotDetector, TorchDotDetector
from odplatform.common import paths
from odplatform.common.errors import ConfigError
from odplatform.common.fileio import read_json

logger = logging.getLogger(__name__)

MODEL_DATASET = "dsbi_dots"
MODEL_NAME = "braille-dots"
CANDIDATE_CONFIDENCE = 0.03
DEFAULT_NMS_IOU = 0.3
DEFAULT_MAX_DETECTIONS = 4000

_lock = threading.Lock()
_detector: Any | None = None
_detector_key: tuple[str, float] | None = None
_layout_detector: Any | None = None
_layout_detector_key: tuple[str, float] | None = None


def model_dir() -> Path:
    """生产凸点模型目录：``<工作区>/models/dsbi_dots/braille-dots``。"""
    return paths.get_workspace() / "models" / MODEL_DATASET / MODEL_NAME


def onnx_path() -> Path:
    """ONNX 凸点模型路径。"""
    return model_dir() / "model.onnx"


def weights_path() -> Path:
    """PyTorch 权重路径（评估与回退推理使用）。"""
    return model_dir() / "model.pt"


def model_card_path() -> Path:
    """模型卡 JSON 路径。"""
    return model_dir() / "model.json"


def layout_model_path() -> Path:
    """生产盲符格版面模型路径（63 类 YOLO ONNX，用于正面凸点版面的稳定解码）。"""
    return paths.get_workspace() / "models" / "dsbi" / "braille-yolo" / "model.onnx"


def layout_model_available() -> bool:
    """返回是否具备可用于正面版面解码的 63 类盲符格 ONNX 模型。"""
    return layout_model_path().is_file()


def read_model_card() -> dict[str, Any]:
    """读取模型卡；不存在或格式错误时抛 ConfigError。"""
    path = model_card_path()
    if not path.is_file():
        raise ConfigError(
            f"找不到凸点模型卡：{path}",
            hint="请先训练并归档凸点模型，或检查 models/dsbi_dots/braille-dots/model.json",
        )
    data = read_json(path)
    if not isinstance(data, dict):
        raise ConfigError("凸点模型卡格式不可用", hint="请重新归档凸点模型")
    return data


def model_available() -> bool:
    """返回是否存在可供推理的 ONNX 或 PyTorch 权重。"""
    return onnx_path().is_file() or weights_path().is_file()


def get_detector() -> Any:
    """懒加载并缓存凸点检测器；优先 ONNX（CPU），否则回退 PyTorch 权重（CPU）。"""
    global _detector, _detector_key
    with _lock:
        source = onnx_path() if onnx_path().is_file() else weights_path()
        if not source.is_file():
            raise ConfigError(
                "凸点模型尚未就绪",
                hint="请先完成凸点模型训练与导出，确认 models/dsbi_dots/braille-dots/ 下存在 model.onnx 或 model.pt",
            )
        key = (str(source), source.stat().st_mtime)
        if _detector is not None and _detector_key == key:
            return _detector
        if source.suffix.lower() == ".onnx":
            detector = OnnxDotDetector(
                source,
                conf_threshold=CANDIDATE_CONFIDENCE,
                iou_threshold=DEFAULT_NMS_IOU,
                max_detections=DEFAULT_MAX_DETECTIONS,
            )
            detector.engine_name = "yolo_onnx"
        else:
            detector = TorchDotDetector(
                source,
                input_size=int(read_model_card().get("input_size", 1280)),
                conf_threshold=CANDIDATE_CONFIDENCE,
                iou_threshold=DEFAULT_NMS_IOU,
                max_detections=DEFAULT_MAX_DETECTIONS,
                device="cpu",
            )
            detector.engine_name = "yolo_torch"
        logger.info("已加载凸点检测器：%s", source)
        _detector = detector
        _detector_key = key
        return detector


def clear_detector_cache() -> None:
    """清空检测器缓存（测试或模型更新后调用）。"""
    global _detector, _detector_key, _layout_detector, _layout_detector_key
    with _lock:
        _detector = None
        _detector_key = None
        _layout_detector = None
        _layout_detector_key = None


def get_layout_detector() -> Any:
    """懒加载并缓存正面版面盲符格检测器；模型不存在时抛 ConfigError。"""
    global _layout_detector, _layout_detector_key
    with _lock:
        source = layout_model_path()
        if not source.is_file():
            raise ConfigError(
                "盲符格版面模型尚未就绪",
                hint="请确认 models/dsbi/braille-yolo/model.onnx 存在，或仅使用凸点模型推理",
            )
        key = (str(source), source.stat().st_mtime)
        if _layout_detector is not None and _layout_detector_key == key:
            return _layout_detector
        detector = OnnxCellDetector(
            source,
            conf_threshold=DEFAULT_CELL_CONFIDENCE,
            iou_threshold=DEFAULT_CELL_NMS_IOU,
            max_detections=DEFAULT_MAX_CELLS,
        )
        logger.info("已加载盲符格版面检测器：%s", source)
        _layout_detector = detector
        _layout_detector_key = key
        return detector
