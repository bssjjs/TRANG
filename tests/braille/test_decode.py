"""现行盲文规则解码测试：声韵拼合、简写、声调、数字、标点与可疑标记。"""

import pytest

from odplatform.braille.decode import decode_detections
from odplatform.braille.errors import BrailleDecodeError
from odplatform.braille.tables import (
    CAPITAL_SIGN,
    DIGITS,
    LATIN_LETTERS,
    LOWERCASE_SIGN,
    NUMBER_SIGN,
    label_from_pattern,
)


def _cell(pattern, *, line=1, gap_before=None, **extra):
    """把点位组合转成一条最小检测记录。"""
    item = {"label": label_from_pattern(pattern), "line": line}
    if gap_before is not None:
        item["gap_before"] = gap_before
    item.update(extra)
    return item


def _pinyins(result):
    return [token.pinyin for token in result.tokens if token.kind == "syllable"]


def _units(result):
    """把 token 列表压成（类别，文本；音节取拼音）便于整体断言。"""
    return [
        (token.kind, token.pinyin if token.kind == "syllable" else token.text)
        for token in result.tokens
    ]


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


def test_punctuation_pairs_period_and_semicolon():
    """句号为 (5)+(2,3)、分号为 (5,6)，均按已确认映射输出且不标可疑。"""
    result = decode_detections(
        [
            _cell((4, 5)),  # 前引号
            _cell((1, 2, 4)),
            _cell((1, 2, 5)),
            _cell((4, 5)),  # 后引号
            _cell((4,)),  # 顿号
            _cell((2, 6)),
            _cell((5,)),  # 逗号
            _cell((5, 6)),  # 分号
            _cell((2, 6)),
            _cell((5,)),  # 句号第一格
            _cell((2, 3)),  # 句号第二格，同时是四声点位
        ]
    )
    punctuation = [token for token in result.tokens if token.kind == "punctuation"]
    assert [token.text for token in punctuation] == ["“", "”", "、", "，", "；", "。"]
    assert [token.suspicious for token in punctuation] == [False] * 6


def test_unknown_pattern_is_flagged_not_guessed():
    result = decode_detections([_cell((4, 6))])
    assert result.tokens[0].kind == "unknown"
    assert result.tokens[0].text == "〔?〕"
    assert result.tokens[0].suspicious
    assert result.unknown_cells == 1
    assert any("点位模式" in reason for reason in result.tokens[0].reasons)

    standalone_capital = decode_detections([_cell(CAPITAL_SIGN)])
    assert standalone_capital.tokens[0].kind == "unknown"
    assert standalone_capital.tokens[0].suspicious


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


def _cell_for_digit(digit: str):
    """按数字字符找到对应数字点位检测格。"""
    pattern = next(pattern for pattern, value in DIGITS.items() if value == digit)
    return _cell(pattern)


def test_number_mode_consumes_all_ten_digits_and_zero():
    """数字符后连续数字点位整体输出数字串，0 使用 (2,4,5)。"""
    cells = [_cell(NUMBER_SIGN)] + [_cell_for_digit(str(digit)) for digit in range(1, 10)]
    cells.append(_cell_for_digit("0"))
    result = decode_detections(cells)
    assert len(result.tokens) == 1
    token = result.tokens[0]
    assert token.kind == "number"
    assert token.text == "1234567890"
    assert len(token.cells) == 11
    assert len(token.labels) == 11
    assert token.labels[0] == "b60"
    assert not token.suspicious
    assert result.unknown_cells == 0


def test_number_mode_exits_on_non_digit_and_resumes_language_stream():
    """数字串遇到非数字点位退出数字模式，后续声韵调继续正常解析。"""
    result = decode_detections(
        [
            _cell(NUMBER_SIGN),
            _cell((1,)),  # 1
            _cell((1, 2)),  # 2
            _cell((3, 5)),  # a
            _cell((1,)),  # 阴平附着到 a，而不是继续做数字 1
            _cell((2, 3, 4, 5)),  # t
            _cell((1, 3, 6)),  # u → tu
        ]
    )
    assert _units(result) == [
        ("number", "12"),
        ("syllable", "a"),
        ("syllable", "tu"),
    ]
    assert [(token.pinyin, token.tone) for token in result.tokens if token.kind == "syllable"] == [
        ("a", 1),
        ("tu", None),
    ]
    assert not result.tokens[0].suspicious


def test_number_sign_without_digit_remains_eng_final():
    """数字符单独出现（后接非数字）仍按韵母 eng 解析，不产生空数字串。"""
    result = decode_detections([_cell(NUMBER_SIGN), _cell((3, 5))])
    assert _pinyins(result) == ["eng", "a"]
    assert all(token.kind != "number" for token in result.tokens)


def test_beng_syllable_with_number_sign_is_not_swallowed_as_number():
    """b + 数字符 + (1,) 优先还原为 beng1，数字符位置让位给韵母 eng。"""
    result = decode_detections(
        [
            _cell((1, 2)),  # b
            _cell(NUMBER_SIGN),  # 同时是韵母 eng，后接 (1,) 也可被当作数字
            _cell((1,)),  # 阴平 / 数字 1
        ]
    )
    assert len(result.tokens) == 1
    token = result.tokens[0]
    assert token.kind == "syllable"
    assert token.pinyin == "beng"
    assert token.tone == 1
    assert token.abbreviated is False


def test_number_mode_exits_before_capital_and_lowercase_letter_signs():
    """数字后接字母符号：数字模式在大小写符号处退出并输出字母，不吞并字母点位。"""
    result = decode_detections(
        [
            _cell(NUMBER_SIGN),
            _cell((1, 4)),  # 3
            _cell(CAPITAL_SIGN),
            _cell((1, 4, 5)),  # D
        ]
    )
    assert [(token.kind, token.text) for token in result.tokens] == [
        ("number", "3"),
        ("letter", "D"),
    ]
    assert not result.tokens[0].suspicious
    assert not result.tokens[1].suspicious

    lowercase = decode_detections(
        [
            _cell(NUMBER_SIGN),
            _cell((1, 2)),  # 2
            _cell(LOWERCASE_SIGN),
            _cell((1,)),  # a
            _cell((1, 2)),  # b
            _cell((1, 4)),  # c
        ]
    )
    assert [(token.kind, token.text) for token in lowercase.tokens] == [
        ("number", "2"),
        ("letter", "abc"),
    ]
    assert lowercase.tokens[1].suspicious
    assert any("小写字母符号" in reason for reason in lowercase.tokens[1].reasons)


def test_common_punctuation_multi_cell_and_tentative_marks():
    """问号、叹号、括号、书名号、方头括号、省略号、破折号按组合规则解码。"""
    result = decode_detections(
        [
            _cell((5,)),
            _cell((3,)),  # ？
            _cell((5, 6)),
            _cell((2,)),  # ！
            _cell((5, 6)),
            _cell((3,)),  # （
            _cell((2, 6)),  # e
            _cell((6,)),
            _cell((2, 3)),  # ）
            _cell((5,)),
            _cell((3, 6)),  # 《
            _cell((2, 6)),  # e
            _cell((3, 6)),
            _cell((2,)),  # 》
            _cell((5, 6)),
            _cell((2, 3)),  # 【
            _cell((2, 6)),  # e
            _cell((5, 6)),
            _cell((2, 3)),  # 】
            _cell((5,)),
            _cell((5,)),
            _cell((5,)),  # …
            _cell((6,)),
            _cell((3, 6)),  # —
        ]
    )
    punctuation = [token for token in result.tokens if token.kind == "punctuation"]
    assert [token.text for token in punctuation] == [
        "？",
        "！",
        "（",
        "）",
        "《",
        "》",
        "【",
        "】",
        "…",
        "—",
    ]
    assert [token.suspicious for token in punctuation] == [
        False,
        False,
        False,
        False,
        False,
        False,
        True,
        True,
        False,
        True,
    ]
    assert _pinyins(result) == ["e", "e", "e"]
    reasons = [reason for token in punctuation for reason in token.reasons]
    assert any("方头括号" in reason for reason in reasons)
    assert any("破折号" in reason for reason in reasons)


def test_ellipsis_takes_priority_over_consecutive_commas():
    """连续三格 (5,) 按省略号整体输出，不拆成三个逗号。"""
    result = decode_detections([_cell((5,)), _cell((5,)), _cell((5,))])
    assert [(token.kind, token.text) for token in result.tokens] == [("punctuation", "…")]
    assert result.tokens[0].cells == [0, 1, 2]


def test_multi_cell_punctuation_requires_contiguous_same_line_cells():
    """多格标点只在同一行连续格上组合，跨行或带间隔时保留逗号等单格语义。"""
    across_lines = decode_detections([_cell((5,), line=1), _cell((2, 3), line=2)])
    punctuation = [token for token in across_lines.tokens if token.kind == "punctuation"]
    assert [token.text for token in punctuation] == ["，"]
    assert not any(token.text == "。" for token in across_lines.tokens)
    assert any(token.kind == "tone" and token.suspicious for token in across_lines.tokens)

    with_gap = decode_detections([_cell((5,), line=1), _cell((2, 3), line=1, gap_before=True)])
    punctuation = [token for token in with_gap.tokens if token.kind == "punctuation"]
    assert [token.text for token in punctuation] == ["，"]
    assert not any(token.text == "。" for token in with_gap.tokens)


def test_semicolon_in_chinese_context_and_before_syllable():
    """(5,6) 在行首或汉字音节之间保持分号，不误判为小写字母符号。"""
    start = decode_detections(
        [
            _cell((5, 6)),
            _cell((1, 3, 4, 5)),  # n
            _cell((2, 4)),  # i → ni
        ]
    )
    assert _units(start) == [
        ("punctuation", "；"),
        ("syllable", "ni"),
    ]
    assert not start.tokens[0].suspicious
    assert _pinyins(start) == ["ni"]

    middle = decode_detections(
        [
            _cell((1, 2, 5)),  # h
            _cell((2, 3, 5)),  # ao → hao
            _cell((5, 6)),  # ；
            _cell((1, 3, 4, 5)),  # n
            _cell((2, 4)),  # i → ni
        ]
    )
    assert _units(middle) == [
        ("syllable", "hao"),
        ("punctuation", "；"),
        ("syllable", "ni"),
    ]
    assert not middle.tokens[1].suspicious

    after_number = decode_detections(
        [
            _cell(NUMBER_SIGN),
            _cell((1,)),  # 1
            _cell((5, 6)),  # ；
            _cell((1, 3, 4, 5)),
            _cell((2, 4)),
        ]
    )
    assert _units(after_number) == [
        ("number", "1"),
        ("punctuation", "；"),
        ("syllable", "ni"),
    ]
    assert not after_number.tokens[1].suspicious


def test_lowercase_letter_sign_at_gap_word_start_and_gap_after_punctuation():
    """(5,6) 在带间隔的词首或标点后带间隔时按小写字母符号输出并标可疑。"""
    result = decode_detections(
        [
            _cell((5, 6), gap_before=True),
            _cell((1,)),  # a
            _cell((1, 2)),  # b
            _cell((1, 4)),  # c
        ]
    )
    token = result.tokens[0]
    assert token.kind == "letter"
    assert token.text == "abc"
    assert token.suspicious
    assert token.labels == ["b48", "b01", "b03", "b09"]
    assert any("小写字母符号" in reason for reason in token.reasons)

    after_comma = decode_detections(
        [
            _cell((5,)),  # ，
            _cell((5, 6), gap_before=True),
            _cell((1,)),
            _cell((1, 2)),
            _cell((1, 4)),
        ]
    )
    assert [(token.kind, token.text) for token in after_comma.tokens] == [
        ("punctuation", "，"),
        ("letter", "abc"),
    ]
    assert after_comma.tokens[1].suspicious

    after_comma_no_gap = decode_detections(
        [
            _cell((5,)),  # ，
            _cell((5, 6)),  # 分号
            _cell((1, 3, 4, 5)),  # n
            _cell((2, 4)),  # i → ni
        ]
    )
    assert _units(after_comma_no_gap) == [
        ("punctuation", "，"),
        ("punctuation", "；"),
        ("syllable", "ni"),
    ]
    assert not after_comma_no_gap.tokens[1].suspicious

    after_comma_letters = decode_detections(
        [
            _cell((5,)),  # ，
            _cell((5, 6)),  # 无间隔、后接非拼音字母串时按小写字母符号解析
            _cell((1,)),
            _cell((1, 2)),
            _cell((1, 4)),
        ]
    )
    assert [(token.kind, token.text) for token in after_comma_letters.tokens] == [
        ("punctuation", "，"),
        ("letter", "abc"),
    ]
    assert after_comma_letters.tokens[1].suspicious


def test_lowercase_letter_sign_at_line_start_without_gap_uses_syllable_check():
    """无间隔行首 (5,6) 后接非拼音字母串按小写符号，后接合法拼音仍按分号。"""
    at_start = decode_detections(
        [
            _cell((5, 6)),  # 行首无 gap_before
            _cell((1,)),  # a
            _cell((1, 2)),  # b
            _cell((1, 4)),  # c
        ]
    )
    assert [(token.kind, token.text) for token in at_start.tokens] == [("letter", "abc")]
    assert at_start.tokens[0].suspicious

    new_line = decode_detections(
        [
            _cell((1, 2, 5)),  # h
            _cell((2, 3, 5)),  # ao → hao
            _cell((5, 6), line=2),
            _cell((1,), line=2),
            _cell((1, 2), line=2),
            _cell((1, 4), line=2),
        ]
    )
    assert _units(new_line) == [
        ("syllable", "hao"),
        ("letter", "abc"),
    ]

    valid_syllable = decode_detections(
        [
            _cell((1, 2, 5)),  # h
            _cell((2, 3, 5)),  # ao → hao
            _cell((5, 6), line=2),
            _cell((1, 3, 4, 5), line=2),  # n
            _cell((2, 4), line=2),  # i → ni
        ]
    )
    assert _units(valid_syllable) == [
        ("syllable", "hao"),
        ("punctuation", "；"),
        ("syllable", "ni"),
    ]


def test_capital_sign_outputs_uppercase_letter_run_and_requires_letters():
    """(6,) 后接拉丁字母串输出首字母大写；单独出现仍按未知标记处理。"""
    result = decode_detections(
        [
            _cell(CAPITAL_SIGN),
            _cell((1, 2, 5)),  # h
            _cell((1, 5)),  # e
            _cell((1, 2, 3)),  # l
            _cell((1, 2, 3)),  # l
            _cell((1, 3, 5)),  # o
        ]
    )
    assert len(result.tokens) == 1
    token = result.tokens[0]
    assert token.kind == "letter"
    assert token.text == "Hello"
    assert token.labels[0] == "b32"
    assert len(token.cells) == 6
    assert not token.suspicious
    assert token.reasons == []

    standalone = decode_detections([_cell(CAPITAL_SIGN)])
    assert standalone.tokens[0].kind == "unknown"
    assert standalone.tokens[0].suspicious

    spaced = decode_detections([_cell(CAPITAL_SIGN), _cell((5,))])
    assert spaced.tokens[0].kind == "unknown"
    assert spaced.unknown_cells == 1
    assert all(token.kind != "letter" for token in spaced.tokens)


def test_all_latin_letter_patterns_map_to_a_to_z_in_letter_run():
    """a-z 的 26 个点位模式在字母串中全部能还原为对应拉丁字母。"""
    letters = [letter for letter in "abcdefghijklmnopqrstuvwxyz"]
    cells = [_cell(LOWERCASE_SIGN, gap_before=True)]
    for letter in letters:
        pattern = next(p for p, value in LATIN_LETTERS.items() if value == letter)
        cells.append(_cell(pattern))
    result = decode_detections(cells)
    assert len(result.tokens) == 1
    assert result.tokens[0].kind == "letter"
    assert result.tokens[0].text == "abcdefghijklmnopqrstuvwxyz"
    assert result.tokens[0].suspicious


def test_double_quote_pattern_and_single_quotes_decode_as_alternating_quotes():
    """(4,5) 单格按双引号交替开合，单引号规则保留在表中但不自动输出。"""
    result = decode_detections([_cell((4, 5)), _cell((4, 5))])
    assert [(token.kind, token.text) for token in result.tokens] == [
        ("punctuation", "“"),
        ("punctuation", "”"),
    ]
    assert all(not token.suspicious for token in result.tokens)


def test_silent_b36_is_skipped_without_breaking_syllable():
    """(3,6) 兼容 DSBI 样本静默标记：不输出冒号字符、不标未知，也不收束当前音节。"""
    result = decode_detections([_cell((3, 6))])
    assert result.tokens == []
    assert result.unknown_cells == 0

    embedded = decode_detections(
        [
            _cell((1, 3, 4, 5)),  # n
            _cell((2, 4)),  # i
            _cell((3, 6)),  # 静默标记
            _cell((1, 2, 5)),  # h
            _cell((2, 3, 5)),  # ao → ni hao
        ]
    )
    assert _pinyins(embedded) == ["ni", "hao"]
    assert all(token.kind != "punctuation" for token in embedded.tokens)
    assert all(token.kind != "unknown" for token in embedded.tokens)
