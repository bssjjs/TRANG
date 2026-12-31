"""常用字候选：根据音节给出本地常用汉字列表，只供人工点选，不自动定字。"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

_CJK_RE = re.compile(r"^[\u4e00-\u9fff]$")
_DIGIT_RE = re.compile(r"[0-9]")


def normalize_pinyin(pinyin: str) -> str:
    """把拼音归一化为小写、不带声调数字、ü 写作 v 的形式。"""
    text = pinyin.strip().lower().replace("ü", "v").replace("u:", "v")
    text = _DIGIT_RE.sub("", text)
    return text.replace(" ", "").replace("\t", "")


@lru_cache(maxsize=1)
def _candidate_index() -> dict[str, list[tuple[str, int, int]]]:
    """从 jieba 词典与 pypinyin 构建「音节 → （常用字, 词频, 声调）」索引。"""
    import jieba
    from pypinyin import Style
    from pypinyin import pinyin as to_pinyin

    entries: list[tuple[int, str]] = []
    dict_path = Path(jieba.__file__).with_name("dict.txt")
    if not dict_path.is_file():
        return {}
    with dict_path.open("r", encoding="utf-8") as handle:
        for line in handle:
            parts = line.split()
            if len(parts) < 2:
                continue
            word, freq_text = parts[0], parts[1]
            if not _CJK_RE.match(word):
                continue
            try:
                freq = int(freq_text)
            except ValueError:
                continue
            entries.append((freq, word))
    entries.sort(reverse=True)
    # 只取词频最高的 6000 个单字，足以覆盖常用字，也让首次构建更快。
    entries = entries[:6000]
    index: dict[str, dict[str, tuple[int, int]]] = {}
    for freq, char in entries:
        readings = to_pinyin(char, style=Style.TONE3, heteronym=True, errors="ignore")
        for group in readings:
            for raw in group:
                match = re.search(r"([0-9])$", raw)
                tone = int(match.group(1)) if match else 0
                syllable = normalize_pinyin(raw)
                if not syllable:
                    continue
                slot = index.setdefault(syllable, {})
                previous = slot.get(char)
                if previous is None or freq > previous[0]:
                    slot[char] = (freq, tone)
    result: dict[str, list[tuple[str, int, int]]] = {}
    for syllable, chars in index.items():
        ordered = sorted(chars.items(), key=lambda item: (-item[1][0], item[0]))
        result[syllable] = [(char, freq, tone) for char, (freq, tone) in ordered]
    return result


@lru_cache(maxsize=2048)
def _candidates_cached(pinyin: str, tone: int | None, limit: int) -> tuple[str, ...]:
    """缓存高频音节的候选字，避免长页面逐 token 重复计算。"""
    syllable = normalize_pinyin(pinyin)
    if not syllable or limit <= 0:
        return ()
    rows = _candidate_index().get(syllable, [])
    if not rows:
        return ()
    if tone in (1, 2, 3, 4):
        same = [char for char, _freq, item_tone in rows if item_tone == tone]
        other = [char for char, _freq, item_tone in rows if item_tone != tone]
        ordered = same + other
    else:
        ordered = [char for char, _freq, _tone in rows]
    seen: set[str] = set()
    candidates: list[str] = []
    for char in ordered:
        if char in seen:
            continue
        seen.add(char)
        candidates.append(char)
        if len(candidates) >= limit:
            break
    return tuple(candidates)


def common_char_candidates(pinyin: str, tone: int | None = None, limit: int = 12) -> list[str]:
    """返回给定拼音的常用字候选，按词频排序；给定声调时同声调字优先。

    Args:
        pinyin: 音节（可带声调数字或 ü）。
        tone: 声调 1–4；None 或 0 表示不区分声调。
        limit: 最多返回的候选字数。

    Returns:
        常用汉字字符串列表；没有匹配时返回空列表。
    """
    return list(_candidates_cached(pinyin, tone, limit))
