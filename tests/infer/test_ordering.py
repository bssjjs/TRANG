"""推理结果排序与点位还原测试：不加载模型，只验证纯逻辑。"""

import pytest

from odplatform.infer.errors import InferError
from odplatform.infer.ordering import braille_dots, order_detections

CLASSES = tuple(f"b{index:02d}" for index in range(1, 64))


def test_braille_dots_maps_class_to_six_dots() -> None:
    """类别 0–62 对应掩码 1–63，按点 1–6 顺序还原。"""
    assert braille_dots(0) == [1, 0, 0, 0, 0, 0]
    assert braille_dots(26) == [1, 1, 0, 1, 1, 0]
    assert braille_dots(62) == [1, 1, 1, 1, 1, 1]
    for class_id in range(63):
        mask = sum(bit << position for position, bit in enumerate(braille_dots(class_id)))
        assert mask == class_id + 1


def test_braille_dots_rejects_out_of_range_class() -> None:
    """类别号越界或不是整数时给出可处理的错误。"""
    with pytest.raises(InferError, match="超出 b01–b63"):
        braille_dots(63)
    with pytest.raises(InferError, match="超出 b01–b63"):
        braille_dots(-1)
    with pytest.raises(InferError, match="必须是整数"):
        braille_dots(True)  # type: ignore[arg-type]


def test_order_groups_rows_and_sorts_left_to_right() -> None:
    """跨两行、输入乱序的预测应按先行后列整理，并保留置信度与类别。"""
    predictions = [
        {"cls": 4, "conf": 0.55, "box": (100.0, 170.0, 120.0, 210.0)},  # 行 2 左
        {"cls": 2, "conf": 0.91, "box": (340.0, 99.0, 360.0, 139.0)},  # 行 1 右
        {"cls": 0, "conf": 0.99, "box": (100.0, 100.0, 120.0, 140.0)},  # 行 1 左
        {"cls": 3, "conf": 0.77, "box": (220.0, 171.0, 240.0, 211.0)},  # 行 2 右
        {"cls": 1, "conf": 0.88, "box": (220.0, 102.0, 240.0, 142.0)},  # 行 1 中
    ]
    ordered = order_detections(predictions, CLASSES)
    assert [item["order"] for item in ordered] == [1, 2, 3, 4, 5]
    assert [item["label"] for item in ordered] == ["b01", "b02", "b03", "b05", "b04"]
    assert [(item["line"], item["position_in_line"]) for item in ordered] == [
        (1, 1),
        (1, 2),
        (1, 3),
        (2, 1),
        (2, 2),
    ]
    assert ordered[0]["dots"] == [1, 0, 0, 0, 0, 0]
    assert ordered[1]["dots"] == [0, 1, 0, 0, 0, 0]
    assert ordered[2]["confidence"] == 0.91


def test_order_keeps_input_order_for_same_center() -> None:
    """同一行内中心 x 相同的预测保持输入顺序，结果稳定可复现。"""
    predictions = [
        {"cls": 5, "conf": 0.8, "box": (10.0, 10.0, 20.0, 30.0)},
        {"cls": 3, "conf": 0.7, "box": (10.0, 10.0, 20.0, 30.0)},
    ]
    ordered = order_detections(predictions, CLASSES)
    assert [item["label"] for item in ordered] == ["b06", "b04"]


def test_order_returns_empty_for_no_predictions() -> None:
    """没有检出时返回空列表。"""
    assert order_detections([], CLASSES) == []


def test_order_rounds_confidence_and_box() -> None:
    """输出保留合适精度，避免长浮点噪声。"""
    ordered = order_detections(
        [{"cls": 0, "conf": 0.9123456, "box": (10.123, 20.456, 30.789, 40.111)}],
        CLASSES,
    )
    assert ordered[0]["confidence"] == 0.912346
    assert ordered[0]["box"] == [10.12, 20.46, 30.79, 40.11]


@pytest.mark.parametrize(
    ("predictions", "message"),
    [
        ([{"cls": 63, "conf": 0.5, "box": (0.0, 0.0, 10.0, 10.0)}], "类别号 63 超出"),
        ([{"cls": 0, "conf": 1.5, "box": (0.0, 0.0, 10.0, 10.0)}], "置信度"),
        ([{"cls": 0, "conf": 0.5, "box": (10.0, 0.0, 5.0, 10.0)}], "坐标顺序不合法"),
        ([{"cls": 0, "conf": 0.5, "box": (0.0, 0.0, 10.0)}], "格式不合法"),
        ([{"cls": 0, "conf": float("nan"), "box": (0.0, 0.0, 10.0, 10.0)}], "非有限数值"),
    ],
)
def test_order_rejects_invalid_predictions(predictions, message) -> None:
    """预测字段越界或格式异常时明确报错，不把坏数据写入结果。"""
    with pytest.raises(InferError, match=message):
        order_detections(predictions, CLASSES)


def test_order_requires_63_classes() -> None:
    """类别表不是 63 类时拒绝整理，避免把类别号映射错位。"""
    with pytest.raises(InferError, match="应有 63 项"):
        order_detections([], CLASSES[:-1])
