"""本地拼音转中文候选测试：词库路径、e/o 变体、偏好词句与文本渲染。"""

from odplatform.braille.chinese import convert_to_chinese, render_text
from odplatform.braille.decode import decode_detections
from odplatform.braille.tables import label_from_pattern


def _cell(pattern, *, line=1, gap_before=None):
    item = {"label": label_from_pattern(pattern), "line": line}
    if gap_before is not None:
        item["gap_before"] = gap_before
    return item


def test_mo_me_variant_uses_context():
    # shen + m(2,6)：解码器按常规读 mo；中文候选尝试 me 后应得到“什么”。
    result = decode_detections(
        [
            _cell((1, 5, 6)),
            _cell((3, 5, 6)),
            _cell((1, 3, 4)),
            _cell((2, 6)),
        ]
    )
    assert [token.pinyin for token in result.tokens] == ["shen", "mo"]
    convert_to_chinese(result)
    assert render_text(result) == "什么"


def test_preferred_phrase_changes_candidate():
    # 诗人 / 使人 同音；给出教材词句时应优先“诗人”。
    result = decode_detections(
        [_cell((1, 5, 6)), _cell((2, 4)), _cell((2, 4, 5)), _cell((3, 5, 6))]
    )
    assert [token.pinyin for token in result.tokens] == ["shi", "ren"]
    convert_to_chinese(result, preferred_phrases=["诗人"])
    assert render_text(result) == "诗人"
    assert all(token.candidates for token in result.tokens)


def test_unknown_and_punctuation_keep_line_structure():
    result = decode_detections(
        [
            _cell((1, 2)),
            _cell((3, 5)),
            _cell((6,)),
            _cell((5,), line=2),
        ]
    )
    convert_to_chinese(result)
    text = render_text(result)
    assert "\n" in text
    assert "〔?〕" in text
    assert "，" in text


def test_suspicious_tokens_are_recomputed_after_conversion():
    result = decode_detections([_cell((6,))])
    convert_to_chinese(result)
    assert result.suspicious_tokens == sum(1 for token in result.tokens if token.suspicious)
    assert result.suspicious_tokens >= 1


def test_alt_split_and_preferred_phrase_choose_yi_zhi():
    # sh+i 可读成 shi（诗）或 shi（是）+ yi（一）；教材短语应选出“是一支”。
    cells = [
        _cell((1, 5, 6), line=1),
        _cell((2, 4), line=1),
        _cell((3, 4), line=1),
        _cell((1,), line=1),
        _cell((1, 5, 6), line=2),
        _cell((2, 4), line=2),
        _cell((3, 4), line=2),
        _cell((1,), line=2),
    ]
    result = decode_detections(cells)
    assert result.tokens[0].alt_splits == [[("shi", None), ("yi", None)]]
    convert_to_chinese(result, preferred_phrases=["是一支"])
    assert render_text(result) == "是一支\n是一支"


def test_preferred_phrase_uses_contraction_and_final_split():
    # d+uan+tone3 默认读 duan3，也可切成 de + wan3；教材短语应选出“的晚”。
    cells = [
        _cell((1, 2, 5, 6)),
        _cell((2, 3, 4, 5, 6)),
        _cell((1, 2, 3)),
        _cell((1, 3, 4, 6)),
        _cell((1, 4, 5)),
        _cell((1, 2, 4, 5, 6)),
        _cell((3,)),
        _cell((1, 5, 6)),
        _cell((2, 3, 6)),
    ]
    result = decode_detections(cells)
    assert result.tokens[3].pinyin == "duan"
    assert result.tokens[3].alt_splits == [[("de", None), ("wan", 3)]]
    convert_to_chinese(result, preferred_phrases=["有月亮的晚上"])
    assert render_text(result) == "有月亮的晚上"
