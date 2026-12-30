"""现行盲文规则表：63 个六点位模式、声母、韵母、声调、数字、拉丁字母与常用标点。

表中的点位一律用 1–6 的编号表示，顺序为左上、左中、左下、右上、右中、右下。
数据标注里的 63 个类别 b01–b63 对应点位掩码 1–63（第 i 个点对应掩码的第 i−1 位）。
本模块只保存静态规则，不做任何文件或图像访问。

主要依据 liblouis 现行盲文表 ``zhcn-g1.ctb``（v2018-09-10）与 DSBI 标注样本上下文；
国家通用盲文表 ``zhcn-cbs.ctb``（v2022-08-05）仅作旁证。标点与字母规则逐条记录
``status``（``confirmed`` / ``tentative``）和来源；与样本冲突或证据不足的映射保留
初步标记，解码时仍标为可疑或按未知处理，不把未确认结果伪装成确定结论。
"""

from __future__ import annotations

from dataclasses import dataclass

Pattern = tuple[int, ...]

STATUS_CONFIRMED = "confirmed"
STATUS_TENTATIVE = "tentative"

SOURCE_G1 = "现行盲文 liblouis zhcn-g1.ctb（v2018-09-10）"
SOURCE_G1_URL = "https://github.com/liblouis/liblouis/blob/master/tables/zhcn-g1.ctb"
SOURCE_CBS = "国家通用盲文 liblouis zhcn-cbs.ctb（v2022-08-05）"
SOURCE_CBS_URL = "https://github.com/liblouis/liblouis/blob/master/tables/zhcn-cbs.ctb"
SOURCE_G1_TESTS = "liblouis zhcn-g1 测试样例（liblouis_test_zhcn-g1.yaml）"
SOURCE_DSBI = "DSBI 标注样本上下文"
SOURCE_CORE = "现行盲文规则表（DSBI 参考表；与 liblouis zhcn-g1.ctb 点位核对）"


@dataclass(frozen=True)
class PunctuationRule:
    """一条标点规则：可占一格或多格，记录文本、成对关系、确认状态与来源。"""

    name: str
    cells: tuple[Pattern, ...]
    text: str = ""
    pair: tuple[str, str] | None = None
    status: str = STATUS_CONFIRMED
    source: str = SOURCE_G1
    note: str = ""
    tentative_reason: str = ""
    decode: bool = True

    @property
    def labels(self) -> tuple[str, ...]:
        """该标点按书写顺序占用的盲符类别名序列。"""
        return tuple(label_from_pattern(pattern) for pattern in self.cells)


@dataclass(frozen=True)
class LatinRule:
    """一条拉丁字母或字母符号规则，记录含义、确认状态与来源。"""

    pattern: Pattern
    meaning: str
    status: str
    source: str
    note: str = ""
    is_sign: bool = False


# 声母表（与参考表逐项核对）。g/k/h 在 i、ü 前分别变读为 j/q/x；表头中 j/q/x 与
# g/k/h 共用点位，不单独列出。
INITIALS: dict[Pattern, str] = {
    (1, 2): "b",
    (1, 2, 3, 4): "p",
    (1, 3, 4): "m",
    (1, 2, 4): "f",
    (1, 4, 5): "d",
    (2, 3, 4, 5): "t",
    (1, 3, 4, 5): "n",
    (1, 2, 3): "l",
    (1, 2, 4, 5): "g",
    (1, 3): "k",
    (1, 2, 5): "h",
    (3, 4): "zh",
    (1, 2, 3, 4, 5): "ch",
    (1, 5, 6): "sh",
    (2, 4, 5): "r",
    (1, 3, 5, 6): "z",
    (1, 4): "c",
    (2, 3, 4): "s",
}

# 韵母表（共 34 个）。(2, 6) 在 b/p/m/f 后读 o，其余读 e；ü 类韵母写作 ü。
FINALS: dict[Pattern, str] = {
    (3, 5): "a",
    (2, 4): "i",
    (1, 3, 6): "u",
    (3, 4, 6): "ü",
    (2, 4, 6): "ai",
    (2, 3, 5): "ao",
    (2, 3, 4, 6): "ei",
    (1, 2, 3, 5, 6): "ou",
    (1, 2, 4, 6): "ia",
    (3, 4, 5): "iao",
    (1, 5): "ie",
    (1, 2, 5, 6): "iu",
    (1, 2, 3, 4, 5, 6): "ua",
    (1, 3, 4, 5, 6): "uai",
    (2, 4, 5, 6): "ui",
    (1, 3, 5): "uo",
    (2, 3, 4, 5, 6): "üe",
    (1, 2, 3, 6): "an",
    (2, 3, 6): "ang",
    (3, 5, 6): "en",
    (3, 4, 5, 6): "eng",
    (1, 4, 6): "ian",
    (1, 3, 4, 6): "iang",
    (1, 2, 6): "in",
    (1, 6): "ing",
    (1, 2, 4, 5, 6): "uan",
    (2, 3, 5, 6): "uang",
    (2, 5): "uen",
    (2, 5, 6): "ong",
    (1, 2, 3, 4, 6): "üan",
    (4, 5, 6): "ün",
    (1, 4, 5, 6): "iong",
    (2, 6): "e/o",
    (1, 2, 3, 5): "er",
}

# 声调符号：阴平、阳平、上声、去声。
TONE_MARKS: dict[Pattern, int] = {
    (1,): 1,
    (2,): 2,
    (3,): 3,
    (2, 3): 4,
}

# 数字符号与数字点位（1–9、0 依次对应 a–e、f–i、j 的点位形状）。
NUMBER_SIGN: Pattern = (3, 4, 5, 6)
DIGITS: dict[Pattern, str] = {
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

# 常用标点规则（多格标点按书写顺序列出）。现行盲文 g1 中：
# - 逗号 (5)、顿号 (4)、分号 (5,6)、双引号 (4,5) 占一格；
# - 句号 (5)+(2,3)、问号 (5)+(3)、叹号 (5,6)+(2)、圆括号、书名号、方头括号占两格；
# - 省略号每个占三格 (5)+(5)+(5)。
# 冒号 (3,6) 在规范中是冒号，但 DSBI 样本里常作静默/分隔标记；为兼容样本行为，
# 解码时仍由 SILENT_MARKS 跳过、不输出冒号。单引号与连续双引号同形，只入表不自动解析。
PUNCTUATION_RULES: tuple[PunctuationRule, ...] = (
    PunctuationRule(
        name="句号",
        cells=((5,), (2, 3)),
        text="。",
        status=STATUS_CONFIRMED,
        source=f"{SOURCE_DSBI}；{SOURCE_G1}",
        note="两格组合 (5)+(2,3)；DSBI 样本与 g1 规则一致",
    ),
    PunctuationRule(
        name="逗号",
        cells=((5,),),
        text="，",
        status=STATUS_CONFIRMED,
        source=f"{SOURCE_DSBI}；{SOURCE_G1}",
        note="DSBI 样本与 g1 规则一致",
    ),
    PunctuationRule(
        name="顿号",
        cells=((4,),),
        text="、",
        status=STATUS_CONFIRMED,
        source=f"{SOURCE_DSBI}；{SOURCE_G1}",
        note="DSBI 样本与 g1 规则一致",
    ),
    PunctuationRule(
        name="分号",
        cells=((5, 6),),
        text="；",
        status=STATUS_CONFIRMED,
        source=f"{SOURCE_G1}；{SOURCE_CBS}",
        note="与拉丁小写字母符号同码；无行首/词首语境时按分号解析",
    ),
    PunctuationRule(
        name="冒号",
        cells=((3, 6),),
        text="：",
        status=STATUS_TENTATIVE,
        source=f"{SOURCE_G1}；{SOURCE_DSBI}",
        note="规范冒号为 (3,6)，但 DSBI 样本常把 (3,6) 用作静默/分隔标记；保留 SILENT_MARKS 兼容，自动转写跳过、不输出冒号",
        tentative_reason="冒号与 DSBI 静默/分隔标记同码，语义未确认，暂不输出",
        decode=False,
    ),
    PunctuationRule(
        name="问号",
        cells=((5,), (3,)),
        text="？",
        status=STATUS_CONFIRMED,
        source=SOURCE_G1,
        note="两格组合 (5)+(3)；g1 中〈（左单书名号）与问号同码，此处按常用问号解析",
    ),
    PunctuationRule(
        name="叹号",
        cells=((5, 6), (2,)),
        text="！",
        status=STATUS_CONFIRMED,
        source=SOURCE_G1,
        note="两格组合 (5,6)+(2)",
    ),
    PunctuationRule(
        name="双引号",
        cells=((4, 5),),
        pair=("“", "”"),
        status=STATUS_CONFIRMED,
        source=f"{SOURCE_DSBI}；{SOURCE_G1}",
        note="按出现顺序交替输出前引号和后引号",
    ),
    PunctuationRule(
        name="单引号",
        cells=((4, 5), (4, 5)),
        pair=("‘", "’"),
        status=STATUS_TENTATIVE,
        source=SOURCE_G1,
        note="g1 中单引号占两格 (4,5)+(4,5)，与连续两个双引号同形；对照表收录，自动转写暂不解析",
        tentative_reason="单引号与连续双引号同形，语义未确认，暂不输出",
        decode=False,
    ),
    PunctuationRule(
        name="左圆括号",
        cells=((5, 6), (3,)),
        text="（",
        status=STATUS_CONFIRMED,
        source=SOURCE_G1,
        note="两格组合 (5,6)+(3)；国家通用盲文 cbs 的左括号点位不同（56-36），本表按现行盲文 g1",
    ),
    PunctuationRule(
        name="右圆括号",
        cells=((6,), (2, 3)),
        text="）",
        status=STATUS_CONFIRMED,
        source=SOURCE_G1,
        note="两格组合 (6)+(2,3)；国家通用盲文 cbs 的右括号点位不同（36-23），本表按现行盲文 g1",
    ),
    PunctuationRule(
        name="左书名号",
        cells=((5,), (3, 6)),
        text="《",
        status=STATUS_CONFIRMED,
        source=SOURCE_G1,
        note="两格组合 (5)+(3,6)",
    ),
    PunctuationRule(
        name="右书名号",
        cells=((3, 6), (2,)),
        text="》",
        status=STATUS_CONFIRMED,
        source=SOURCE_G1,
        note="两格组合 (3,6)+(2)",
    ),
    PunctuationRule(
        name="省略号",
        cells=((5,), (5,), (5,)),
        text="…",
        status=STATUS_CONFIRMED,
        source=SOURCE_G1,
        note="g1 中每个省略号占三格 (5)+(5)+(5)；连续六个 (5) 输出“……”。与逗号同码，连续三个及以上 (5) 时优先按省略号解析",
    ),
    PunctuationRule(
        name="破折号",
        cells=((6,), (3, 6)),
        text="—",
        status=STATUS_TENTATIVE,
        source=SOURCE_G1,
        note="g1 中仅见于扩展 repeated/FE31 规则 (6)+(3,6)，非现行盲文核心标点表；自动转写按初步映射输出并标可疑",
        tentative_reason="破折号仅依据 g1 扩展/repeated 规则，尚未用样本核对，按初步映射输出",
    ),
    PunctuationRule(
        name="方头括号",
        cells=((5, 6), (2, 3)),
        pair=("【", "】"),
        status=STATUS_TENTATIVE,
        source=SOURCE_G1,
        note="g1 中开括号与闭括号同码 (5,6)+(2,3)，按出现顺序交替输出【和】；尚未用样本核对，标为初步",
        tentative_reason="方头括号开闭同码，按交替推测输出，尚未用样本核对",
    ),
)

# 可自动解析的标点按格数从多到少匹配，避免单格符号抢在多格组合之前。
DECODABLE_PUNCTUATION_RULES: tuple[PunctuationRule, ...] = tuple(
    sorted(
        (rule for rule in PUNCTUATION_RULES if rule.decode),
        key=lambda rule: len(rule.cells),
        reverse=True,
    )
)

# 兼容旧接口的单格摘要；完整规则（含多格标点、状态和来源）以 PUNCTUATION_RULES 为准。
CONFIRMED_PUNCTUATION: dict[Pattern, str] = {(5,): "，", (4,): "、", (5, 6): "；"}
TENTATIVE_PUNCTUATION: dict[Pattern, str] = {(3, 6): "："}
PAIRED_PUNCTUATION: dict[Pattern, tuple[str, str]] = {(4, 5): ("“", "”")}

# DSBI 标注里 (3,6) 既出现在“土地、歌唱、抓住”等词内部，也出现在部分标题两侧，
# 常作格式/分隔标记而不是冒号。解码时跳过它，不参与拼音、不输出字符，也不会因此
# 打断当前音节；规范中 (3,6) 为冒号，冲突已在 PUNCTUATION_RULES 的“冒号”条目注明。
SILENT_MARKS: frozenset[Pattern] = frozenset({(3, 6)})

# 拉丁字母 a–z 的点位（与 g1/cbs 一致）。小写字母需前置小写字母符号 (5,6)，
# 大写字母需前置大写字母符号 (6,)；这些点位与声母、韵母、声调、数字大量同码。
LATIN_LETTERS: dict[Pattern, str] = {
    (1,): "a",
    (1, 2): "b",
    (1, 4): "c",
    (1, 4, 5): "d",
    (1, 5): "e",
    (1, 2, 4): "f",
    (1, 2, 4, 5): "g",
    (1, 2, 5): "h",
    (2, 4): "i",
    (2, 4, 5): "j",
    (1, 3): "k",
    (1, 2, 3): "l",
    (1, 3, 4): "m",
    (1, 3, 4, 5): "n",
    (1, 3, 5): "o",
    (1, 2, 3, 4): "p",
    (1, 2, 3, 4, 5): "q",
    (1, 2, 3, 5): "r",
    (2, 3, 4): "s",
    (2, 3, 4, 5): "t",
    (1, 3, 6): "u",
    (1, 2, 3, 6): "v",
    (2, 4, 5, 6): "w",
    (1, 3, 4, 6): "x",
    (1, 3, 4, 5, 6): "y",
    (1, 3, 5, 6): "z",
}

CAPITAL_SIGN: Pattern = (6,)
LOWERCASE_SIGN: Pattern = (5, 6)

LATIN_RULES: tuple[LatinRule, ...] = (
    *(
        LatinRule(
            pattern=pattern,
            meaning=letter,
            status=STATUS_CONFIRMED,
            source=SOURCE_G1,
            note=f"小写字母 {letter} 需前置小写字母符号 (5,6)（与分号同码），大写需前置 (6,)",
        )
        for pattern, letter in LATIN_LETTERS.items()
    ),
    LatinRule(
        pattern=CAPITAL_SIGN,
        meaning="大写字母符号",
        status=STATUS_CONFIRMED,
        source=f"{SOURCE_G1}；{SOURCE_CBS}",
        note="置于拉丁字母前表示该字母大写；g1、cbs 及测试样例均为 (6)",
        is_sign=True,
    ),
    LatinRule(
        pattern=LOWERCASE_SIGN,
        meaning="小写字母符号",
        status=STATUS_TENTATIVE,
        source=f"{SOURCE_G1}；{SOURCE_G1_TESTS}",
        note="与分号 (5,6) 同码；现行盲文测试样例“带u盘”用 (5,6) 引出小写字母 u。仅在带词首间隔，或行首/标点/数字等非音节标记之后且后续字母串不构成单个拼音音节时按小写字母解析，否则按分号处理",
        is_sign=True,
    ),
)

# 63 个非空点位中，现行盲文核心规则里没有单格含义的模式；对照表保留占位并标未确认，
# 解码遇到时输出未知占位、标为可疑。
UNASSIGNED_PATTERNS: tuple[Pattern, ...] = ((4, 6),)

# 单独一个声母成音节时的默认读音（盲文简写；例：d=的、sh=是、b=不）。
INITIAL_CONTRACTIONS: dict[str, str] = {
    "b": "bu",
    "d": "de",
    "g": "ge",
    "h": "he",
    "l": "le",
    "m": "men",
    "sh": "shi",
    "zh": "zhi",
    "ch": "chi",
    "r": "ri",
    "z": "zi",
    "c": "ci",
    "s": "si",
}

# 零声母音节的书写形式（盲文只写韵母，拼音按汉语拼音方案补写 y/w）。
ZERO_INITIAL_SPELLING: dict[str, str] = {
    "i": "yi",
    "ia": "ya",
    "ie": "ye",
    "iao": "yao",
    "iu": "you",
    "ian": "yan",
    "in": "yin",
    "iang": "yang",
    "ing": "ying",
    "iong": "yong",
    "u": "wu",
    "ua": "wa",
    "uo": "wo",
    "uai": "wai",
    "ui": "wei",
    "uan": "wan",
    "uen": "wen",
    "uang": "wang",
    "ong": "weng",
    "ü": "yu",
    "üe": "yue",
    "üan": "yuan",
    "ün": "yun",
}

# 63 个类别名，按掩码 1–63 排列：b01、b02、…、b63。
CLASS_LABELS: tuple[str, ...] = tuple(f"b{mask:02d}" for mask in range(1, 64))


def pattern_from_mask(mask: int) -> Pattern:
    """把 1–63 的点位掩码转成按点 1–6 排列的 6 元组（只包含值为 1 的点号）。"""
    if isinstance(mask, bool) or not isinstance(mask, int) or not 1 <= mask <= 63:
        raise ValueError(f"点位掩码必须是 1–63 的整数，当前为 {mask!r}")
    return tuple(index + 1 for index in range(6) if (mask >> index) & 1)


def mask_from_pattern(pattern: Pattern) -> int:
    """把点号序列（如 (1, 2, 4, 5)）转成 1–63 的掩码。"""
    dots = set(int(item) for item in pattern)
    if not dots or not dots <= {1, 2, 3, 4, 5, 6}:
        raise ValueError(f"点位必须是 1–6 的非空组合，当前为 {pattern!r}")
    return sum(1 << (dot - 1) for dot in dots)


def pattern_from_label(label: str) -> Pattern:
    """把类别名 b01–b63 转成点位序列；非法名称抛出 ValueError。"""
    text = str(label).strip().lower()
    if not text.startswith("b") or len(text) != 3 or not text[1:].isdigit():
        raise ValueError(f"盲符类别名应形如 b01–b63，当前为 {label!r}")
    mask = int(text[1:])
    return pattern_from_mask(mask)


def label_from_pattern(pattern: Pattern) -> str:
    """把点位序列转成类别名 b01–b63。"""
    return f"b{mask_from_pattern(pattern):02d}"


def pattern_from_index(class_id: int) -> Pattern:
    """把 0–62 的类别号转成点位序列。"""
    if isinstance(class_id, bool) or not isinstance(class_id, int) or not 0 <= class_id <= 62:
        raise ValueError(f"类别号必须是 0–62 的整数，当前为 {class_id!r}")
    return pattern_from_mask(class_id + 1)


def is_initial(pattern: Pattern) -> bool:
    """该点位模式是否属于声母表。"""
    return pattern in INITIALS


def is_final(pattern: Pattern) -> bool:
    """该点位模式是否属于韵母表。"""
    return pattern in FINALS


def is_tone(pattern: Pattern) -> bool:
    """该点位模式是否可能表示声调符号。"""
    return pattern in TONE_MARKS


def is_latin_letter(pattern: Pattern) -> bool:
    """该点位模式是否属于拉丁字母 a–z 表（需前置大小写字母符号）。"""
    return pattern in LATIN_LETTERS


def is_letter_sign(pattern: Pattern) -> bool:
    """该点位模式是否为大写或小写字母符号。"""
    return pattern in {CAPITAL_SIGN, LOWERCASE_SIGN}
