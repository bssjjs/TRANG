"""现行盲文规则解码测试：声韵拼合、简写、声调、数字、标点与可疑标记。"""

import pytest

from odplatform.braille.decode import decode_detections
from odplatform.braille.errors import BrailleDecodeError
from odplatform.braille.tables import label_from_pattern


def _cell(pattern, *, line=1, gap_before=None, **extra):
    """把点位组合转成一条最小检测记录。"""
    item = {"label": label_from_pattern(pattern), "line": line}
    if gap_before is not None:
        item["gap_before"] = gap_before
    item.update(extra)
    return item


def _pinyins(result):
    return [token.pinyin for token in result.tokens if token.kind == "syllable"]


def test_basic_initial_and_final_combine():
    result = decode_detections([_cell((1, 2)), _cell((3, 5))])
    assert _pinyins(result) == ["ba"]
    assert result.tokens[0].tone is None
    assert result.cells == 2


def test_gkh_become_jqx_before_i_and_umlaut():
    result = decode_detections(
        [
            _cell((1, 2, 4, 5)),
            _cell((2, 4)),
            _cell((1, 3)),
            _cell((2, 4)),
            _cell((1, 2, 5)),
            _cell((2, 3, 4, 5, 6)),
            _cell((1, 2, 4, 5)),
            _cell((3, 4, 6)),
        ]
    )
    # g+i→ji、k+i→qi、h+üe→xue、g+ü→ju；后两个音节跨过前面的韵母自动收束。
    assert _pinyins(result) == ["ji", "qi", "xue", "ju"]


def test_zero_initial_spellings():
    result = decode_detections(
        [
            _cell((2, 4)),  # i → yi
            _cell((1, 2, 4, 6)),  # ia → ya
            _cell((3, 4, 6)),  # ü → yu
            _cell((1, 3, 6)),  # u → wu
            _cell((2, 6)),  # e/o → e
        ]
    )
    assert _pinyins(result) == ["yi", "ya", "yu", "wu", "e"]


def test_single_initial_contraction_marks_abbreviated():
    result = decode_detections([_cell((1, 4, 5)), _cell((1, 5, 6)), _cell((1, 2))])
    assert _pinyins(result) == ["de", "shi", "bu"]
    assert [token.abbreviated for token in result.tokens] == [True, True, True]


def test_tone_attaches_to_current_syllable_or_last_untoned():
    result = decode_detections(
        [
            _cell((1, 5, 6)),  # sh
            _cell((1,)),  # 阴平
            _cell((2, 4)),  # i → 在“是一”中按零声母读 yi
        ]
    )
    assert [(token.pinyin, token.tone) for token in result.tokens] == [("shi", 1), ("yi", None)]
    assert result.tokens[0].abbreviated

    result = decode_detections(
        [
            _cell((1, 2)),  # b
            _cell((3, 5)),  # a → ba
            _cell((2, 3, 5)),  # ao：新音节，ba 收束
            _cell((2,)),  # 阳平应附着到当前 ao
        ]
    )
    assert [(token.pinyin, token.tone) for token in result.tokens] == [("ba", None), ("ao", 2)]


def test_number_mode_consumes_digit_cells():
    result = decode_detections(
        [
            _cell((3, 4, 5, 6)),  # 数字符号
            _cell((1, 5)),
            _cell((1,)),
            _cell((1,)),
        ]
    )
    assert result.tokens[0].kind == "number"
    assert result.tokens[0].text == "511"
    assert result.tokens[0].labels[0] == "b60"
    assert len(result.tokens[0].labels) == 4


def test_punctuation_pairs_and_tentative_period():
    result = decode_detections(
        [
            _cell((4, 5)),  # 前引号
            _cell((1, 2, 4)),
            _cell((1, 2, 5)),
            _cell((4, 5)),  # 后引号
            _cell((4,)),  # 顿号
            _cell((2, 6)),
            _cell((5,)),  # 逗号
            _cell((5, 6)),  # 初步映射的句号
        ]
    )
    punctuation = [token for token in result.tokens if token.kind == "punctuation"]
    assert [token.text for token in punctuation] == ["“", "”", "、", "，", "。"]
    assert [token.suspicious for token in punctuation] == [False, False, False, False, True]


def test_unknown_pattern_is_flagged_not_guessed():
    result = decode_detections([_cell((6,))])
    assert result.tokens[0].kind == "unknown"
    assert result.tokens[0].text == "〔?〕"
    assert result.tokens[0].suspicious
    assert result.unknown_cells == 1
    assert any("点位模式" in reason for reason in result.tokens[0].reasons)


def test_silent_b36_does_not_break_word():
    result = decode_detections(
        [
            _cell((2, 3, 4, 5)),  # t
            _cell((1, 3, 6)),  # u
            _cell((3, 6)),  # b36：跳过但不收束 tu
            _cell((1, 4, 5)),  # d
            _cell((2, 4)),  # i
        ]
    )
    assert _pinyins(result) == ["tu", "di"]
    assert result.cells == 5
    assert all(token.kind != "unknown" for token in result.tokens)


def test_gap_before_final_splits_contraction_and_zero_initial():
    no_gap = decode_detections([_cell((1, 5, 6)), _cell((2, 4))])
    assert _pinyins(no_gap) == ["shi"]
    assert no_gap.tokens[0].abbreviated is False

    with_gap = decode_detections([_cell((1, 5, 6)), _cell((2, 4), gap_before=True)])
    assert _pinyins(with_gap) == ["shi", "yi"]
    assert with_gap.tokens[0].abbreviated is True


def test_invalid_combination_splits_into_contraction_and_zero_initial():
    result = decode_detections([_cell((2, 3, 4)), _cell((1, 2, 4, 6))])
    # s + ia 不是合法音节，拆成 si（简写）和 ia→ya。
    assert _pinyins(result) == ["si", "ya"]
    assert result.tokens[0].abbreviated is True

    result = decode_detections([_cell((1, 4, 5)), _cell((1, 2, 6))])
    assert _pinyins(result) == ["de", "yin"]


def test_line_break_finalizes_previous_syllable():
    result = decode_detections(
        [
            _cell((1, 5, 6), line=1),
            _cell((2, 4), line=2),
        ]
    )
    assert [(token.pinyin, token.line) for token in result.tokens] == [("shi", 1), ("yi", 2)]
    assert [line.line for line in result.lines] == [1, 2]


def test_class_id_and_invalid_records_raise():
    result = decode_detections([{"class_id": 0, "line": 1}])
    assert result.tokens[0].labels == ["b01"]

    with pytest.raises(BrailleDecodeError):
        decode_detections([{"line": 1}])
    with pytest.raises(BrailleDecodeError):
        decode_detections([{"class_id": 99, "line": 1}])
    with pytest.raises(BrailleDecodeError):
        decode_detections([{"label": "b00", "line": 1}])
    with pytest.raises(BrailleDecodeError):
        decode_detections([{"label": "b01", "line": 0}])
    with pytest.raises(BrailleDecodeError):
        decode_detections(["not a dict"])  # type: ignore[list-item]
