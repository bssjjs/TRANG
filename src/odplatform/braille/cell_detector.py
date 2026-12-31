"""盲符格检测器：使用 63 类 YOLO 权重定位盲符格并给出六点掩码类别。

该检测器与凸点检测器互补：凸点模型负责定位单个凸点，本模块负责识别盲符格与
其六点位组合，供生产流程稳定恢复行、列与字符编码。ONNX 权重在 CPU 上运行。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import cv2
import numpy as np

from odplatform.braille.dot_detector import _letterbox_square, _nms

#: 盲符格检测的默认最低置信度（候选阶段）；最终展示阈值由识别流程控制。
DEFAULT_CELL_CONFIDENCE = 0.10
DEFAULT_CELL_NMS_IOU = 0.30
DEFAULT_MAX_CELLS = 4000


class OnnxCellDetector:
    """用 ONNX Runtime（CPU）运行 63 类盲符格 YOLO 检测器。"""

    def __init__(
        self,
        model_path: Path | str,
        *,
        conf_threshold: float = DEFAULT_CELL_CONFIDENCE,
        iou_threshold: float = DEFAULT_CELL_NMS_IOU,
        max_detections: int = DEFAULT_MAX_CELLS,
        input_size: int | None = None,
    ) -> None:
        """加载 ONNX 盲符格模型并记录推理参数。

        Args:
            model_path: ONNX 权重路径。
            conf_threshold: 返回候选的最低置信度。
            iou_threshold: NMS 的 IoU 阈值。
            max_detections: 最多返回的检测框数。
            input_size: 输入边长；None 时从模型静态输入形状读取。
        """
        import onnxruntime as ort

        self.model_path = Path(model_path)
        if not self.model_path.is_file():
            raise FileNotFoundError(f"找不到 ONNX 盲符格模型：{self.model_path}")
        self.conf_threshold = float(conf_threshold)
        self.iou_threshold = float(iou_threshold)
        self.max_detections = int(max_detections)
        self.session = ort.InferenceSession(
            str(self.model_path), providers=["CPUExecutionProvider"]
        )
        self.input_name = self.session.get_inputs()[0].name
        shape = self.session.get_inputs()[0].shape
        if input_size is None:
            raw = shape[2] if len(shape) >= 4 and isinstance(shape[2], int) else 1024
            input_size = int(raw)
        self.input_size = int(input_size)
        self.engine_name = "yolo_cell_onnx"

    def detect(
        self, image_bgr: np.ndarray, conf_threshold: float | None = None
    ) -> list[dict[str, Any]]:
        """检测盲符格，返回按置信度降序的候选框与掩码类别。"""
        threshold = self.conf_threshold if conf_threshold is None else float(conf_threshold)
        canvas, sx, sy, pad_x, pad_y = _letterbox_square(image_bgr, self.input_size)
        rgb = cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
        tensor = np.ascontiguousarray(np.transpose(rgb, (2, 0, 1))[None, ...])
        outputs = self.session.run(None, {self.input_name: tensor})
        arr = np.asarray(outputs[0])
        if arr.ndim == 3:
            arr = arr[0]
        if arr.ndim != 2:
            raise ValueError(f"不支持的盲符格 YOLO 输出形状：{arr.shape}")
        if arr.shape[0] < arr.shape[1] and arr.shape[0] <= 80:
            arr = arr.T
        if arr.shape[1] < 5:
            raise ValueError(f"不支持的盲符格 YOLO 输出列数：{arr.shape}")
        class_scores = arr[:, 4:]
        class_ids = class_scores.argmax(axis=1)
        scores = class_scores[np.arange(len(arr)), class_ids]
        mask = scores >= threshold
        if not np.any(mask):
            return []
        rows = arr[mask].astype(np.float64)
        conf = scores[mask].astype(np.float64)
        cls = class_ids[mask].astype(np.int64)
        cx, cy, bw, bh = rows[:, 0], rows[:, 1], rows[:, 2], rows[:, 3]
        h, w = image_bgr.shape[:2]
        x1 = np.clip((cx - bw / 2.0 - pad_x) / sx, 0.0, w - 1.0)
        y1 = np.clip((cy - bh / 2.0 - pad_y) / sy, 0.0, h - 1.0)
        x2 = np.clip((cx + bw / 2.0 - pad_x) / sx, 0.0, w - 1.0)
        y2 = np.clip((cy + bh / 2.0 - pad_y) / sy, 0.0, h - 1.0)
        valid = (x2 > x1) & (y2 > y1)
        boxes = np.stack([x1, y1, x2, y2], axis=1)[valid]
        conf = conf[valid]
        cls = cls[valid]
        keep = _nms(boxes, conf, self.iou_threshold)[: self.max_detections]
        results: list[dict[str, Any]] = []
        for i in keep:
            braille_mask = int(cls[i]) + 1
            results.append(
                {
                    "box": [round(float(v), 2) for v in boxes[i]],
                    "confidence": round(float(conf[i]), 4),
                    "mask": braille_mask,
                    "label": f"b{braille_mask:02d}",
                    "source": "yolo_cell_onnx",
                }
            )
        return results
