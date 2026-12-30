"""现行盲文规则表测试：点位映射、标点状态、来源标注与 63 码位覆盖。"""

from odplatform.braille import tables


def test_core_tables_have_expected_counts_and_mappings() -> None:
    """声母、韵母、声调、数字和数字符保持现行盲文的核心映射。"""
    assert len(tables.INITIALS) == 18
    assert len(tables.FINALS) == 34
    assert len(tables.TONE_MARKS) == 4
    assert len(tables.DIGITS) == 10
    assert tables.INITIALS[(1, 2)] == "b"
    assert tables.INITIALS[(2, 4, 5)] == "r"
    assert tables.INITIALS[(1, 2, 4, 5)] == "g"
    assert tables.INITIALS[(1, 3)] == "k"
    assert tables.INITIALS[(1, 2, 5)] == "h"
    assert tables.FINALS[(3, 5)] == "a"
    assert tables.FINALS[(2, 4, 6)] == "ai"
    assert tables.FINALS[(2, 3, 5)] == "ao"
    assert tables.TONE_MARKS == {(1,): 1, (2,): 2, (3,): 3, (2, 3): 4}
    assert tables.NUMBER_SIGN == (3, 4, 5, 6)
    assert tables.DIGITS == {
        (1,): "1",
        (1, 2): "2",
        (1, 4): "3",
        (1, 4, 5): "4",
        (1, 5): "5",
        (1, 2, 4): "6",
        (1, 2, 4, 5): "7",
        (1, 2, 5): "8",
        (2, 4): "9",
        (2, 4, 5): "0",
    }


def test_common_punctuation_rules_and_statuses() -> None:
    """常用标点按现行盲文 g1 表的点位与多格组合完整登记。"""
    rules = {rule.name: rule for rule in tables.PUNCTUATION_RULES}
    expected = {
        "句号": ((5,), (2, 3)),
        "逗号": ((5,),),
        "顿号": ((4,),),
        "分号": ((5, 6),),
        "冒号": ((3, 6),),
        "问号": ((5,), (3,)),
        "叹号": ((5, 6), (2,)),
        "双引号": ((4, 5),),
        "单引号": ((4, 5), (4, 5)),
        "左圆括号": ((5, 6), (3,)),
        "右圆括号": ((6,), (2, 3)),
        "左书名号": ((5,), (3, 6)),
        "右书名号": ((3, 6), (2,)),
        "省略号": ((5,), (5,), (5,)),
        "破折号": ((6,), (3, 6)),
        "方头括号": ((5, 6), (2, 3)),
    }
    assert set(rules) == set(expected)
    assert len(tables.PUNCTUATION_RULES) == len(expected)
    for name, cells in expected.items():
        rule = rules[name]
        assert rule.cells == cells
        assert rule.status in {tables.STATUS_CONFIRMED, tables.STATUS_TENTATIVE}
        assert rule.source
        if rule.status == tables.STATUS_TENTATIVE:
            assert rule.tentative_reason
    assert rules["句号"].status == tables.STATUS_CONFIRMED
    assert rules["逗号"].status == tables.STATUS_CONFIRMED
    assert rules["分号"].status == tables.STATUS_CONFIRMED
    assert rules["冒号"].status == tables.STATUS_TENTATIVE
    assert rules["冒号"].decode is False
    assert rules["单引号"].status == tables.STATUS_TENTATIVE
    assert rules["单引号"].decode is False
    assert rules["破折号"].status == tables.STATUS_TENTATIVE
    assert rules["破折号"].decode is True
    assert rules["方头括号"].status == tables.STATUS_TENTATIVE
    assert rules["方头括号"].decode is True
    assert rules["双引号"].pair == ("“", "”")
    assert rules["方头括号"].pair == ("【", "】")
    assert tables.SOURCE_G1 in rules["句号"].source
    assert tables.SOURCE_DSBI in rules["句号"].source
    assert tables.SOURCE_G1_URL.startswith("https://")
    assert tables.SOURCE_CBS_URL.startswith("https://")
    assert "冒号" in rules["冒号"].note
    assert "DSBI" in rules["冒号"].note


def test_silent_marks_keep_colon_compatibility() -> None:
    """DSBI 样本中的 (3,6) 静默标记保留兼容，与 tentative 冒号规则区分。"""
    assert set(tables.SILENT_MARKS) == {(3, 6)}
    assert tables.TENTATIVE_PUNCTUATION == {(3, 6): "："}
    assert tables.CONFIRMED_PUNCTUATION == {
        (5,): "，",
        (4,): "、",
        (5, 6): "；",
    }
    assert tables.PAIRED_PUNCTUATION == {(4, 5): ("“", "”")}
    rules = {rule.name: rule for rule in tables.PUNCTUATION_RULES}
    assert rules["冒号"].cells == ((3, 6),)
    assert rules["冒号"].decode is False
    assert rules["冒号"].status == tables.STATUS_TENTATIVE


def test_latin_letters_and_signs_are_complete() -> None:
    """拉丁字母 a-z 与大小写符号齐全，小写符号保持 tentative。"""
    assert len(tables.LATIN_LETTERS) == 26
    assert tables.LATIN_LETTERS[(1,)] == "a"
    assert tables.LATIN_LETTERS[(1, 2, 4, 5)] == "g"
    assert tables.LATIN_LETTERS[(2, 4, 5, 6)] == "w"
    assert tables.LATIN_LETTERS[(1, 3, 5, 6)] == "z"
    assert tables.CAPITAL_SIGN == (6,)
    assert tables.LOWERCASE_SIGN == (5, 6)
    assert len(tables.LATIN_RULES) == 28
    letter_rules = [rule for rule in tables.LATIN_RULES if not rule.is_sign]
    sign_rules = {rule.meaning: rule for rule in tables.LATIN_RULES if rule.is_sign}
    assert len(letter_rules) == 26
    assert {rule.meaning for rule in letter_rules} == set("abcdefghijklmnopqrstuvwxyz")
    for rule in letter_rules:
        assert rule.pattern == next(
            pattern for pattern, letter in tables.LATIN_LETTERS.items() if letter == rule.meaning
        )
        assert rule.status == tables.STATUS_CONFIRMED
        assert rule.source
        assert tables.is_latin_letter(rule.pattern)
    assert sign_rules["大写字母符号"].status == tables.STATUS_CONFIRMED
    assert sign_rules["小写字母符号"].status == tables.STATUS_TENTATIVE
    assert sign_rules["大写字母符号"].pattern == (6,)
    assert sign_rules["小写字母符号"].pattern == (5, 6)
    assert all(rule.is_sign for rule in sign_rules.values())


def test_all_sixty_three_patterns_are_accounted_for() -> None:
    """63 个非空 6 点码位全部有规则，唯一未收录码位显式标记。"""
    covered: set[tuple[int, ...]] = set(tables.INITIALS)
    covered.update(tables.FINALS)
    covered.update(tables.TONE_MARKS)
    covered.update(tables.DIGITS)
    covered.add(tables.NUMBER_SIGN)
    covered.update(tables.SILENT_MARKS)
    covered.update(tables.LATIN_LETTERS)
    covered.update({tables.CAPITAL_SIGN, tables.LOWERCASE_SIGN})
    for rule in tables.PUNCTUATION_RULES:
        for pattern in rule.cells:
            assert 1 <= tables.mask_from_pattern(pattern) <= 63
            covered.add(pattern)
    assert tables.UNASSIGNED_PATTERNS == ((4, 6),)
    unassigned = set(tables.UNASSIGNED_PATTERNS)
    assert covered & unassigned == set()
    all_patterns = {tables.pattern_from_mask(mask) for mask in range(1, 64)}
    assert covered | unassigned == all_patterns
    assert len(all_patterns) == 63
    assert len(covered | unassigned) == 63


def test_decodable_punctuation_rules_are_ordered_for_longest_match() -> None:
    """参与自动解码的标点规则按格数从多到少排列，未确认项不参与。"""
    decodable = list(tables.DECODABLE_PUNCTUATION_RULES)
    assert decodable
    assert all(rule.decode for rule in decodable)
    assert len(decodable) == sum(1 for rule in tables.PUNCTUATION_RULES if rule.decode)
    assert [len(rule.cells) for rule in decodable] == sorted(
        (len(rule.cells) for rule in decodable), reverse=True
    )
    names = {rule.name for rule in decodable}
    assert "冒号" not in names
    assert "单引号" not in names
    assert {"句号", "分号", "问号", "叹号", "省略号", "破折号", "方头括号"} <= names
    assert all(rule not in decodable for rule in tables.PUNCTUATION_RULES if not rule.decode)
