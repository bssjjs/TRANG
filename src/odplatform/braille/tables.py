"""现行盲文规则表：63 个六点位模式、声母、韵母、声调、数字与已知标点。

表中的点位一律用 1–6 的编号表示，顺序为左上、左中、左下、右上、右中、右下。
数据标注里的 63 个类别 b01–b63 对应点位掩码 1–63（第 i 个点对应掩码的第 i−1 位）。
本模块只保存静态规则，不做任何文件或图像访问。

说明：标点部分只收录能用 DSBI 样本上下文解释的少数模式，并区分“已核对”“成对推测”
与“未确认”；其余点位模式在解码时会以“未知符号”给出并标为可疑，避免把未经核实的
映射当成确定结果。
"""

from __future__ import annotations

Pattern = tuple[int, ...]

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

# 已核对的标点：逗号、顿号在 DSBI 样本中上下文明确；句号仍是初步映射。
CONFIRMED_PUNCTUATION: dict[Pattern, str] = {(5,): "，", (4,): "、"}
TENTATIVE_PUNCTUATION: dict[Pattern, str] = {(5, 6): "。"}

# 成对出现的引号：DSBI 样本里 (4,5) 成对包围“邮票、船票”“用嘶哑的喉咙歌唱”等，
# 按出现顺序交替输出前引号和后引号。
PAIRED_PUNCTUATION: dict[Pattern, tuple[str, str]] = {(4, 5): ("“", "”")}

# DSBI 标注里 (3,6) 既出现在“土地、歌唱、抓住”等词内部，也出现在部分标题两侧，
# 未能确认是标点还是格式/分隔标记。解码时跳过它，不参与拼音、不输出字符，也不会
# 因此打断当前音节；这样至少不会把无根据的字符写进转写文本。
SILENT_MARKS: frozenset[Pattern] = frozenset({(3, 6)})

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
