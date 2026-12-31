"""端到端凸点识别流水线：质量检查、纠偏、凸点检测、网格拟合、解码与标注图。"""

from __future__ import annotations

from typing import Any

import cv2
import numpy as np

from odplatform.braille.dot_recognition import recognize_dots
from odplatform.braille.dot_runtime import get_layout_detector, layout_model_available
from odplatform.braille.layout_recognition import recognize_layout
from odplatform.braille.preprocess import (
    PreprocessParams,
    _rotate,
    assess_framing,
    preprocess_image,
)

CANDIDATE_CONFIDENCE = 0.03
"""低于确认阈值但仍进入网格拟合的低置信度候选下限。"""


def _map_box(box: list[float], inverse: np.ndarray) -> list[float]:
    """把纠偏图中的框映射回原图坐标（取四角变换后的外接框）。"""
    x1, y1, x2, y2 = [float(v) for v in box]
    corners = np.array([[x1, y1, 1.0], [x2, y1, 1.0], [x2, y2, 1.0], [x1, y2, 1.0]])
    mapped = corners @ inverse.T
    xs = mapped[:, 0]
    ys = mapped[:, 1]
    return [
        round(float(xs.min()), 2),
        round(float(ys.min()), 2),
        round(float(xs.max()), 2),
        round(float(ys.max()), 2),
    ]


def _map_point(x: float, y: float, inverse: np.ndarray) -> tuple[float, float]:
    """把纠偏图中的点坐标映射回原图坐标。"""
    mapped = inverse @ np.array([float(x), float(y), 1.0])
    return round(float(mapped[0]), 2), round(float(mapped[1]), 2)


def _remap_boxes(result: dict[str, Any], inverse: np.ndarray) -> None:
    """把识别结果中所有框从纠偏坐标映射回原图，便于前端在原图上高亮。"""
    for cell in result.get("cells", []):
        if isinstance(cell.get("cell_box"), list):
            cell["cell_box_work"] = list(cell["cell_box"])
            cell["cell_box"] = _map_box(cell["cell_box"], inverse)
        for slot in cell.get("slots", []):
            if isinstance(slot.get("box"), list):
                slot["box"] = _map_box(slot["box"], inverse)
            if isinstance(slot.get("dot_box"), list):
                slot["dot_box"] = _map_box(slot["dot_box"], inverse)
    for outlier in result.get("outliers", []):
        if isinstance(outlier.get("box"), list):
            outlier["box"] = _map_box(outlier["box"], inverse)
    for dot in result.get("dots", []):
        if isinstance(dot.get("box"), list):
            dot["box"] = _map_box(dot["box"], inverse)
        if isinstance(dot.get("x"), (int, float)) and isinstance(dot.get("y"), (int, float)):
            dot["x"], dot["y"] = _map_point(float(dot["x"]), float(dot["y"]), inverse)


def analyze_image_quality(
    image_bgr: np.ndarray,
) -> tuple[dict[str, Any], np.ndarray, float, np.ndarray]:
    """评估清晰度、亮度、对比度、倾斜角与取景，并返回纠偏后的灰度图与旋转矩阵。

    Returns:
        ``(quality_dict, deskewed_gray, applied_angle, matrix)``；未纠偏时 ``matrix`` 为单位矩阵。
    """
    height, width = image_bgr.shape[:2]
    pre = preprocess_image(image_bgr, params=PreprocessParams(max_side=0))
    report = pre.quality.to_dict()
    framing = assess_framing(pre.grayscale)
    report["framing_issues"] = framing
    report["issues"] = [*report.get("issues", []), *framing]
    report["ok"] = not report["issues"]
    report["deskew_applied_deg"] = round(float(pre.applied_skew_deg), 4)
    report["width"] = int(width)
    report["height"] = int(height)
    matrix = cv2.getRotationMatrix2D((width / 2.0, height / 2.0), float(pre.applied_skew_deg), 1.0)
    return report, pre.grayscale, float(pre.applied_skew_deg), matrix


def recognize_image(
    image_bgr: np.ndarray,
    detector: Any,
    *,
    conf_threshold: float = 0.25,
    iou_threshold: float = 0.3,
    max_detections: int = 4000,
    row_pitch: float | None = None,
    col_pitch: float | None = None,
    candidate_confidence: float = CANDIDATE_CONFIDENCE,
    layout_detector: Any | None = None,
    use_layout: bool = True,
) -> dict[str, Any]:
    """对一张 BGR 图片执行完整识别并返回可序列化结果。

    Args:
        image_bgr: BGR 原图。
        detector: 具备 ``detect(image, conf_threshold=None)`` 的凸点检测器。
        conf_threshold: 确认凸点的置信度阈值。
        iou_threshold: NMS 的 IoU 阈值（写入结果的参数快照）。
        max_detections: 最多保留的候选凸点数（写入结果快照）。
        row_pitch: 行距先验（像素）；None 或 0 表示自动估计。
        col_pitch: 同格两点列距先验（像素）；None 或 0 表示自动估计。
        candidate_confidence: 进入网格拟合的候选最低置信度。
        layout_detector: 可选盲符格版面检测器；传入且模型可用时走正面版面识别，
            未传入时自动尝试加载工作区中的版面模型，缺失则回退纯凸点网格拟合。
        use_layout: 是否允许使用工作区中的版面模型；仅调试或纯凸点网格基准时设为 False。

    Returns:
        含 ``quality``、``preprocess``、``detection``、``dots``、``lines``、``cells``、
        ``tokens``、``outliers``、``stats``、``pinyin``、``text`` 的结果字典；``dots``
        逐项给出已定位凸点的原图坐标、检测框与置信度，所有图像坐标均为原图坐标。
    """
    from odplatform.common.errors import OdpError

    if image_bgr is None or getattr(image_bgr, "size", 0) == 0:
        raise OdpError("图片为空或无法读取")
    quality, _deskewed_gray, angle, matrix = analyze_image_quality(image_bgr)
    inverse = np.linalg.inv(np.vstack([matrix, [0.0, 0.0, 1.0]]))[:2, :]
    upright = image_bgr
    if abs(angle) >= 0.05:
        upright = _rotate(image_bgr, angle)
    detections = detector.detect(upright, conf_threshold=float(candidate_confidence))
    if layout_detector is None and use_layout and layout_model_available():
        layout_detector = get_layout_detector()
    if layout_detector is not None:
        cell_detections = layout_detector.detect(upright)
        result = recognize_layout(
            upright,
            cell_detections,
            detections,
            confidence_threshold=float(conf_threshold),
            candidate_confidence=float(candidate_confidence),
            row_pitch_hint=float(row_pitch) if row_pitch and row_pitch > 0 else None,
            col_pitch_hint=float(col_pitch) if col_pitch and col_pitch > 0 else None,
        )
    else:
        result = recognize_dots(
            upright,
            detections,
            confidence_threshold=float(conf_threshold),
            missing_response_threshold=None,
            candidate_confidence=float(candidate_confidence),
            row_pitch_hint=float(row_pitch) if row_pitch and row_pitch > 0 else None,
            col_pitch_hint=float(col_pitch) if col_pitch and col_pitch > 0 else None,
        )
    if abs(angle) >= 0.05:
        _remap_boxes(result, inverse)
    tokens = result.get("tokens", [])
    for index, token in enumerate(tokens):
        token["index"] = index
        token.setdefault("selected_char", "")
    result["quality"] = quality
    result["preprocess"] = {
        "width": int(image_bgr.shape[1]),
        "height": int(image_bgr.shape[0]),
        "skew_angle_deg": round(angle, 4),
        "deskew_applied": bool(abs(angle) >= 0.05),
    }
    result["detection"] = {
        "candidate_count": len(detections),
        "detected_count": int(result.get("stats", {}).get("dot_count", 0)),
        "confidence_threshold": float(conf_threshold),
        "candidate_confidence": float(candidate_confidence),
        "iou_threshold": float(iou_threshold),
        "max_detections": int(max_detections),
        "row_pitch_hint": float(row_pitch or 0.0),
        "col_pitch_hint": float(col_pitch or 0.0),
        "engine": (
            f"{getattr(detector, 'engine_name', type(detector).__name__)}"
            f"+cell_layout:{getattr(layout_detector, 'engine_name', type(layout_detector).__name__)}"
            if layout_detector is not None
            else getattr(detector, "engine_name", type(detector).__name__)
        ),
    }
    return result


def render_annotation(image_bgr: np.ndarray, result: dict[str, Any]) -> np.ndarray:
    """在原图上绘制凸点框、凸点格、疑似漏检槽位与离群点，返回 BGR 标注图。"""
    canvas = image_bgr.copy()
    height, width = canvas.shape[:2]
    thickness = max(1, round(min(height, width) / 900.0))

    for cell in result.get("cells", []):
        box = cell.get("cell_box")
        if isinstance(box, list) and len(box) == 4:
            x1, y1, x2, y2 = [round(v) for v in box]
            suspect = cell.get("status") == "suspect_missing"
            color = (0, 140, 255) if suspect else (60, 180, 60)
            cv2.rectangle(canvas, (x1, y1), (x2, y2), color, thickness)
        for slot in cell.get("slots", []):
            slot_box = slot.get("box")
            if not isinstance(slot_box, list) or len(slot_box) != 4:
                continue
            sx1, sy1, sx2, sy2 = [float(v) for v in slot_box]
            center = (round((sx1 + sx2) / 2.0), round((sy1 + sy2) / 2.0))
            radius = max(3, round(min(sx2 - sx1, sy2 - sy1) * 0.36))
            status = slot.get("status")
            if status == "detected":
                dot_box = slot.get("dot_box") or slot_box
                dx1, dy1, dx2, dy2 = [float(v) for v in dot_box]
                dcenter = (round((dx1 + dx2) / 2.0), round((dy1 + dy2) / 2.0))
                dradius = max(3, round(min(dx2 - dx1, dy2 - dy1) * 0.48))
                cv2.circle(canvas, dcenter, dradius, (40, 40, 230), max(1, thickness))
            elif status == "suspect_missing":
                cv2.circle(canvas, center, radius + 2, (0, 165, 255), thickness + 1)
                cv2.line(
                    canvas,
                    (center[0] - radius, center[1] - radius),
                    (center[0] + radius, center[1] + radius),
                    (0, 0, 255),
                    thickness,
                )
                cv2.line(
                    canvas,
                    (center[0] - radius, center[1] + radius),
                    (center[0] + radius, center[1] - radius),
                    (0, 0, 255),
                    thickness,
                )

    for outlier in result.get("outliers", []):
        box = outlier.get("box")
        if isinstance(box, list) and len(box) == 4:
            x1, y1, x2, y2 = [round(v) for v in box]
            cv2.rectangle(canvas, (x1, y1), (x2, y2), (200, 0, 200), thickness + 1)

    legend = "green: cell  red circle: dot  orange X: suspected missing  magenta: outlier"
    font_scale = max(0.35, min(width, height) / 2200.0)
    font = cv2.FONT_HERSHEY_SIMPLEX
    (tw, th), _ = cv2.getTextSize(legend, font, font_scale, 1)
    cv2.rectangle(canvas, (0, 0), (min(width - 1, tw + 12), th + 12), (20, 20, 20), -1)
    cv2.putText(canvas, legend, (6, th + 4), font, font_scale, (240, 240, 240), 1, cv2.LINE_AA)
    return canvas
