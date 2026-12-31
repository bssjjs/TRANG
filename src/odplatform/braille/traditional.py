"""传统图像处理凸点检测基线：高斯差分增强 + 阈值 + 连通域几何筛选。

该基线不经过任何学习，作为 YOLO 凸点检测器的对照组；输出格式与
``odplatform.braille.dot_detector`` 统一（box + confidence）。
"""

from __future__ import annotations

from typing import Any

import cv2
import numpy as np

#: 默认参数：在 DSBI 验证集图像上标定，训练/测试集不参与调参。
DEFAULT_MIN_RESPONSE = 10.0
DEFAULT_MIN_AREA = 16
DEFAULT_MAX_AREA = 300
DEFAULT_MIN_CIRCULARITY = 0.45
DEFAULT_MIN_SOLIDITY = 0.70
DEFAULT_RESPONSE_SCALE = 16.0


def detect_traditional_dots(
    image_bgr: np.ndarray,
    *,
    min_response: float = DEFAULT_MIN_RESPONSE,
    min_area: int = DEFAULT_MIN_AREA,
    max_area: int = DEFAULT_MAX_AREA,
    min_circularity: float = DEFAULT_MIN_CIRCULARITY,
    min_solidity: float = DEFAULT_MIN_SOLIDITY,
    max_detections: int = 5000,
    confidence_threshold: float = 0.03,
) -> list[dict[str, Any]]:
    """用传统图像处理检测凸点候选。

    步骤：灰度化 → 两个尺度的高斯模糊做差得到亮/暗凸点响应 → 按响应符号选极性 →
    阈值二值化 → 连通域面积、长宽比、圆度、实心度筛选。每条结果包含
    ``box``、``confidence``（响应值归一化到 0–1）与 ``response``。

    Args:
        image_bgr: BGR 或灰度图。
        min_response: 响应阈值。
        min_area / max_area: 连通域面积范围（像素）。
        min_circularity / min_solidity: 形状筛选阈值。
        max_detections: 最多返回数量（按响应值降序）。
        confidence_threshold: 返回候选的最低归一化置信度。

    Returns:
        凸点候选列表。
    """
    if image_bgr is None or getattr(image_bgr, "size", 0) == 0:
        return []
    gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY) if image_bgr.ndim == 3 else image_bgr
    gray = gray.astype(np.float32)
    small = cv2.GaussianBlur(gray, (0, 0), 1.0)
    large = cv2.GaussianBlur(gray, (0, 0), 6.0)
    response = small - large
    # 自动选择亮凸点（正响应）或暗凸点（负响应）极性。
    pos = float(np.percentile(response, 99.5))
    neg = float(-np.percentile(response, 0.5))
    if neg > pos * 1.15:
        response = -response
    binary = (response >= float(min_response)).astype(np.uint8)
    if not np.any(binary):
        return []
    count, labels, stats, centroids = cv2.connectedComponentsWithStats(binary, connectivity=8)
    candidates: list[dict[str, Any]] = []
    h, w = binary.shape[:2]
    for label in range(1, count):
        x = int(stats[label, cv2.CC_STAT_LEFT])
        y = int(stats[label, cv2.CC_STAT_TOP])
        bw = int(stats[label, cv2.CC_STAT_WIDTH])
        bh = int(stats[label, cv2.CC_STAT_HEIGHT])
        area = int(stats[label, cv2.CC_STAT_AREA])
        if area < min_area or area > max_area:
            continue
        if bw < 3 or bh < 3 or bw > 30 or bh > 30:
            continue
        aspect = bw / float(bh)
        if aspect < 0.45 or aspect > 2.2:
            continue
        component = labels[y : y + bh, x : x + bw] == label
        padded = np.pad(component.astype(np.uint8), 1)
        contours, _ = cv2.findContours(padded, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            continue
        contour = max(contours, key=cv2.contourArea)
        perimeter = float(cv2.arcLength(contour, True))
        if perimeter <= 0:
            continue
        circularity = float(4.0 * np.pi * area / (perimeter * perimeter))
        if circularity < min_circularity:
            continue
        hull = cv2.convexHull(contour)
        hull_area = float(cv2.contourArea(hull))
        solidity = float(area / hull_area) if hull_area > 0 else 0.0
        if solidity < min_solidity:
            continue
        patch = response[y : y + bh, x : x + bw][component]
        peak = float(np.max(patch))
        confidence = float(np.clip(peak / DEFAULT_RESPONSE_SCALE, 0.0, 1.0))
        if confidence < confidence_threshold:
            continue
        # 中心用响应加权质心修正，框保持连通域外接框。
        ys, xs = np.nonzero(component)
        weights = np.maximum(patch, 0.0)
        weight_sum = float(weights.sum())
        if weight_sum > 0:
            cx = x + float((xs * weights).sum() / weight_sum)
            cy = y + float((ys * weights).sum() / weight_sum)
        else:
            cx, cy = float(centroids[label][0]), float(centroids[label][1])
        half_w = max(1.0, bw / 2.0)
        half_h = max(1.0, bh / 2.0)
        candidates.append(
            {
                "box": [
                    round(max(0.0, cx - half_w), 2),
                    round(max(0.0, cy - half_h), 2),
                    round(min(float(w - 1), cx + half_w), 2),
                    round(min(float(h - 1), cy + half_h), 2),
                ],
                "confidence": round(confidence, 4),
                "response": round(peak, 3),
                "source": "traditional",
            }
        )
    candidates.sort(key=lambda item: float(item["confidence"]), reverse=True)
    return candidates[:max_detections]
