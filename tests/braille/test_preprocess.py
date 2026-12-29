"""盲文图像预处理与质量校验测试。"""

from pathlib import Path

import cv2
import numpy as np
import pytest

from odplatform.braille.errors import BrailleInputError
from odplatform.braille.preprocess import (
    PreprocessParams,
    estimate_skew,
    preprocess_image,
    read_image,
    write_image,
)


def _dot_image(width=500, height=640, *, background=255, dot=0):
    """画一张带规则盲点阵列的测试图。"""
    image = np.full((height, width, 3), background, dtype=np.uint8)
    for row in range(80, height - 80, 60):
        for col in range(80, width - 80, 36):
            cv2.circle(image, (col, row + (0 if (col // 36) % 2 else 10)), 6, (dot, dot, dot), -1)
    return image


def test_preprocess_detects_dots_and_returns_metadata():
    image = _dot_image()
    result = preprocess_image(image, params=PreprocessParams(max_skew_deg=4.0, min_side=100))
    assert (result.width, result.height) == (500, 640)
    assert result.output_width == 500
    assert result.output_height == 640
    assert result.binary.ndim == 2
    assert int(result.binary.sum()) > 0
    assert result.blob_count > 0
    assert result.quality.polarity == "dark"
    assert "blur_score" in result.to_dict()["quality"]
    assert result.to_dict()["blob_count"] == result.blob_count


def test_max_side_limits_output():
    image = _dot_image(800, 1000)
    result = preprocess_image(image, params=PreprocessParams(max_side=240, min_side=100))
    assert max(result.output_width, result.output_height) == 240
    assert result.output_width / result.output_height == pytest.approx(800 / 1000, rel=0.02)


def test_small_low_contrast_image_is_flagged():
    image = np.full((100, 100, 3), 128, dtype=np.uint8)
    result = preprocess_image(image)
    assert not result.quality.ok
    assert any(issue.startswith("分辨率偏低") for issue in result.quality.issues)
    assert any(issue.startswith("对比度偏低") for issue in result.quality.issues)


def test_light_polarity_on_dark_background():
    image = _dot_image(background=20, dot=245)
    result = preprocess_image(image, params=PreprocessParams(min_side=100))
    assert result.quality.polarity == "light"
    assert int(result.binary.sum()) > 0


def test_estimate_skew_blank_image_returns_zero():
    gray = np.full((300, 400), 255, dtype=np.uint8)
    assert estimate_skew(gray) == 0.0
    assert estimate_skew(gray, max_angle=0) == 0.0


@pytest.mark.parametrize(
    ("background", "dot", "polarity"),
    [(255, 0, "dark"), (20, 245, "light")],
)
def test_estimate_skew_recovers_synthetic_rotation(background, dot, polarity):
    upright = _dot_image(background=background, dot=dot)
    height, width = upright.shape[:2]
    matrix = cv2.getRotationMatrix2D((width / 2.0, height / 2.0), 6.0, 1.0)
    rotated = cv2.warpAffine(
        upright,
        matrix,
        (width, height),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REPLICATE,
    )
    gray = cv2.cvtColor(rotated, cv2.COLOR_BGR2GRAY)
    angle = estimate_skew(gray, max_angle=8.0, polarity=polarity)
    assert angle == pytest.approx(-6.0, abs=0.6)


def test_light_braille_page_with_borders_is_not_rotated():
    # 边缘有阴影的浅色凸点页面不应被误判为倾斜。
    image = _dot_image(background=60, dot=210)
    image[:8, :] = 0
    image[-8:, :] = 30
    image[:, :8] = 15
    image[:, -8:] = 25
    result = preprocess_image(image, params=PreprocessParams(min_side=100))
    assert result.quality.polarity == "light"
    assert result.applied_skew_deg == 0.0


@pytest.mark.parametrize(
    "params",
    [
        PreprocessParams(denoise_kernel=2),
        PreprocessParams(dot_kernel=4),
        PreprocessParams(max_side=-1),
    ],
)
def test_invalid_params_raise(params):
    with pytest.raises(BrailleInputError):
        preprocess_image(_dot_image(), params=params)


def test_empty_image_raises():
    with pytest.raises(BrailleInputError):
        preprocess_image(np.zeros((0, 0, 3), dtype=np.uint8))


def test_read_and_write_image_support_chinese_path(tmp_path: Path):
    target = tmp_path / "盲文 样本" / "页面.png"
    image = _dot_image(200, 240)
    write_image(target, image)
    loaded = read_image(target)
    assert loaded.shape == image.shape
    assert np.array_equal(loaded, image)

    with pytest.raises(BrailleInputError):
        read_image(tmp_path / "不存在.png")
    with pytest.raises(BrailleInputError):
        write_image(tmp_path / "x.gif", image)

    broken = tmp_path / "broken.png"
    broken.write_bytes(b"not an image")
    with pytest.raises(BrailleInputError):
        read_image(broken)
