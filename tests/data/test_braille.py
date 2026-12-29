"""盲文类别规范：六个点位与 63 个盲符类别的互相转换，以及非法输入。"""

import pytest

from odplatform.data.core.braille import (
    BRAILLE_CLASSES,
    DOT_WEIGHTS,
    class_mask,
    class_name,
    dots_of,
    mask_from_dots,
)


def test_six_dots_follow_standard_braille_order():
    """点号 1–6 的顺序是左列上中下、右列上中下，权重依次是 1、2、4、8、16、32。"""
    assert DOT_WEIGHTS == (1, 2, 4, 8, 16, 32)
    assert mask_from_dots([1, 1, 0, 1, 1, 0]) == 27
    assert dots_of(27) == (True, True, False, True, True, False)
    assert class_name(27) == "b27"


def test_all_63_classes_round_trip():
    """63 个非空点位模式与 b01–b63 一一对应，没有重复或遗漏。"""
    assert len(BRAILLE_CLASSES) == 63
    assert BRAILLE_CLASSES[0] == "b01"
    assert BRAILLE_CLASSES[-1] == "b63"
    for mask in range(1, 64):
        name = class_name(mask)
        assert class_mask(name) == mask
        assert mask_from_dots([int(bit) for bit in dots_of(mask)]) == mask
    assert len(set(BRAILLE_CLASSES)) == 63


def test_empty_mask_is_not_a_class_but_has_no_dots():
    """空盲符 0 不是类别，但可以还原成六个点都不凸。"""
    assert dots_of(0) == (False, False, False, False, False, False)
    with pytest.raises(ValueError, match="1–63"):
        class_name(0)


@pytest.mark.parametrize("mask", [-1, 64, 128])
def test_mask_out_of_range_is_rejected(mask):
    """超过 63 的模式不存在。"""
    with pytest.raises(ValueError, match="1–63"):
        class_name(mask)
    with pytest.raises(ValueError, match="0–63"):
        dots_of(mask)


@pytest.mark.parametrize("bits", [[1, 0, 1], [1, 0, 1, 0, 1, 0, 1], [1, 0, 1, 2, 0, 0]])
def test_dots_must_be_six_binary_flags(bits):
    """点位输入必须是六个 0/1。"""
    with pytest.raises(ValueError):
        mask_from_dots(bits)


@pytest.mark.parametrize("name", ["b00", "b64", "b1", "b001", "27", "Б27", "", "b-1"])
def test_class_name_must_be_b01_to_b63(name):
    """类别名只接受 b01–b63。"""
    with pytest.raises(ValueError, match="b01–b63"):
        class_mask(name)
