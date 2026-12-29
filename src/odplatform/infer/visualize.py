"""推理结果可视化：读取图片并在副本上画出检测框与盲符类别。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from odplatform.common.fileio import atomic_write_bytes
from odplatform.infer.errors import InferError

# 用几种明暗对比明显的颜色区分相邻的盲符；同类使用同一颜色
_PALETTE: tuple[tuple[int, int, int], ...] = (
    (46, 160, 67),
    (30, 136, 229),
    (251, 140, 0),
    (171, 71, 188),
    (0, 172, 193),
    (229, 57, 53),
    (141, 110, 99),
    (124, 179, 66),
)


def read_bgr_image(path: Path | str) -> np.ndarray:
    """读取图片为 BGR 数组；用字节流解码以支持 Windows 中文路径。

    Raises:
        InferError: 文件不可读或内容不是可解码的图片。
    """
    source = Path(path)
    try:
        data = np.fromfile(str(source), dtype=np.uint8)
    except OSError as exc:
        raise InferError(f"无法读取图片：{source}", hint="请确认路径存在且文件可读") from exc
    image = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if image is None or image.size == 0:
        raise InferError(
            f"无法解码图片：{source}",
            hint="请确认文件是完整的 JPG/PNG/BMP 等常见图片格式",
        )
    return image


def draw_detections(
    image_path: Path | str,
    detections: Sequence[Mapping[str, Any]],
    output_path: Path | str,
) -> Path:
    """把检测框与类别画到图片副本上并原子写入 ``output_path``，不修改原图。

    盲符框很小且排布密集，图上只写类别编号（如 ``b36``），完整置信度保存在
    ``detections.json`` 与 ``report.md`` 中，避免长文本互相遮挡。

    Args:
        image_path: 原始图片路径。
        detections: ``order_detections`` 返回的检测列表（含 ``box``、``label``、
            ``confidence``、``class_id``）。
        output_path: 标注图输出路径（JPG）。

    Returns:
        输出路径。
    """
    image = read_bgr_image(image_path)
    height, width = image.shape[:2]
    thickness = max(1, round(min(width, height) / 1800))
    font_scale = 0.38
    font = cv2.FONT_HERSHEY_SIMPLEX
    for detection in detections:
        box = detection.get("box")
        if not isinstance(box, (list, tuple)) or len(box) != 4:
            continue
        try:
            x1, y1, x2, y2 = (round(float(value)) for value in box)
        except (TypeError, ValueError):
            continue
        x1 = min(max(0, x1), width - 1)
        y1 = min(max(0, y1), height - 1)
        x2 = min(max(0, x2), width - 1)
        y2 = min(max(0, y2), height - 1)
        class_id = detection.get("class_id")
        color_index = int(class_id) % len(_PALETTE) if isinstance(class_id, int) else 0
        color = _PALETTE[color_index]
        cv2.rectangle(image, (x1, y1), (x2, y2), color, thickness)
        text = str(detection.get("label", "?"))
        (text_width, text_height), baseline = cv2.getTextSize(text, font, font_scale, 1)
        text_y = y1 - 2
        if text_y - text_height - baseline - 2 < 0:
            text_y = min(height - 2, y2 + text_height + baseline + 4)
        text_x = min(max(2, x1), max(2, width - text_width - 6))
        top = max(0, text_y - text_height - baseline - 2)
        cv2.rectangle(image, (text_x, top), (text_x + text_width + 3, text_y + 1), (24, 24, 24), -1)
        cv2.putText(
            image,
            text,
            (text_x + 1, text_y - 1),
            font,
            font_scale,
            (255, 255, 255),
            1,
            cv2.LINE_AA,
        )
    ok, buffer = cv2.imencode(".jpg", image, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
    if not ok:
        raise InferError(
            f"标注图编码失败：{output_path}",
            hint="请检查图片尺寸与输出目录是否可写",
        )
    target = Path(output_path)
    atomic_write_bytes(target, buffer.tobytes())
    return target
