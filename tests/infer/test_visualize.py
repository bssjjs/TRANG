"""标注图绘制与图片读取测试：只使用临时合成图片，不依赖真实数据。"""

from pathlib import Path

import cv2
import numpy as np
import pytest

from odplatform.common.fileio import atomic_write_bytes
from odplatform.infer.errors import InferError
from odplatform.infer.ordering import order_detections
from odplatform.infer.visualize import draw_detections, read_bgr_image

CLASSES = tuple(f"b{index:02d}" for index in range(1, 64))


def _write_image(path: Path, width: int = 120, height: int = 80) -> None:
    image = np.full((height, width, 3), 255, dtype=np.uint8)
    ok, buffer = cv2.imencode(".png", image)
    assert ok
    atomic_write_bytes(path, buffer.tobytes())


def _decode(path: Path) -> np.ndarray:
    image = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
    assert image is not None
    return image


def test_draw_detections_writes_annotated_copy_with_boxes(tmp_path: Path) -> None:
    """中文输入/输出路径下也能读取、画框并原子写入，原图保持不变。"""
    source = tmp_path / "盲文 样张.png"
    output = tmp_path / "输出 图.jpg"
    _write_image(source, width=160, height=120)
    detections = order_detections(
        [
            {"cls": 0, "conf": 0.9, "box": (10.0, 20.0, 40.0, 60.0)},
            {"cls": 26, "conf": 0.6, "box": (80.0, 20.0, 110.0, 60.0)},
        ],
        CLASSES,
    )
    returned = draw_detections(source, detections, output)
    assert returned == output
    assert output.is_file() and output.stat().st_size > 0
    drawn = _decode(output)
    original = _decode(source)
    assert drawn.shape == original.shape == (120, 160, 3)
    assert not np.array_equal(drawn, original), "标注图应包含画出的框与文字"
    assert np.array_equal(original, np.full((120, 160, 3), 255, dtype=np.uint8))


def test_draw_detections_creates_parent_directory(tmp_path: Path) -> None:
    """输出路径的父目录不存在时自动创建。"""
    source = tmp_path / "a.png"
    _write_image(source)
    output = tmp_path / "nested" / "annotated" / "a.jpg"
    draw_detections(source, [], output)
    assert output.is_file()


def test_draw_detections_skips_malformed_box(tmp_path: Path) -> None:
    """单条格式异常的检测不阻止其余框绘制。"""
    source = tmp_path / "a.png"
    output = tmp_path / "a.jpg"
    _write_image(source)
    draw_detections(
        source,
        [
            {"label": "b01", "confidence": 0.9, "class_id": 0, "box": [5, 5, 30, 30]},
            {"label": "b02", "confidence": 0.8, "class_id": 1, "box": "bad"},
        ],
        output,
    )
    assert output.is_file()


def test_read_bgr_image_reports_corrupt_file(tmp_path: Path) -> None:
    """损坏或非图片文件应给出明确的 InferError，而不是返回空图。"""
    bad = tmp_path / "bad.png"
    bad.write_bytes(b"not an image")
    with pytest.raises(InferError, match="无法解码图片"):
        read_bgr_image(bad)
