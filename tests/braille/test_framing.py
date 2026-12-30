"""取景质量启发式测试：明显空白、严重缺边与正常页面的保守区分。"""

from __future__ import annotations

import numpy as np

from odplatform.braille.preprocess import assess_framing


def test_textured_blank_paper_is_flagged_as_empty() -> None:
    """只有纸纹和轻微噪声的空白纸应被提示“几乎空白”。"""
    rng = np.random.default_rng(0)
    height, width = 600, 800
    base = np.full((height, width), 200, dtype=np.float32)
    noise = rng.normal(0.0, 2.5, (height, width)).astype(np.float32)
    gradient = np.linspace(-5.0, 5.0, width, dtype=np.float32)[None, :]
    image = np.clip(base + noise + gradient, 0, 255).astype(np.uint8)

    issues = assess_framing(image)

    assert len(issues) == 1
    assert "空白" in issues[0]


def test_flat_black_or_white_image_is_flagged_as_empty() -> None:
    """纯色图没有可辨识细节，应被提示“几乎空白”。"""
    for value in (0, 128, 255):
        image = np.full((480, 640), value, dtype=np.uint8)
        issues = assess_framing(image)
        assert issues and "空白" in issues[0]


def test_page_with_margins_and_braille_dots_is_not_flagged() -> None:
    """四周留白、内部有凸点的页面不应被误判。"""
    image = np.full((800, 600), 235, dtype=np.uint8)
    for y in range(140, 680, 46):
        for x in range(120, 500, 38):
            image[y - 5 : y + 5, x - 5 : x + 5] = 90
            image[y - 2 : y + 2, x - 2 : x + 2] = 35

    assert assess_framing(image) == []


def test_content_clipped_on_all_four_sides_is_flagged_as_cropped() -> None:
    """高密度细节同时紧贴四条边，说明拍摄时裁到了内容内部。"""
    rng = np.random.default_rng(1)
    image = rng.integers(0, 256, size=(600, 800), dtype=np.uint8)

    issues = assess_framing(image)

    assert any("缺边" in issue for issue in issues)


def test_dark_textured_border_photo_is_not_flagged_when_interior_is_page() -> None:
    """带深色纹理桌面背景的整页实拍不应被误判为缺边。"""
    rng = np.random.default_rng(2)
    height, width = 900, 700
    image = np.full((height, width), 225, dtype=np.uint8)
    border = rng.integers(0, 256, size=(height, width), dtype=np.uint8)
    band = 24
    image[:band, :] = border[:band, :]
    image[-band:, :] = border[-band:, :]
    image[:, :band] = border[:, :band]
    image[:, -band:] = border[:, -band:]
    for y in range(220, 760, 64):
        for x in range(180, 540, 48):
            image[y - 3 : y + 3, x - 3 : x + 3] = 60

    assert assess_framing(image) == []


def test_tiny_or_empty_arrays_are_ignored() -> None:
    """过小或空数组不做取景判断，交由常规质量检查处理。"""
    assert assess_framing(np.empty((0, 0), dtype=np.uint8)) == []
    assert assess_framing(np.zeros((4, 4), dtype=np.uint8)) == []
