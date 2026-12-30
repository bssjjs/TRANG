"""识别结果坐标联动：可疑词字符区间、盲符框映射与旧格式兼容。"""

from __future__ import annotations

from odplatform.web.recognition import build_recognition_lines, recognition_stats


def test_build_lines_maps_tokens_to_cells_boxes_and_text_offsets() -> None:
    """token.cells 指向检测列表的 0 基索引；字符区间与行原文严格对应。"""
    detections = [
        {"line": 1, "label": "b01", "confidence": 0.9, "box": [10, 20, 30, 50]},
        {"line": 1, "label": "b02", "confidence": 0.8, "box": [40, 20, 60, 50]},
        {"line": 1, "label": "b03", "confidence": 0.7, "box": [70, 20, 90, 50]},
        {"line": 2, "label": "b04", "confidence": 0.6, "box": [10, 80, 30, 110]},
    ]
    image_record = {
        "lines": [
            {
                "line": 1,
                "text": "你好，世界",
                "unknown_cells": 0,
                "suspicious_tokens": 2,
                "tokens": [
                    {"kind": "syllable", "text": "你", "cells": [0], "suspicious": False},
                    {
                        "kind": "syllable",
                        "text": "好",
                        "pinyin": "hao",
                        "cells": [1],
                        "suspicious": True,
                        "reasons": ["多候选"],
                    },
                    {"kind": "punctuation", "text": "，", "cells": [2], "suspicious": False},
                    {
                        "kind": "unknown",
                        "text": "〔?〕",
                        "cells": [3, 99],
                        "suspicious": True,
                        "reasons": ["未覆盖点位"],
                    },
                ],
            },
            {"line": 2, "text": "第二行", "unknown_cells": 1, "suspicious_tokens": 0, "tokens": []},
        ],
    }

    lines = build_recognition_lines(image_record, detections=detections)

    assert len(lines) == 2
    first = lines[0]
    assert first["boxes"] == [
        {"cell": 0, "label": "b01", "confidence": 0.9, "box": [10.0, 20.0, 30.0, 50.0]},
        {"cell": 1, "label": "b02", "confidence": 0.8, "box": [40.0, 20.0, 60.0, 50.0]},
        {"cell": 2, "label": "b03", "confidence": 0.7, "box": [70.0, 20.0, 90.0, 50.0]},
    ]
    assert first["line_box"] == [10.0, 20.0, 90.0, 50.0]
    assert first["suspicious"] is True
    good = first["suspicious_tokens"][0]
    assert good["text"] == "好"
    assert good["char_start"] == 1
    assert good["char_end"] == 2
    assert good["box"] == [40.0, 20.0, 60.0, 50.0]
    assert good["cell_boxes"][0]["cell"] == 1
    # 第二个可疑词包含越界 cell 99；有效 cell 3 仍映射到第 2 行的框。
    unknown = first["suspicious_tokens"][1]
    assert unknown["text"] == "〔?〕"
    assert unknown["cells"] == [3, 99]
    assert unknown["char_start"] == 3
    assert unknown["char_end"] == 6
    assert unknown["box"] == [10.0, 80.0, 30.0, 110.0]
    assert [cell["cell"] for cell in unknown["cell_boxes"]] == [3]
    assert recognition_stats(lines)["suspicious_tokens"] == 2

    second = lines[1]
    assert second["suspicious"] is True
    assert second["boxes"] == [
        {"cell": 3, "label": "b04", "confidence": 0.6, "box": [10.0, 80.0, 30.0, 110.0]}
    ]
    assert second["line_box"] == [10.0, 80.0, 30.0, 110.0]


def test_build_lines_ignores_invalid_boxes_and_keeps_legacy_suspicious_list() -> None:
    """非法框不参与映射；旧格式的可疑词列表仍能正常读取。"""
    detections = [
        {"line": 1, "label": "b01", "confidence": 0.9, "box": [30, 20, 10, 50]},
        {"line": "1", "label": "b02", "confidence": 0.8, "box": [10, 20, 30, 50]},
        {"line": 1, "label": "b03", "confidence": "bad", "box": [10, 20, 30, 50]},
        {"line": 1, "label": "b04", "confidence": 0.5, "box": None},
    ]
    image_record = {
        "lines": [
            {
                "line": 1,
                "text": "鸟",
                "suspicious_tokens": [{"text": "鸟", "reasons": ["旧字段"]}],
            }
        ]
    }

    lines = build_recognition_lines(image_record, detections=detections)

    assert len(lines[0]["boxes"]) == 2
    assert [box["cell"] for box in lines[0]["boxes"]] == [1, 2]
    assert lines[0]["boxes"][1]["confidence"] is None
    assert lines[0]["suspicious_tokens"][0]["text"] == "鸟"
    assert lines[0]["suspicious_tokens"][0]["box"] is None


def test_build_lines_without_detections_still_provides_tokens() -> None:
    """无坐标数据（旧运行或空检测）时保留文本与可疑标记，不编造坐标。"""
    image_record = {
        "lines": [
            {
                "line": 1,
                "text": "未知",
                "unknown_cells": 0,
                "suspicious_tokens": 1,
                "tokens": [{"kind": "unknown", "text": "未知", "cells": [2], "suspicious": True}],
            }
        ]
    }

    lines = build_recognition_lines(image_record)

    assert lines[0]["suspicious"] is True
    assert lines[0]["boxes"] == []
    assert lines[0]["line_box"] is None
    assert lines[0]["suspicious_tokens"][0]["box"] is None
    assert lines[0]["suspicious_tokens"][0]["char_start"] == 0
