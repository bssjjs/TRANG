"""本地拼音转中文：基于词频与声调的整句候选。

当前读音按中文盲文逐方拼出，拼音本身没有声调时只能依赖上下文。
本模块用 jieba 词频和 pypinyin 声调建立本地词级索引，对整段做
Viterbi 分词选字；不访问网络，也不需要模型 API Key。
"""

from __future__ import annotations

import logging
import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache

from odplatform.braille.decode import DecodedToken, DecodeResult
from odplatform.braille.errors import BrailleError

logger = logging.getLogger(__name__)

_WORD_PENALTY = 18.0
_TONE_MATCH = 1.0
_TONE_MISMATCH = -1.2
_PHRASE_BONUS = 15.0
_LOW_FREQUENCY = 20
_MAX_WORD_LENGTH = 4
_MAX_PHRASE_LENGTH = 12
_MAX_WORDS_PER_PINYIN = 12
_MAX_COMBINATIONS = 64
_MAX_CANDIDATES = 5
_UNKNOWN_SCORE = -40.0
_UNKNOWN_TEXT = "〔?〕"
_REASON_PREFIX = "中文候选："
_ALL_CHINESE = re.compile(r"^[\u4e00-\u9fff]+$")


@dataclass(frozen=True)
class _Word:
    """一个本地词条：汉字、拼音基础形式、声调和词频得分。"""

    text: str
    bases: tuple[str, ...]
    tones: tuple[int, ...]
    score: float
    frequency: int


@dataclass(frozen=True)
class _Segment:
    """整句 Viterbi 路径上的一个分词片段。"""

    word: _Word
    start: int
    end: int


_WORD_INDEX: dict[tuple[str, ...], tuple[_Word, ...]] | None = None
_SINGLE_CACHE: dict[str, tuple[str, ...]] = {}


def _normalize_base(pinyin: str) -> str:
    """把拼音转成与盲文解码器一致的写法（ü→v、ue→ve）。"""
    text = pinyin.strip().lower().replace("ü", "v")
    if "ue" in text:
        text = text.replace("ue", "ve")
    return text


def _split_pinyin(pinyin: str) -> tuple[str, int] | None:
    """拆分拼音与声调；无声调或轻声按 0 处理。"""
    match = re.fullmatch(r"([a-zü]+)([1-5])?", pinyin.strip().lower())
    if match is None:
        return None
    base = _normalize_base(match.group(1))
    tone = int(match.group(2) or 0)
    if tone == 5:
        tone = 0
    return base, tone


def _build_index() -> dict[tuple[str, ...], tuple[_Word, ...]]:
    """用 jieba 词频和 pypinyin 读音构建本地词级索引。"""
    global _WORD_INDEX
    if _WORD_INDEX is not None:
        return _WORD_INDEX
    try:
        import jieba
        from pypinyin import Style, lazy_pinyin
    except ImportError as exc:  # pragma: no cover - 依赖缺失时的明确报错
        raise BrailleError(
            "缺少中文候选所需的本地依赖（jieba / pypinyin）。",
            "请在项目根目录执行 uv sync 安装依赖后重试。",
        ) from exc
    jieba.setLogLevel(logging.WARNING)
    jieba.dt.check_initialized()
    groups: dict[tuple[str, ...], list[_Word]] = {}
    for word, frequency in jieba.dt.FREQ.items():
        if not isinstance(frequency, int) or frequency < 3:
            continue
        if not word or len(word) > _MAX_WORD_LENGTH or not _ALL_CHINESE.fullmatch(word):
            continue
        pinyins = lazy_pinyin(
            word,
            style=Style.TONE3,
            neutral_tone_with_five=True,
            errors="ignore",
        )
        if len(pinyins) != len(word):
            continue
        parsed: list[tuple[str, int]] = []
        for pinyin in pinyins:
            item = _split_pinyin(pinyin)
            if item is None:
                parsed = []
                break
            parsed.append(item)
        if not parsed:
            continue
        bases = tuple(item[0] for item in parsed)
        tones = tuple(item[1] for item in parsed)
        groups.setdefault(bases, []).append(
            _Word(
                text=word,
                bases=bases,
                tones=tones,
                score=math.log(frequency + 1) - _WORD_PENALTY,
                frequency=frequency,
            )
        )
    index: dict[tuple[str, ...], tuple[_Word, ...]] = {}
    for bases, words in groups.items():
        words.sort(key=lambda item: (item.frequency, item.text), reverse=True)
        index[bases] = tuple(words[:_MAX_WORDS_PER_PINYIN])
    _WORD_INDEX = index
    logger.info("中文候选词库已建立：%d 组拼音", len(index))
    return index


@lru_cache(maxsize=32)
def _phrase_index_for(phrases: tuple[str, ...]) -> dict[tuple[str, ...], tuple[_Word, ...]]:
    """把教材词句转成带奖励分的词条索引。"""
    try:
        from pypinyin import Style, lazy_pinyin
    except ImportError as exc:  # pragma: no cover - 依赖缺失时的明确报错
        raise BrailleError(
            "缺少中文候选所需的本地依赖（pypinyin）。",
            "请在项目根目录执行 uv sync 安装依赖后重试。",
        ) from exc
    index: dict[tuple[str, ...], list[_Word]] = {}
    for raw in phrases:
        text = raw.strip()
        if not text or not _ALL_CHINESE.fullmatch(text):
            continue
        pinyins = lazy_pinyin(text, style=Style.TONE3, neutral_tone_with_five=True, errors="ignore")
        if len(pinyins) != len(text):
            continue
        parsed: list[tuple[str, int]] = []
        for pinyin in pinyins:
            item = _split_pinyin(pinyin)
            if item is None:
                parsed = []
                break
            parsed.append(item)
        if not parsed:
            continue
        bases = tuple(item[0] for item in parsed)
        tones = tuple(item[1] for item in parsed)
        index.setdefault(bases, []).append(
            _Word(
                text=text,
                bases=bases,
                tones=tones,
                score=_PHRASE_BONUS + len(text),
                frequency=10**6,
            )
        )
    return {bases: tuple(words) for bases, words in index.items()}


def _single_candidates(pinyin: str) -> tuple[str, ...]:
    """返回一个音节最常见的若干单字候选。"""
    parsed = _split_pinyin(pinyin)
    if parsed is None:
        return ()
    base = parsed[0]
    if base in _SINGLE_CACHE:
        return _SINGLE_CACHE[base]
    words = _build_index().get((base,), ())
    chars: list[str] = []
    for word in words:
        if word.text not in chars:
            chars.append(word.text)
        if len(chars) >= _MAX_CANDIDATES:
            break
    result = tuple(chars)
    _SINGLE_CACHE[base] = result
    return result


def _token_options(token: DecodedToken) -> list[list[tuple[str, int | None]]]:
    """列出一个盲文音节块可尝试的拼音切分（含声调）。"""
    pinyin = token.pinyin or ""
    tone = token.tone
    options: list[list[tuple[str, int | None]]] = []
    seen: set[tuple[tuple[str, int | None], ...]] = set()

    def add(sequence: list[tuple[str, int | None]]) -> None:
        key = tuple(sequence)
        if key not in seen:
            seen.add(key)
            options.append(sequence)

    add([(pinyin, tone)])
    if pinyin in {"mo", "me"}:
        add([("me" if pinyin == "mo" else "mo", tone)])
    alt_splits = getattr(token, "alt_splits", [])
    for split in alt_splits:
        if len(split) < 2:
            continue
        add([(part_pinyin, part_tone) for part_pinyin, part_tone in split])
    return options


def _combinations(
    options_per_token: list[list[list[tuple[str, int | None]]]],
) -> list[list[list[tuple[str, int | None]]]]:
    """枚举整段的候选拼音组合，限制组合数防止指数爆炸。"""
    combinations: list[list[list[tuple[str, int | None]]]] = [[]]
    for options in options_per_token:
        expanded: list[list[list[tuple[str, int | None]]]] = []
        for prefix in combinations:
            for option in options:
                expanded.append([*prefix, option])
                if len(expanded) >= _MAX_COMBINATIONS:
                    break
            if len(expanded) >= _MAX_COMBINATIONS:
                break
        combinations = expanded
    return combinations


def _viterbi(
    syllables: list[tuple[str, int | None, int]],
    phrase_index: dict[tuple[str, ...], tuple[_Word, ...]],
) -> tuple[float, tuple[_Segment, ...]] | None:
    """在本地词库上求整段的最优分词与选字路径。"""
    index = _build_index()
    size = len(syllables)
    best: list[tuple[float, tuple[_Segment, ...]] | None] = [None] * (size + 1)
    best[0] = (0.0, ())
    for start in range(size):
        state = best[start]
        if state is None:
            continue
        base_score, path = state
        max_length = min(_MAX_PHRASE_LENGTH, size - start)
        for length in range(1, max_length + 1):
            bases = tuple(syllables[start + offset][0] for offset in range(length))
            candidates = index.get(bases) or ()
            extras = phrase_index.get(bases) or ()
            if not candidates and not extras and length == 1:
                fallback = _Word(
                    text=_UNKNOWN_TEXT,
                    bases=bases,
                    tones=(0,),
                    score=_UNKNOWN_SCORE,
                    frequency=0,
                )
                pool: tuple[_Word, ...] = (fallback,)
            else:
                pool = candidates + extras
            if not pool:
                continue
            for word in pool:
                score = word.score
                for offset in range(length):
                    token_tone = syllables[start + offset][1]
                    word_tone = word.tones[offset] if offset < len(word.tones) else 0
                    if token_tone is not None and word_tone:
                        score += _TONE_MATCH if token_tone == word_tone else _TONE_MISMATCH
                total = base_score + score
                end = start + length
                current = best[end]
                if current is None or total > current[0] + 1e-12:
                    best[end] = (total, (*path, _Segment(word=word, start=start, end=end)))
    return best[size]


def _clear_reasons(token: DecodedToken) -> None:
    """清掉上一次中文转换写入的原因，保留解码阶段的原始提示。"""
    token.reasons = [reason for reason in token.reasons if not reason.startswith(_REASON_PREFIX)]
    token.suspicious = bool(token.reasons)


def _convert_run(
    tokens: list[DecodedToken],
    phrase_index: dict[tuple[str, ...], tuple[_Word, ...]],
) -> None:
    """转换同一行内连续可转写的音节块。"""
    if not tokens:
        return
    for token in tokens:
        _clear_reasons(token)
    options_per_token = [_token_options(token) for token in tokens]
    combinations = _combinations(options_per_token)
    best_score: float | None = None
    best_combo: list[list[tuple[str, int | None]]] | None = None
    best_segments: tuple[_Segment, ...] = ()
    best_syllables: list[tuple[str, int | None, int]] = []
    for combo in combinations:
        syllables: list[tuple[str, int | None, int]] = []
        for token_index, option in enumerate(combo):
            for pinyin, tone in option:
                parsed = _split_pinyin(pinyin)
                base = _normalize_base(pinyin) if parsed is None else parsed[0]
                syllables.append((base, tone, token_index))
        if not syllables:
            continue
        result = _viterbi(syllables, phrase_index)
        if result is None:
            continue
        if best_score is None or result[0] > best_score + 1e-12:
            best_score = result[0]
            best_combo = combo
            best_segments = result[1]
            best_syllables = syllables
    if best_combo is None:
        for token in tokens:
            if token.pinyin:
                token.reasons.append(f"{_REASON_PREFIX}整段拼音未匹配本地词库")
                token.suspicious = True
        return
    texts: list[list[str]] = [[] for _ in tokens]
    unknown_flags = [False] * len(tokens)
    low_flags = [False] * len(tokens)
    for segment in best_segments:
        word = segment.word
        span = segment.end - segment.start
        if word.frequency == 0:
            owner = best_syllables[segment.start][2]
            texts[owner].append(word.text)
            unknown_flags[owner] = True
            continue
        chars = list(word.text)
        if len(chars) != span:
            owner = best_syllables[segment.start][2]
            texts[owner].append(word.text)
            unknown_flags[owner] = True
            continue
        for offset, char in enumerate(chars):
            owner = best_syllables[segment.start + offset][2]
            texts[owner].append(char)
        if word.frequency < _LOW_FREQUENCY:
            for offset in range(segment.start, segment.end):
                low_flags[best_syllables[offset][2]] = True
    for token_index, token in enumerate(tokens):
        text = "".join(texts[token_index]) or _UNKNOWN_TEXT
        token.text = text
        selected_pinyins = [pinyin for pinyin, _ in best_combo[token_index]]
        if selected_pinyins:
            token.pinyin = " ".join(selected_pinyins)
        candidates = [text]
        for pinyin in selected_pinyins:
            for char in _single_candidates(pinyin):
                if char not in candidates:
                    candidates.append(char)
                if len(candidates) >= _MAX_CANDIDATES:
                    break
            if len(candidates) >= _MAX_CANDIDATES:
                break
        token.candidates = candidates[:_MAX_CANDIDATES]
        if unknown_flags[token_index] and token.pinyin:
            token.reasons.append(f"{_REASON_PREFIX}本地词库没有该拼音的候选汉字")
            token.suspicious = True
        elif low_flags[token_index]:
            token.reasons.append(f"{_REASON_PREFIX}候选词频较低，建议人工确认")
            token.suspicious = True


def convert_to_chinese(
    result: DecodeResult,
    preferred_phrases: Sequence[str] | None = None,
) -> DecodeResult:
    """把解码结果中的拼音候选转换为汉字。

    参数:
        result: 盲文解码结果，函数会原地更新每个 ``DecodedToken``。
        preferred_phrases: 教材库或用户提供的优先词句，可提高对应写法权重。

    返回:
        同一个 ``DecodeResult``，其中 ``tokens`` 的 text/candidates 已更新。
    """
    phrases = tuple(preferred_phrases or ())
    phrase_index = _phrase_index_for(phrases)
    run: list[DecodedToken] = []
    current_line: int | None = None
    for token in result.tokens:
        if current_line is not None and token.line != current_line and run:
            _convert_run(run, phrase_index)
            run = []
        current_line = token.line
        if token.pinyin:
            run.append(token)
        else:
            if run:
                _convert_run(run, phrase_index)
                run = []
    if run:
        _convert_run(run, phrase_index)
    result.suspicious_tokens = sum(1 for token in result.tokens if token.suspicious)
    return result


def render_text(result: DecodeResult) -> str:
    """把解码结果渲染为按行排列的中文文本。"""
    pieces: list[str] = []
    current_line: int | None = None
    for token in result.tokens:
        if current_line is not None and token.line != current_line:
            pieces.append("\n")
        current_line = token.line
        pieces.append(token.text or _UNKNOWN_TEXT)
    return "".join(pieces)
