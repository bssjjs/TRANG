"""评估纯计算：IoU、匹配、阈值扫描与选择测试。"""

import pytest

from odplatform.eval.analysis import (
    any_class_match,
    box_iou,
    choose_threshold,
    class_aware_match,
    threshold_sweep,
)


def test_box_iou_cases():
    assert box_iou([0, 0, 10, 10], [0, 0, 10, 10]) == 1.0
    assert box_iou([0, 0, 10, 10], [20, 20, 30, 30]) == 0.0
    assert box_iou([0, 0, 10, 10], [5, 5, 15, 15]) == pytest.approx(25 / 175)
    assert box_iou([0, 0, 0, 10], [0, 0, 0, 10]) == 0.0


def test_class_aware_match_requires_same_class_and_one_to_one():
    gt = [
        {"cls": 0, "box": [0, 0, 10, 10]},
        {"cls": 1, "box": [20, 20, 30, 30]},
    ]
    preds = [
        {"cls": 1, "conf": 0.9, "box": [20, 20, 30, 30]},
        {"cls": 0, "conf": 0.8, "box": [0, 0, 10, 10]},
        {"cls": 0, "conf": 0.7, "box": [0, 0, 10, 10]},
    ]
    result = class_aware_match(gt, preds, 0.5)
    assert result["matches"] == [(1, 0), (0, 1)]
    assert result["unmatched_preds"] == [2]
    assert result["unmatched_gt"] == []

    wrong = class_aware_match(gt, [{"cls": 0, "conf": 0.9, "box": [20, 20, 30, 30]}], 0.5)
    assert wrong["matches"] == []
    assert wrong["unmatched_gt"] == [0, 1]
    assert wrong["unmatched_preds"] == [0]


def test_any_class_match_ignores_class():
    gt = [{"cls": 0, "box": [0, 0, 10, 10]}]
    preds = [{"cls": 5, "conf": 0.9, "box": [0, 0, 10, 10]}]
    result = any_class_match(gt, preds, 0.5)
    assert result["matches"] == [(0, 0)]
    assert result["unmatched_preds"] == []


def test_threshold_sweep_and_choose():
    gt = {"a": [{"cls": 0, "box": [0, 0, 10, 10]}, {"cls": 1, "box": [20, 20, 30, 30]}]}
    preds = {
        "a": [
            {"cls": 0, "conf": 0.9, "box": [0, 0, 10, 10]},
            {"cls": 1, "conf": 0.6, "box": [20, 20, 30, 30]},
            {"cls": 1, "conf": 0.2, "box": [50, 50, 60, 60]},
        ]
    }
    rows = threshold_sweep(gt, preds, ["a"], [0.1, 0.5, 0.7], 0.5)
    assert rows[0]["tp"] == 2 and rows[0]["fp"] == 1 and rows[0]["fn"] == 0
    assert rows[1]["tp"] == 2 and rows[1]["fp"] == 0 and rows[1]["fn"] == 0
    assert rows[1]["f1"] == 1.0
    assert rows[2]["tp"] == 1 and rows[2]["fn"] == 1
    chosen = choose_threshold(rows)
    assert chosen["threshold"] == 0.5


def test_choose_threshold_tie_breaks_and_empty():
    rows = [
        {"threshold": 0.3, "f1": 0.8, "precision": 0.8},
        {"threshold": 0.4, "f1": 0.8, "precision": 0.9},
        {"threshold": 0.5, "f1": 0.8, "precision": 0.9},
    ]
    assert choose_threshold(rows)["threshold"] == 0.5
    with pytest.raises(ValueError, match="为空"):
        choose_threshold([])
