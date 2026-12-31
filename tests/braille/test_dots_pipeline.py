"""凸点识别新流程测试：凸点几何、传统检测器、网格解码与流水线。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest

from odplatform.braille import dot_runtime
from odplatform.braille.candidates import common_char_candidates, normalize_pinyin
from odplatform.braille.dot_recognition import dots_from_cells, recognize_dots
from odplatform.braille.layout_recognition import recognize_layout
from odplatform.braille.pipeline import (
    _remap_boxes,
    analyze_image_quality,
    recognize_image,
    render_annotation,
)
from odplatform.braille.traditional import detect_traditional_dots
from odplatform.common.errors import ConfigError
from odplatform.data.dots import DotsDataError, cell_dot_slots


def _grid_detections(
    masks: list[int],
    *,
    x0: float = 100.0,
    y0: float = 100.0,
    pitch: float = 30.0,
    cell_pitch: float = 75.0,
    confidence: float = 0.9,
    skip: tuple[int, int] | None = None,
    low: tuple[int, int] | None = None,
) -> list[dict[str, Any]]:
    """按固定点距在指定盲符掩码序列上生成凸点检测框。"""
    detections: list[dict[str, Any]] = []
    for cell_index, mask in enumerate(masks):
        for bit in range(6):
            if not (mask >> bit) & 1:
                continue
            if skip == (cell_index, bit + 1):
                continue
            row = bit // 2
            col = bit % 2
            cx = x0 + cell_index * cell_pitch + col * pitch
            cy = y0 + row * pitch
            score = confidence * 0.2 if low == (cell_index, bit + 1) else confidence
            detections.append(
                {
                    "box": [cx - 5.0, cy - 5.0, cx + 5.0, cy + 5.0],
                    "confidence": score,
                    "source": "test",
                }
            )
    return detections


def test_cell_dot_slots_geometry_and_invalid_mask() -> None:
    """掩码按点1、2、3左列与点4、5、6右列还原六个槽位。"""
    slots = cell_dot_slots([100, 100, 200, 200], 5)
    assert [slot["slot"] for slot in slots] == [1, 2, 3, 4, 5, 6]
    assert [slot["present"] for slot in slots] == [True, False, True, False, False, False]
    x = slots[0]["box"][0]
    assert x == pytest.approx(100 + 0.02 * 100 - 24)
    assert slots[3]["box"][0] == pytest.approx(100 + 0.96 * 100 - 24)
    y = slots[0]["box"][1]
    assert y == pytest.approx(100 - 0.035 * 100 - 24)
    assert slots[2]["box"][1] > slots[0]["box"][1]
    assert slots[5]["box"][1] > slots[2]["box"][1]
    with pytest.raises(DotsDataError):
        cell_dot_slots([0, 0, 10, 10], 0)
    with pytest.raises(DotsDataError):
        cell_dot_slots([0, 0, 10, 10], 64)


def test_common_char_candidates_are_limited_and_normalized() -> None:
    """常用字候选按拼音与声调返回有限数量，去空格并小写化。"""
    assert normalize_pinyin("  NÜ ") == "nv"
    candidates = common_char_candidates("ba", 1, limit=6)
    assert len(candidates) <= 6
    assert "八" in candidates
    assert "女" in common_char_candidates("nv", 3)
    assert common_char_candidates("", None) == []
    assert common_char_candidates("not-a-syllable", None) == []


def test_traditional_detector_finds_dark_dots_and_empty_image() -> None:
    """传统 DoG+形态筛选能定位合成暗凸点，空白纸面不产生候选。"""
    image = np.full((220, 320, 3), 245, dtype=np.uint8)
    centers = [(60, 60), (120, 60), (180, 60), (60, 120), (120, 120)]
    for x, y in centers:
        cv2.circle(image, (x, y), 5, (35, 35, 35), -1)
    detections = detect_traditional_dots(image)
    assert len(detections) == 5
    for detection in detections:
        x1, y1, x2, y2 = detection["box"]
        cx, cy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
        assert min((cx - x) ** 2 + (cy - y) ** 2 for x, y in centers) ** 0.5 < 3.0
        assert detection["source"] == "traditional"
        assert 0.0 < detection["confidence"] <= 1.0
    assert detect_traditional_dots(np.full((120, 120, 3), 245, dtype=np.uint8)) == []
    assert detect_traditional_dots(None) == []


def test_recognize_dots_decodes_pinyin_and_candidates() -> None:
    """由凸点框拟合三行六点网格，识别盲符、拼音、声调与常用字候选。"""
    # 盲文“bā”：b=点1,2（b03），a=点3,5（b20），一声调=点1（b01）。
    detections = _grid_detections([3, 20, 1])
    result = recognize_dots(
        None,
        detections,
        confidence_threshold=0.25,
        missing_response_threshold=None,
        row_pitch_hint=30.0,
        col_pitch_hint=30.0,
    )
    assert result["stats"]["dot_count"] == 5
    assert result["stats"]["cell_count"] == 3
    assert result["stats"]["line_count"] == 1
    assert result["stats"]["suspected_missing_slots"] == 0
    assert result["pinyin"] == "ba"
    # 自动阶段只给拼音占位，不替用户定字；点选候选后才替换为汉字。
    assert result["text"] == "ba"
    token = result["tokens"][0]
    assert token["kind"] == "syllable"
    assert token["pinyin"] == "ba"
    assert token["tone"] == 1
    assert token["labels"] == ["b03", "b20", "b01"]
    assert {"char": "八"} in token["candidates"]
    assert len(result["cells"]) == 3
    assert result["cells"][0]["label"] == "b03"
    assert result["cells"][0]["mask"] == 3
    assert result["cells"][0]["status"] == "detected"
    assert len(result["dots"]) == 5
    assert result["dots"][0]["x"] == pytest.approx(100.0)
    assert result["dots"][0]["y"] == pytest.approx(100.0)
    assert result["dots"][0]["confidence"] == pytest.approx(0.9)
    assert result["dots"][0]["status"] == "matched"
    assert result["dots"][0]["line"] == 1
    assert result["dots"][0]["column"] == 1
    assert isinstance(result["dots"][0]["slot"], int)


def test_dots_from_cells_keeps_only_raised_model_detections() -> None:
    """凸点坐标表只收录凸点模型确认的槽位，排除空槽、疑似槽与版面兜底槽位。"""
    cells: list[dict[str, Any]] = [
        {
            "line": 1,
            "column": 2,
            "cell_index": 1,
            "slots": [
                {
                    "slot": 1,
                    "status": "detected",
                    "source": "dot_model",
                    "confidence": 0.87654,
                    "dot_box": [10.0, 20.0, 20.0, 30.0],
                },
                {
                    "slot": 2,
                    "status": "empty",
                    "source": "dot_model",
                    "confidence": 0.0,
                    "dot_box": [30.0, 20.0, 40.0, 30.0],
                },
                {
                    "slot": 3,
                    "status": "suspect_missing",
                    "source": "dot_model",
                    "confidence": 0.2,
                    "dot_box": [10.0, 40.0, 20.0, 50.0],
                },
                {
                    "slot": 4,
                    "status": "detected",
                    "source": "layout_cell_model",
                    "confidence": 0.0,
                    "dot_box": [30.0, 40.0, 40.0, 50.0],
                },
                {
                    "slot": 5,
                    "status": "detected",
                    "source": "traditional",
                    "confidence": 0.5,
                },
                {
                    "slot": 6,
                    "status": "detected",
                    "source": "dot_model",
                    "confidence": 0.0,
                    "dot_box": [1.0, 2.0, 3.0, 4.0],
                },
            ],
        },
        {
            "line": 2,
            "column": 3,
            "slots": [
                {
                    "slot": 2,
                    "status": "detected",
                    "source": None,
                    "confidence": 0.6,
                    "dot_box": [50.0, 60.0, 60.0, 70.0],
                }
            ],
        },
    ]
    dots = dots_from_cells(cells)
    assert len(dots) == 2
    first = dots[0]
    assert first["index"] == 0
    assert first["x"] == pytest.approx(15.0)
    assert first["y"] == pytest.approx(25.0)
    assert first["box"] == pytest.approx([10.0, 20.0, 20.0, 30.0])
    assert first["confidence"] == pytest.approx(0.8765)
    assert first["source"] == "dot_model"
    assert first["status"] == "matched"
    assert (first["line"], first["column"], first["cell_index"], first["slot"]) == (1, 2, 1, 1)
    second = dots[1]
    assert second["index"] == 1
    assert (second["x"], second["y"]) == pytest.approx((55.0, 65.0))
    assert second["confidence"] == pytest.approx(0.6)
    assert second["source"] == "dot_model"
    assert (second["line"], second["column"], second["slot"]) == (2, 3, 2)


def test_remap_boxes_maps_dot_coordinates_back_to_original_image() -> None:
    """纠偏旋转后，凸点坐标与框会从校正工作图映射回用户上传的原图坐标系。"""
    matrix = cv2.getRotationMatrix2D((50.0, 50.0), 90.0, 1.0)
    inverse = cv2.invertAffineTransform(matrix)
    result: dict[str, Any] = {
        "cells": [
            {
                "cell_box": [40.0, 40.0, 50.0, 50.0],
                "slots": [
                    {
                        "box": [40.0, 40.0, 46.0, 46.0],
                        "dot_box": [42.0, 42.0, 48.0, 48.0],
                    }
                ],
            }
        ],
        "outliers": [{"box": [40.0, 40.0, 46.0, 46.0]}],
        "dots": [{"x": 45.0, "y": 45.0, "box": [42.0, 42.0, 48.0, 48.0]}],
    }
    _remap_boxes(result, inverse)

    expected = cv2.transform(np.array([[[45.0, 45.0]]], dtype=np.float64), inverse)[0, 0]
    dot = result["dots"][0]
    assert dot["x"] == pytest.approx(expected[0], abs=0.011)
    assert dot["y"] == pytest.approx(expected[1], abs=0.011)
    # 原 6×6 的轴对齐框旋转 90° 后仍是 6×6，只是中心回到原图坐标。
    assert dot["box"][0] == pytest.approx(expected[0] - 3.0, abs=0.011)
    assert dot["box"][1] == pytest.approx(expected[1] - 3.0, abs=0.011)
    assert dot["box"][2] == pytest.approx(expected[0] + 3.0, abs=0.011)
    assert dot["box"][3] == pytest.approx(expected[1] + 3.0, abs=0.011)
    slot = result["cells"][0]["slots"][0]
    assert slot["box"] != [40.0, 40.0, 46.0, 46.0]
    assert slot["dot_box"] != [42.0, 42.0, 48.0, 48.0]
    assert result["outliers"][0]["box"] != [40.0, 40.0, 46.0, 46.0]


def test_recognize_dots_flags_low_confidence_candidate_as_suspect() -> None:
    """低置信度凸点候选仍参与网格拟合，但所在格标记为疑似漏点并给出可疑原因。"""
    # 第三格“b”的点2仅有 0.18 的低置信度候选，网格拟合为 b01 并标记疑似漏点。
    detections = _grid_detections([3, 20, 3], confidence=0.9, low=(2, 2))
    result = recognize_dots(
        None,
        detections,
        confidence_threshold=0.25,
        missing_response_threshold=None,
        row_pitch_hint=30.0,
        col_pitch_hint=30.0,
    )
    assert result["stats"]["dot_count"] == 5
    assert result["stats"]["suspected_missing_slots"] >= 1
    suspect_cells = [cell for cell in result["cells"] if cell["status"] == "suspect_missing"]
    assert len(suspect_cells) >= 1
    assert any(cell["line"] == 1 and cell["column"] == 3 for cell in suspect_cells)

    suspect_cell = next(cell for cell in suspect_cells if cell["column"] == 3)
    assert suspect_cell["suspected_slots"] == [2]
    assert "低置信度检测" in suspect_cell["suspicion_sources"]["2"]
    tokens = result["tokens"]
    assert tokens and tokens[0]["suspicious"] is True
    assert tokens[0]["reasons"]
    assert any("槽位2疑似漏检" in reason for reason in tokens[0]["reasons"])


def test_pipeline_runs_fake_detector_and_annotation_marks_result() -> None:
    """完整流水线输出质量报告、凸点统计与可渲染标注；空白图给出质量提示。"""

    class FakeDetector:
        """返回固定凸点框的测试检测器。"""

        def __init__(self) -> None:
            self.calls: list[tuple[int, int, float | None]] = []

        def detect(
            self, image: np.ndarray, conf_threshold: float | None = None
        ) -> list[dict[str, Any]]:
            self.calls.append((image.shape[0], image.shape[1], conf_threshold))
            return _grid_detections([3, 20, 1])

    detector = FakeDetector()
    image = np.full((480, 640, 3), 240, dtype=np.uint8)
    for x, y in [(100, 100), (130, 100), (175, 130), (205, 160), (250, 100)]:
        cv2.circle(image, (x, y), 5, (30, 30, 30), -1)
    result = recognize_image(
        image,
        detector,
        conf_threshold=0.3,
        row_pitch=30.0,
        col_pitch=30.0,
        use_layout=False,
    )
    assert detector.calls and detector.calls[0][0] == 480
    assert detector.calls[0][2] == pytest.approx(0.03)
    assert result["preprocess"]["width"] == 640
    assert result["detection"]["candidate_count"] == 5
    assert result["detection"]["detected_count"] == 5
    assert result["detection"]["confidence_threshold"] == 0.3
    assert result["stats"]["dot_count"] == 5
    assert result["stats"]["cell_count"] == 3
    assert result["pinyin"] == "ba"
    assert result["text"] == "ba"
    assert result["tokens"][0]["index"] == 0
    assert result["tokens"][0]["selected_char"] == ""
    assert "issues" in result["quality"]

    annotated = render_annotation(image, result)
    assert annotated.shape == image.shape
    assert not np.array_equal(annotated, image)

    blank = np.full((480, 640, 3), 245, dtype=np.uint8)
    quality, _gray, _angle, _matrix = analyze_image_quality(blank)
    assert quality["ok"] is False
    assert quality["issues"]


def test_dot_runtime_missing_model_and_card(workspace: Path) -> None:
    """没有权重时模型不可用并给出可操作提示；缺少模型卡读取报错。"""
    dot_runtime.clear_detector_cache()
    assert dot_runtime.model_available() is False
    with pytest.raises(ConfigError) as excinfo:
        dot_runtime.get_detector()
    assert "凸点模型" in excinfo.value.message
    with pytest.raises(ConfigError):
        dot_runtime.read_model_card()
    model_dir = dot_runtime.model_dir()
    model_dir.mkdir(parents=True, exist_ok=True)
    (model_dir / "model.json").write_text('{"input_size": 1024}', encoding="utf-8")
    assert dot_runtime.read_model_card()["input_size"] == 1024
    assert dot_runtime.model_available() is False
    (model_dir / "model.pt").write_bytes(b"placeholder")
    assert dot_runtime.model_available() is True
    assert dot_runtime.layout_model_available() is False
    with pytest.raises(ConfigError):
        dot_runtime.get_layout_detector()
    dot_runtime.clear_detector_cache()


def _layout_fixture() -> tuple[np.ndarray, list[dict[str, Any]], list[dict[str, Any]]]:
    """构造正面凸点行与背面压痕行的合成版面，返回图像、格候选与凸点候选。"""
    image = np.full((340, 520, 3), 150, dtype=np.uint8)
    masks = [3, 20, 1, 3, 20, 1]
    cell_boxes: list[list[float]] = []
    for index in range(len(masks)):
        x1 = 20.0 + index * 78.0
        y1 = 80.0
        box = [x1, y1, x1 + 60.0, y1 + 150.0]
        cell_boxes.append(box)
        _paint_cell(image, box, raised=True)
    # 背面压痕行：上亮下暗，应整行被版面极性筛选排除。
    for index in range(4):
        x1 = 20.0 + index * 78.0
        box = [x1, 245.0, x1 + 60.0, 325.0]
        _paint_cell(image, box, raised=False)

    cells: list[dict[str, Any]] = [
        {"box": box, "mask": mask, "confidence": 0.92}
        for box, mask in zip(cell_boxes, masks, strict=True)
    ]
    for index in range(4):
        x1 = 20.0 + index * 78.0
        cells.append({"box": [x1, 245.0, x1 + 60.0, 325.0], "mask": 1, "confidence": 0.8})

    dots: list[dict[str, Any]] = []
    for cell_index, (box, mask) in enumerate(zip(cell_boxes, masks, strict=True)):
        for slot in cell_dot_slots(box, mask, y_offset=-1.0):
            if not slot["present"]:
                continue
            if cell_index == 4 and slot["slot"] == 3:
                # 第二组第二个“a”的第3点缺失，并在槽位区域放入上亮下暗的假痕迹。
                _paint_cell(image, slot["box"], raised=False)
                continue
            sx1, sy1, sx2, sy2 = slot["box"]
            cx, cy = (sx1 + sx2) / 2.0, (sy1 + sy2) / 2.0
            dots.append(
                {
                    "box": [cx - 8.0, cy - 8.0, cx + 8.0, cy + 8.0],
                    "confidence": 0.88,
                    "source": "test",
                }
            )
    return image, cells, dots


def _paint_cell(image: np.ndarray, box: list[float], *, raised: bool) -> None:
    """在框内画上暗下亮（raised=True）或上亮下暗的明暗带，模拟真实凸点行与压痕。"""
    x1, y1, x2, y2 = [round(v) for v in box]
    height = max(1, y2 - y1)
    band = max(1, round(0.3 * height))
    top_value, bottom_value = (55, 245) if raised else (245, 55)
    image[max(0, y1) : min(image.shape[0], y1 + band), max(0, x1) : min(image.shape[1], x2)] = (
        top_value
    )
    image[max(0, y2 - band) : min(image.shape[0], y2), max(0, x1) : min(image.shape[1], x2)] = (
        bottom_value
    )


def test_recognize_layout_filters_ghost_row_and_keeps_raised_syllables() -> None:
    """版面路径保留正面行、排除背面压痕行，解码拼音并给缺失槽位 Suspicious 证据。"""
    image, cells, dots = _layout_fixture()
    result = recognize_layout(
        image, cells, dots, confidence_threshold=0.25, candidate_confidence=0.03
    )
    assert result["method"] == "raised_side_layout_yolo"
    assert result["stats"]["line_count"] == 1
    assert result["stats"]["cell_count"] == 6
    assert result["stats"]["rejected_cells"] == 4
    assert result["stats"]["dot_count"] == 9
    assert len(result["dots"]) == 9
    assert all(dot["status"] == "matched" for dot in result["dots"])
    assert all(isinstance(dot["x"], (int, float)) for dot in result["dots"])
    assert all(isinstance(dot["confidence"], (int, float)) for dot in result["dots"])
    assert {(dot["slot"]) for dot in result["dots"]} <= {1, 2, 3, 4, 5, 6}
    assert all(dot["source"] != "layout_cell_model" for dot in result["dots"])
    assert result["stats"]["suspected_missing_slots"] == 1
    assert result["stats"]["suspected_missing_cells"] == 1
    assert result["outliers"] == []
    assert result["pinyin"] == "ba ba"
    assert result["text"] == "ba ba"
    suspicious_cells = [cell for cell in result["cells"] if cell["status"] == "suspect_missing"]
    assert len(suspicious_cells) == 1
    assert suspicious_cells[0]["suspected_slots"] == [3]
    tokens = result["tokens"]
    assert tokens[0]["candidates"] and {"char": "八"} in tokens[0]["candidates"]
    assert tokens[-1]["suspicious"] is True
    assert any("槽位3疑似漏检" in reason for reason in tokens[-1]["reasons"])


def test_recognize_layout_uses_dot_support_under_inverted_polarity() -> None:
    """页面照明反转时仍按凸点覆盖保留真实正面行，而不是按绝对明暗极性筛选。"""
    image, cells, dots = _layout_fixture()
    inverted = 255 - image
    result = recognize_layout(
        inverted, cells, dots, confidence_threshold=0.25, candidate_confidence=0.03
    )
    assert result["stats"]["line_count"] == 1
    assert result["stats"]["cell_count"] == 6
    assert result["stats"]["rejected_cells"] == 4
    assert result["stats"]["dot_count"] == 9
    assert result["pinyin"] == "ba ba"


def test_recognize_layout_falls_back_to_polarity_without_dot_candidates() -> None:
    """凸点候选缺失时退回极性规则，保证旧检测器或降级场景仍能输出行为。"""
    image, cells, _dots = _layout_fixture()
    result = recognize_layout(
        image, cells, [], confidence_threshold=0.25, candidate_confidence=0.03
    )
    assert result["stats"]["line_count"] == 1
    assert result["stats"]["cell_count"] == 6
    assert result["stats"]["rejected_cells"] == 4
    assert result["dots"] == []
    assert result["pinyin"] == "ba ba"


def test_pipeline_uses_layout_detector_without_building_grid() -> None:
    """传入版面检测器时流水线走格版面路径，并在检测引擎中记录双模型组合。"""
    image, cells, dots = _layout_fixture()
    # 流水线会先做质量预处理；把合成的正面与压痕候选整体放入 480×640 画布。
    canvas = np.full((480, 640, 3), 150, dtype=np.uint8)
    canvas[: image.shape[0], : image.shape[1]] = image

    class FakeDotDetector:
        """返回合成凸点候选的检测器。"""

        engine_name = "dot_fake"

        def detect(
            self, image_bgr: np.ndarray, conf_threshold: float | None = None
        ) -> list[dict[str, Any]]:
            return dots

    class FakeLayoutDetector:
        """返回合成格候选的版面检测器。"""

        engine_name = "layout_fake"

        def detect(self, image_bgr: np.ndarray) -> list[dict[str, Any]]:
            return cells

    result = recognize_image(
        canvas,
        FakeDotDetector(),
        conf_threshold=0.25,
        layout_detector=FakeLayoutDetector(),
    )
    assert result["method"] == "raised_side_layout_yolo"
    assert result["detection"]["engine"] == "dot_fake+cell_layout:layout_fake"
    assert result["stats"]["line_count"] == 1
    assert result["pinyin"] == "ba ba"
