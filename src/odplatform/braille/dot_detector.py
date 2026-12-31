"""凸点检测器：单类 YOLO 权重的 PyTorch（评估/训练）与 ONNX（生产推理）封装。

两种检测器都输入 OpenCV BGR 图像，输出统一格式的凸点列表：
``{"box": [x1, y1, x2, y2], "confidence": float}``，坐标位于原图像素空间。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol

import cv2
import numpy as np

#: 低于该置信度的候选不会返回给上层；上限判定（业务阈值）由调用方负责。
CANDIDATE_CONFIDENCE = 0.03
#: 生产推理默认的 NMS IoU 与最多保留检测数。
DEFAULT_NMS_IOU = 0.3
DEFAULT_MAX_DETECTIONS = 4000


class DotDetector(Protocol):
    """凸点检测器协议。"""

    def detect(
        self, image_bgr: np.ndarray, conf_threshold: float | None = None
    ) -> list[dict[str, Any]]:
        """检测图像中的凸点并返回原图坐标下的框与置信度。"""


def _nms(boxes: np.ndarray, scores: np.ndarray, iou_threshold: float) -> list[int]:
    """按置信度降序执行类别无关的 NMS，返回保留索引。"""
    if boxes.size == 0:
        return []
    x1, y1, x2, y2 = boxes[:, 0], boxes[:, 1], boxes[:, 2], boxes[:, 3]
    areas = np.maximum(0.0, x2 - x1) * np.maximum(0.0, y2 - y1)
    order = scores.argsort()[::-1]
    keep: list[int] = []
    while order.size:
        i = int(order[0])
        keep.append(i)
        if order.size == 1:
            break
        rest = order[1:]
        xx1 = np.maximum(x1[i], x1[rest])
        yy1 = np.maximum(y1[i], y1[rest])
        xx2 = np.minimum(x2[i], x2[rest])
        yy2 = np.minimum(y2[i], y2[rest])
        inter = np.maximum(0.0, xx2 - xx1) * np.maximum(0.0, yy2 - yy1)
        union = areas[i] + areas[rest] - inter
        iou = np.where(union > 0, inter / np.maximum(union, 1e-9), 0.0)
        order = rest[iou <= iou_threshold]
    return keep


def _letterbox_square(
    image_bgr: np.ndarray, size: int
) -> tuple[np.ndarray, float, float, int, int]:
    """把图像等比缩放并居中填充到 size×size，返回缩放后画布与还原参数。

    Returns:
        (canvas, scale_x, scale_y, pad_x, pad_y)；原图坐标 x = (x_in - pad_x) / scale_x。
    """
    h, w = image_bgr.shape[:2]
    if h <= 0 or w <= 0:
        raise ValueError("图像尺寸为空")
    scale = min(size / h, size / w)
    new_w = max(1, round(w * scale))
    new_h = max(1, round(h * scale))
    resized = cv2.resize(image_bgr, (new_w, new_h), interpolation=cv2.INTER_LINEAR)
    canvas = np.full((size, size, 3), 114, dtype=np.uint8)
    pad_x = round((size - new_w) / 2 - 0.1)
    pad_y = round((size - new_h) / 2 - 0.1)
    pad_x = max(0, min(size - new_w, pad_x))
    pad_y = max(0, min(size - new_h, pad_y))
    canvas[pad_y : pad_y + new_h, pad_x : pad_x + new_w] = resized
    return canvas, new_w / w, new_h / h, pad_x, pad_y


class OnnxDotDetector:
    """使用 ONNX Runtime（CPU）运行单类凸点 YOLO 检测器。"""

    def __init__(
        self,
        model_path: Path | str,
        *,
        conf_threshold: float = CANDIDATE_CONFIDENCE,
        iou_threshold: float = DEFAULT_NMS_IOU,
        max_detections: int = DEFAULT_MAX_DETECTIONS,
        input_size: int | None = None,
        providers: list[str] | None = None,
    ) -> None:
        """加载 ONNX 模型并记录推理参数。

        Args:
            model_path: ONNX 文件路径。
            conf_threshold: 返回候选的最低置信度。
            iou_threshold: NMS 的 IoU 阈值。
            max_detections: 最多返回的凸点数。
            input_size: 输入边长；None 时从模型的静态输入形状读取。
            providers: ONNX Runtime provider 列表；默认只用 CPU。
        """
        import onnxruntime as ort

        self.model_path = Path(model_path)
        if not self.model_path.is_file():
            raise FileNotFoundError(f"找不到 ONNX 凸点模型：{self.model_path}")
        self.conf_threshold = float(conf_threshold)
        self.iou_threshold = float(iou_threshold)
        self.max_detections = int(max_detections)
        self.session = ort.InferenceSession(
            str(self.model_path),
            providers=providers or ["CPUExecutionProvider"],
        )
        self.input_name = self.session.get_inputs()[0].name
        shape = self.session.get_inputs()[0].shape
        if input_size is None:
            raw = shape[2] if len(shape) >= 4 and isinstance(shape[2], int) else 1024
            input_size = int(raw)
        self.input_size = int(input_size)

    def detect(
        self, image_bgr: np.ndarray, conf_threshold: float | None = None
    ) -> list[dict[str, Any]]:
        """对图像执行一次前向推理并返回按置信度降序的凸点候选。"""
        threshold = self.conf_threshold if conf_threshold is None else float(conf_threshold)
        canvas, sx, sy, pad_x, pad_y = _letterbox_square(image_bgr, self.input_size)
        rgb = cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
        tensor = np.ascontiguousarray(np.transpose(rgb, (2, 0, 1))[None, ...])
        outputs = self.session.run(None, {self.input_name: tensor})
        arr = np.asarray(outputs[0])
        if arr.ndim == 3:
            arr = arr[0]
        if arr.ndim != 2:
            raise ValueError(f"不支持的 YOLO 输出形状：{arr.shape}")
        # 标准导出为 [4+nc, N]；某些导出版本是 [N, 4+nc]。
        if arr.shape[0] < arr.shape[1] and arr.shape[0] <= 16:
            arr = arr.T
        if arr.shape[1] < 5:
            raise ValueError(f"不支持的 YOLO 输出列数：{arr.shape}")
        scores = arr[:, 4] if arr.shape[1] == 5 else arr[:, 4:].max(axis=1)
        mask = scores >= threshold
        if not np.any(mask):
            return []
        rows = arr[mask].astype(np.float64)
        conf = scores[mask].astype(np.float64)
        cx, cy, bw, bh = rows[:, 0], rows[:, 1], rows[:, 2], rows[:, 3]
        h, w = image_bgr.shape[:2]
        x1 = (cx - bw / 2.0 - pad_x) / sx
        y1 = (cy - bh / 2.0 - pad_y) / sy
        x2 = (cx + bw / 2.0 - pad_x) / sx
        y2 = (cy + bh / 2.0 - pad_y) / sy
        x1 = np.clip(x1, 0.0, w - 1.0)
        y1 = np.clip(y1, 0.0, h - 1.0)
        x2 = np.clip(x2, 0.0, w - 1.0)
        y2 = np.clip(y2, 0.0, h - 1.0)
        valid = (x2 > x1) & (y2 > y1)
        boxes = np.stack([x1, y1, x2, y2], axis=1)[valid]
        conf = conf[valid]
        keep = _nms(boxes, conf, self.iou_threshold)[: self.max_detections]
        return [
            {
                "box": [round(float(v), 2) for v in boxes[i]],
                "confidence": round(float(conf[i]), 4),
                "source": "yolo_onnx",
            }
            for i in keep
        ]


class TorchDotDetector:
    """使用 Ultralytics PyTorch 权重执行凸点检测，用于评估与对比。"""

    def __init__(
        self,
        weights: Path | str,
        *,
        input_size: int = 1280,
        conf_threshold: float = CANDIDATE_CONFIDENCE,
        iou_threshold: float = DEFAULT_NMS_IOU,
        max_detections: int = DEFAULT_MAX_DETECTIONS,
        device: str | int = "0",
    ) -> None:
        """加载 PyTorch 权重并记录推理参数。"""
        from ultralytics import YOLO

        self.weights = Path(weights)
        if not self.weights.is_file():
            raise FileNotFoundError(f"找不到凸点权重：{self.weights}")
        self.model = YOLO(str(self.weights))
        self.input_size = int(input_size)
        self.conf_threshold = float(conf_threshold)
        self.iou_threshold = float(iou_threshold)
        self.max_detections = int(max_detections)
        self.device = device

    def detect(
        self, image_bgr: np.ndarray, conf_threshold: float | None = None
    ) -> list[dict[str, Any]]:
        """对单张图像执行 GPU/CPU 推理并返回原图坐标下的凸点候选。"""
        threshold = self.conf_threshold if conf_threshold is None else float(conf_threshold)
        results = self.model.predict(
            source=image_bgr,
            imgsz=self.input_size,
            conf=threshold,
            iou=self.iou_threshold,
            max_det=self.max_detections,
            device=self.device,
            verbose=False,
            augment=False,
        )
        if not results:
            return []
        res = results[0]
        boxes = getattr(res, "boxes", None)
        if boxes is None or len(boxes) == 0:
            return []
        xyxy = boxes.xyxy.detach().cpu().numpy()
        conf = boxes.conf.detach().cpu().numpy()
        order = np.argsort(conf)[::-1][: self.max_detections]
        return [
            {
                "box": [round(float(v), 2) for v in xyxy[i]],
                "confidence": round(float(conf[i]), 4),
                "source": "yolo_torch",
            }
            for i in order
        ]
