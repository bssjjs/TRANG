"""推理后处理测试：类别无关重复框抑制的几何判定、顺序与参数校验。"""

import pytest

from odplatform.infer.errors import InferError
from odplatform.infer.postprocess import suppress_duplicate_predictions


def _box(conf: float, coords: tuple[float, float, float, float], **extra) -> dict:
    item = {"cls": 0, "conf": conf, "box": coords}
    item.update(extra)
    return item


def test_suppresses_cross_class_overlapping_boxes_and_keeps_original_order() -> None:
    """不同类别但几乎重合的框只保留置信度最高者，保留项维持输入顺序。"""
    predictions = [
        _box(0.60, (0.0, 0.0, 10.0, 20.0), cls=1),
        _box(0.90, (0.0, 0.0, 10.0, 20.0), cls=2),
        _box(0.80, (100.0, 100.0, 110.0, 120.0), cls=3),
    ]
    kept, removed = suppress_duplicate_predictions(predictions, iou_threshold=0.8)
    assert removed == 1
    assert [item["cls"] for item in kept] == [2, 3]
    assert [item["conf"] for item in kept] == [0.9, 0.8]
    assert len(predictions) == 3


def test_partial_overlap_and_low_iou_are_kept() -> None:
    """IoU 等于阈值或明显不重叠的框不会被抑制（仅严格大于阈值才视为重复）。"""
    predictions = [
        _box(0.9, (0.0, 0.0, 10.0, 10.0)),
        _box(0.8, (0.0, 0.0, 10.0, 8.0)),
        _box(0.7, (20.0, 0.0, 30.0, 10.0)),
    ]
    # 前两框交集 80、并集 120，IoU=2/3；阈值 0.8 时不抑制。
    kept, removed = suppress_duplicate_predictions(predictions, iou_threshold=0.8)
    assert removed == 0
    assert [item["conf"] for item in kept] == [0.9, 0.8, 0.7]

    exact_predictions = [
        _box(0.9, (0.0, 0.0, 10.0, 10.0)),
        _box(0.8, (0.0, 0.0, 10.0, 10.0)),
    ]
    kept_at_one, removed_at_one = suppress_duplicate_predictions(
        exact_predictions, iou_threshold=1.0
    )
    assert removed_at_one == 0 and len(kept_at_one) == 2
    kept_strict, removed_strict = suppress_duplicate_predictions(
        exact_predictions, iou_threshold=0.99
    )
    assert removed_strict == 1 and [item["conf"] for item in kept_strict] == [0.9]


def test_equal_confidence_keeps_earlier_prediction() -> None:
    """置信度相同时按输入顺序保留靠前的一项。"""
    predictions = [
        _box(0.5, (0.0, 0.0, 10.0, 10.0), tag="first"),
        _box(0.5, (0.0, 0.0, 10.0, 10.0), tag="second"),
    ]
    kept, removed = suppress_duplicate_predictions(predictions)
    assert removed == 1
    assert [item["tag"] for item in kept] == ["first"]


def test_empty_predictions() -> None:
    """空预测列表返回空结果且不报错。"""
    assert suppress_duplicate_predictions([]) == ([], 0)


@pytest.mark.parametrize("threshold", [0.0, -0.1, 1.01, float("nan"), float("inf"), True, "0.8"])
def test_invalid_iou_threshold(threshold) -> None:
    """阈值必须是 (0, 1] 内的数值，布尔值也不接受。"""
    with pytest.raises(InferError, match="后处理去重 IoU 阈值"):
        suppress_duplicate_predictions([], iou_threshold=threshold)


@pytest.mark.parametrize(
    "prediction",
    [
        {"conf": 0.5},
        {"conf": 0.5, "box": (0.0, 0.0, 10.0)},
        {"conf": "bad", "box": (0.0, 0.0, 10.0, 10.0)},
        {"conf": 1.2, "box": (0.0, 0.0, 10.0, 10.0)},
        {"conf": 0.5, "box": (10.0, 0.0, 0.0, 10.0)},
        {"conf": 0.5, "box": (0.0, 0.0, float("nan"), 10.0)},
    ],
)
def test_invalid_prediction_item(prediction) -> None:
    """预测项缺字段、类型错误、置信度越界或坐标倒置时给出明确错误。"""
    with pytest.raises(InferError, match="原始预测"):
        suppress_duplicate_predictions([prediction])
