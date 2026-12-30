"""现行盲文解码：把按阅读顺序排列的盲符检测记录解码为拼音音节、声调、数字和标点。

输入是 ``odp infer run`` 产生的逐框结果（每项至少包含 ``label`` 或 ``class_id`` 与 ``line``）。
解码器按盲文简写规则处理单声母成音节、零声母拼写、g/k/h 变读 j/q/x 以及声调符号；
数字符号后连续的同一行数字点位会输出为数字串；小写字母符号 (5,6) 只在词首/行首且
后接连续字母时识别，否则仍按分号处理。无法确认的标点或点位不会猜成确定文本，而是
以“未知符号”或标为可疑的初步结果输出。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from odplatform.braille.errors import BrailleDecodeError
from odplatform.braille.tables import (
    CAPITAL_SIGN,
    CLASS_LABELS,
    DECODABLE_PUNCTUATION_RULES,
    DIGITS,
    FINALS,
    INITIAL_CONTRACTIONS,
    INITIALS,
    LATIN_LETTERS,
    LOWERCASE_SIGN,
    NUMBER_SIGN,
    SILENT_MARKS,
    STATUS_TENTATIVE,
    TONE_MARKS,
    ZERO_INITIAL_SPELLING,
    Pattern,
    PunctuationRule,
    label_from_pattern,
    pattern_from_label,
    pattern_from_mask,
)

UNKNOWN_TEXT = "〔?〕"


@dataclass
class DecodedToken:
    """解码后的一个输出单位：音节、数字、标点、拉丁字母、未知符号或孤立声调。"""

    kind: str
    line: int
    cells: list[int]
    labels: list[str]
    text: str = ""
    pinyin: str | None = None
    tone: int | None = None
    suspicious: bool = False
    reasons: list[str] = field(default_factory=list)
    abbreviated: bool = False
    candidates: list[str] = field(default_factory=list)
    # 单声母简写 + 韵母组合可能还有另一种切分：例如 sh+i 既可读成 shi（诗），
    # 也可切成 shi（是）+ yi（一）。这里保存后一种切分的音节与声调，供中文
    # 分词阶段结合上下文判断，避免在解码阶段把“是一支”固定成“是支”。
    alt_splits: list[list[tuple[str, int | None]]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """转成可写入 JSON 的字典。"""
        data: dict[str, Any] = {
            "kind": self.kind,
            "line": self.line,
            "cells": list(self.cells),
            "labels": list(self.labels),
            "text": self.text,
            "suspicious": self.suspicious,
            "reasons": list(self.reasons),
        }
        if self.candidates:
            data["candidates"] = list(self.candidates)
        if self.alt_splits:
            data["alt_splits"] = [
                [{"pinyin": pinyin, "tone": tone} for pinyin, tone in split]
                for split in self.alt_splits
            ]
        if self.pinyin is not None:
            data["pinyin"] = self.pinyin
        if self.tone is not None:
            data["tone"] = self.tone
        if self.abbreviated:
            data["abbreviated"] = True
        return data


@dataclass
class DecodedLine:
    """按原图文本行分组后的解码结果。"""

    line: int
    tokens: list[DecodedToken] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """转成可写入 JSON 的字典。"""
        return {"line": self.line, "tokens": [token.to_dict() for token in self.tokens]}


@dataclass
class DecodeResult:
    """一封盲文页面的解码结果。"""

    lines: list[DecodedLine]
    tokens: list[DecodedToken]
    cells: int
    unknown_cells: int
    suspicious_tokens: int

    def to_dict(self) -> dict[str, Any]:
        """转成可写入 JSON 的字典。"""
        return {
            "schema": "odp.braille.decode.v1",
            "cells": self.cells,
            "unknown_cells": self.unknown_cells,
            "suspicious_tokens": self.suspicious_tokens,
            "lines": [line.to_dict() for line in self.lines],
        }


@dataclass(frozen=True)
class _Cell:
    index: int
    line: int
    label: str
    pattern: Pattern
    gap_before: bool = False


def _cells_from_detections(detections: Sequence[Mapping[str, Any]]) -> list[_Cell]:
    """校验检测记录并转成按输入顺序排列的盲符单元。"""
    cells: list[_Cell] = []
    for index, raw in enumerate(detections):
        if not isinstance(raw, Mapping):
            raise BrailleDecodeError(
                f"第 {index + 1} 个检测结果不是对象：{raw!r}",
                hint="请传入 odp infer run 生成的 detections.json 中的 detections 列表",
            )
        label = raw.get("label")
        if label is None:
            class_id = raw.get("class_id")
            if isinstance(class_id, bool) or not isinstance(class_id, int):
                raise BrailleDecodeError(
                    f"第 {index + 1} 个检测结果缺少盲符类别（label 或 class_id）",
                    hint="请检查推理结果 detections.json 是否完整",
                )
            if not 0 <= class_id <= 62:
                raise BrailleDecodeError(
                    f"第 {index + 1} 个检测结果的类别号 {class_id} 超出 0–62",
                    hint="盲符类别应为 b01–b63，请重新推理或检查模型卡",
                )
            label = CLASS_LABELS[class_id]
        try:
            pattern = pattern_from_label(str(label))
        except ValueError as exc:
            raise BrailleDecodeError(
                f"第 {index + 1} 个检测结果的盲符类别非法：{label!r}",
                hint="盲符类别应形如 b01–b63，请检查推理结果或模型卡",
            ) from exc
        line = raw.get("line", 1)
        if isinstance(line, bool) or not isinstance(line, int) or line < 1:
            raise BrailleDecodeError(
                f"第 {index + 1} 个检测结果的行号非法：{line!r}",
                hint="line 应为从 1 开始的正整数，请检查推理结果",
            )
        gap_before = raw.get("gap_before", False)
        cells.append(
            _Cell(
                index=index,
                line=line,
                label=label_from_pattern(pattern),
                pattern=pattern,
                gap_before=gap_before if isinstance(gap_before, bool) else False,
            )
        )
    return cells


_VALID_SYLLABLES: frozenset[str] | None = None


def _converter_spelling(pinyin: str) -> str:
    """把带 ü 的汉语拼音转成 Pinyin2Hanzi 词典使用的拼写（如 jue→jve）。"""
    text = pinyin.replace("ü", "v")
    if "ue" in text:
        text = text.replace("ue", "ve")
    return text


def _is_valid_syllable(pinyin: str) -> bool:
    """判断拼音是否为汉语中真实存在的音节；词典只在首次需要时加载。"""
    global _VALID_SYLLABLES
    if _VALID_SYLLABLES is None:
        from Pinyin2Hanzi import DefaultDagParams

        _VALID_SYLLABLES = frozenset(DefaultDagParams().char_dict)
    return _converter_spelling(pinyin) in _VALID_SYLLABLES


def _combine_syllable(initial: str, final: str) -> str:
    """按汉语拼音方案拼出声母与韵母；处理 g/k/h 变读与 ü 的省写。"""
    if final == "e/o":
        final = "o" if initial in {"b", "p", "m", "f"} else "e"
    if initial in {"g", "k", "h"} and (final.startswith("i") or final.startswith("ü")):
        initial = {"g": "j", "k": "q", "h": "x"}[initial]
    if final.startswith("ü") and (initial in {"j", "q", "x"} or initial not in {"n", "l"}):
        final = "u" + final[1:]
    # 汉语拼音方案中 uen 与声母相拼时省写为 un（如 l+uen→lun、s+uen→sun）。
    if final == "uen":
        final = "un"
    return initial + final


def _zero_initial_syllable(final: str) -> str:
    """拼写零声母音节（盲文省略声母时只写韵母）。"""
    if final == "e/o":
        return "e"
    return ZERO_INITIAL_SPELLING.get(final, final)


def _match_punctuation(cells: Sequence[_Cell], start: int) -> PunctuationRule | None:
    """从 start 起匹配可自动解析的标点规则；多格标点要求同格行且中间无间隔。"""
    first = cells[start]
    for rule in DECODABLE_PUNCTUATION_RULES:
        if rule.cells[0] != first.pattern or start + len(rule.cells) > len(cells):
            continue
        matched = True
        for offset, expected in enumerate(rule.cells):
            cell = cells[start + offset]
            if cell.pattern != expected:
                matched = False
                break
            if offset > 0 and (cell.line != first.line or cell.gap_before):
                matched = False
                break
        if matched:
            return rule
    return None


def decode_detections(detections: Sequence[Mapping[str, Any]]) -> DecodeResult:
    """把一张图的盲符检测结果按现行盲文规则解码。

    Args:
        detections: 按阅读顺序排列的检测记录，每项至少含 ``label``（b01–b63）
            或 ``class_id``（0–62），可选 ``line``（文本行号，默认 1）。

    Returns:
        含逐行 token、全局 token、盲符数和可疑数量的解码结果。

    Raises:
        BrailleDecodeError: 检测记录缺字段、类别或行号非法。
    """
    cells = _cells_from_detections(detections)
    tokens: list[DecodedToken] = []
    current: dict[str, Any] | None = None
    last_syllable: int | None = None
    paired_open: dict[str, bool] = {}

    def finalize_current(tone_override: int | None = None) -> None:
        """结束当前音节并追加到 tokens。"""
        nonlocal current, last_syllable
        if current is None:
            return
        tone = tone_override if tone_override is not None else current["tone"]
        initial = current["initial"]
        final = current["final"]
        abbreviated = False
        reasons: list[str] = []
        alt_splits: list[list[tuple[str, int | None]]] = []
        if initial is not None and final is not None:
            pinyin = _combine_syllable(initial, final)
            if initial in {"b", "d", "l", "sh"} and final is not None:
                contraction = INITIAL_CONTRACTIONS.get(initial)
                if contraction is not None:
                    zero_initial = _zero_initial_syllable(final)
                    if zero_initial:
                        alt_splits.append([(contraction, None), (zero_initial, tone)])
        elif final is not None:
            pinyin = _zero_initial_syllable(final)
        elif initial is not None:
            abbreviated = True
            contraction = INITIAL_CONTRACTIONS.get(initial)
            if contraction is None:
                pinyin = initial
                reasons.append(f"单独声母 {initial} 没有可核对的简写读音")
            else:
                pinyin = contraction
        else:
            current = None
            return
        token = DecodedToken(
            kind="syllable",
            line=current["line"],
            cells=current["cells"],
            labels=current["labels"],
            pinyin=pinyin,
            tone=tone,
            suspicious=bool(reasons),
            reasons=reasons,
            abbreviated=abbreviated,
            alt_splits=alt_splits,
        )
        tokens.append(token)
        last_syllable = len(tokens) - 1
        current = None

    def start_current(cell: _Cell, *, initial: str | None = None, final: str | None = None) -> None:
        """开始一个新音节。"""
        nonlocal current, last_syllable
        current = {
            "initial": initial,
            "final": final,
            "tone": None,
            "cells": [cell.index],
            "labels": [cell.label],
            "line": cell.line,
        }
        last_syllable = None

    def append_cell(cell: _Cell) -> None:
        """把当前盲符追加到正在拼写的音节。"""
        assert current is not None
        current["cells"].append(cell.index)
        current["labels"].append(cell.label)
        current["line"] = cell.line

    def attach_tone(cell: _Cell, tone: int) -> bool:
        """把声调附着到当前音节或最近一个未标调音节；失败返回 False。"""
        nonlocal last_syllable
        if current is not None and current["tone"] is None:
            current["tone"] = tone
            append_cell(cell)
            return True
        if current is None and last_syllable is not None and tokens[last_syllable].tone is None:
            tokens[last_syllable].tone = tone
            tokens[last_syllable].cells.append(cell.index)
            tokens[last_syllable].labels.append(cell.label)
            return True
        return False

    def at_word_start(cell: _Cell, cell_index: int) -> bool:
        """判断字母符号是否位于带间隔的词首、跨行行首或非音节标记之后。"""
        if cell.gap_before:
            return True
        if cell_index == 0:
            return True
        if cells[cell_index - 1].line != cell.line:
            return True
        if current is not None:
            return False
        return bool(tokens) and tokens[-1].kind in {
            "punctuation",
            "number",
            "letter",
            "unknown",
            "tone",
        }

    def collect_letter_cells(start: int, line: int) -> list[_Cell]:
        """收集同一行内紧接的连续拉丁字母格（遇到间隔或非字母格停止）。"""
        letter_cells: list[_Cell] = []
        cursor = start
        while (
            cursor < len(cells)
            and cells[cursor].line == line
            and not cells[cursor].gap_before
            and cells[cursor].pattern in LATIN_LETTERS
        ):
            letter_cells.append(cells[cursor])
            cursor += 1
        return letter_cells

    def append_letter_token(sign_index: int, *, uppercase: bool) -> int:
        """从字母符号后的连续字母格生成 letter token，返回下一个待处理下标。"""
        nonlocal last_syllable
        sign_cell = cells[sign_index]
        letter_cells = collect_letter_cells(sign_index + 1, sign_cell.line)
        cursor = sign_index + 1 + len(letter_cells)
        chars = [LATIN_LETTERS[item.pattern] for item in letter_cells]
        assert chars, "调用方应已确认字母符号后紧跟拉丁字母"
        if uppercase:
            chars[0] = chars[0].upper()
        token_cells = [sign_cell, *letter_cells]
        reasons = (
            []
            if uppercase
            else ["小写字母符号与分号 (5,6) 同码，按词首/行首字母串解析，尚未用更多样本核对"]
        )
        tokens.append(
            DecodedToken(
                kind="letter",
                line=sign_cell.line,
                cells=[item.index for item in token_cells],
                labels=[item.label for item in token_cells],
                text="".join(chars),
                suspicious=not uppercase,
                reasons=reasons,
            )
        )
        last_syllable = None
        return cursor

    index = 0
    while index < len(cells):
        cell = cells[index]
        pattern = cell.pattern

        # 跨行时先结束上一行尚未收束的音节，避免把下一行声母拼到上一行韵母上。
        if current is not None and current["line"] != cell.line:
            finalize_current()

        # 大写字母符号 (6,)：后接同一行、无间隔的拉丁字母时输出大写首字母的字母串。
        if (
            pattern == CAPITAL_SIGN
            and index + 1 < len(cells)
            and cells[index + 1].line == cell.line
            and not cells[index + 1].gap_before
            and cells[index + 1].pattern in LATIN_LETTERS
        ):
            finalize_current()
            index = append_letter_token(index, uppercase=True)
            continue

        # 小写字母符号 (5,6) 与分号同码：只在带间隔的词首、行首或非音节标记
        # 之后且后接连续字母时识别，其他位置仍按分号处理，避免把“；我们”
        # 一类中文语流误读成字母。
        # 在标点、数字等之后且没有间隔时，如果后续字母恰好构成一个拼音音节，
        # 同样优先按分号加汉字音节解析。
        lowercase_letters = (
            collect_letter_cells(index + 1, cell.line)
            if pattern == LOWERCASE_SIGN and index + 1 < len(cells)
            else []
        )
        if (
            lowercase_letters
            and at_word_start(cell, index)
            and (
                cell.gap_before
                or not _is_valid_syllable(
                    "".join(LATIN_LETTERS[item.pattern] for item in lowercase_letters)
                )
            )
        ):
            finalize_current()
            index = append_letter_token(index, uppercase=False)
            continue

        # 标点：按格数从多到少匹配；成对标点按出现顺序交替输出前后符号。
        rule = _match_punctuation(cells, index)
        if rule is not None:
            finalize_current()
            if rule.pair is not None:
                opened = paired_open.get(rule.name, False)
                paired_open[rule.name] = not opened
                text = rule.pair[1] if opened else rule.pair[0]
            else:
                text = rule.text
            tentative = rule.status == STATUS_TENTATIVE
            punctuation_cells = [cells[index + offset] for offset in range(len(rule.cells))]
            tokens.append(
                DecodedToken(
                    kind="punctuation",
                    line=cell.line,
                    cells=[item.index for item in punctuation_cells],
                    labels=[item.label for item in punctuation_cells],
                    text=text,
                    suspicious=tentative,
                    reasons=(
                        [rule.tentative_reason or "标点为初步映射，尚未用更多样本核对"]
                        if tentative
                        else []
                    ),
                )
            )
            last_syllable = None
            index += len(rule.cells)
            continue

        # 数字：数字符号后紧跟同一行数字点位时进入数字模式，遇到非数字点位退出。
        # 例外：当前是未标调的单声母且数字符位置正好可作韵母 eng 时，让位给音节
        # （例如 b + 数字符 + (1,) 仍按 beng1 解析，不吞成字母 b 加数字）。
        if (
            pattern == NUMBER_SIGN
            and index + 1 < len(cells)
            and cells[index + 1].line == cell.line
            and cells[index + 1].pattern in DIGITS
        ):
            protect_syllable = (
                current is not None
                and current["initial"] is not None
                and current["final"] is None
                and current["tone"] is None
                and not cell.gap_before
                and _is_valid_syllable(_combine_syllable(current["initial"], FINALS[pattern]))
            )
            if not protect_syllable:
                finalize_current()
                digits: list[str] = []
                digit_cells = [cell.index]
                digit_labels = [cell.label]
                cursor = index + 1
                last_line = cell.line
                while (
                    cursor < len(cells)
                    and cells[cursor].line == cell.line
                    and cells[cursor].pattern in DIGITS
                ):
                    digits.append(DIGITS[cells[cursor].pattern])
                    digit_cells.append(cells[cursor].index)
                    digit_labels.append(cells[cursor].label)
                    last_line = cells[cursor].line
                    cursor += 1
                tokens.append(
                    DecodedToken(
                        kind="number",
                        line=last_line,
                        cells=digit_cells,
                        labels=digit_labels,
                        text="".join(digits),
                    )
                )
                last_syllable = None
                index = cursor
                continue

        # 声调符号：四类声调点位不会与韵母点位重合（a 是 (3,5)），因此总是按声调处理。
        if pattern in TONE_MARKS:
            tone = TONE_MARKS[pattern]
            if attach_tone(cell, tone):
                index += 1
                continue
            finalize_current()
            tokens.append(
                DecodedToken(
                    kind="tone",
                    line=cell.line,
                    cells=[cell.index],
                    labels=[cell.label],
                    tone=tone,
                    suspicious=True,
                    reasons=["声调符号前没有可附着的音节"],
                )
            )
            last_syllable = None
            index += 1
            continue

        # 未能确认语义的分隔/格式标记：跳过且不打断当前音节。
        if pattern in SILENT_MARKS:
            index += 1
            continue

        # 声母与韵母点位可能重合（如 (2,3,4) 既是声母 s 也是韵母 ou）。
        # 当前已有声母且缺韵母时，优先把它当作韵母补齐音节；但如果该格前有明显
        # 间隔（说明是独立的零声母音节，如 sh 是 + i 一），或组合不是合法音节
        # （如 s 嘶 + ia 哑），就先把声母按简写收束，再开始新的韵母。
        if (
            pattern in FINALS
            and current is not None
            and current["initial"] is not None
            and current["final"] is None
        ):
            combined = _combine_syllable(current["initial"], FINALS[pattern])
            if not cell.gap_before and current["tone"] is None and _is_valid_syllable(combined):
                current["final"] = FINALS[pattern]
                append_cell(cell)
                index += 1
                continue
            finalize_current()
            start_current(cell, final=FINALS[pattern])
            index += 1
            continue

        if pattern in INITIALS:
            finalize_current()
            start_current(cell, initial=INITIALS[pattern])
            index += 1
            continue

        if pattern in FINALS:
            if current is None:
                start_current(cell, final=FINALS[pattern])
            else:
                finalize_current()
                start_current(cell, final=FINALS[pattern])
            index += 1
            continue

        # 未覆盖的点位模式：不猜测，输出未知占位并标为可疑。
        finalize_current()
        tokens.append(
            DecodedToken(
                kind="unknown",
                line=cell.line,
                cells=[cell.index],
                labels=[cell.label],
                text=UNKNOWN_TEXT,
                suspicious=True,
                reasons=[f"点位模式 {list(pattern)} 尚无可核对的现行盲文规则"],
            )
        )
        last_syllable = None
        index += 1

    finalize_current()

    lines: list[DecodedLine] = []
    for token in tokens:
        if not lines or lines[-1].line != token.line:
            lines.append(DecodedLine(line=token.line))
        lines[-1].tokens.append(token)

    unknown_cells = sum(1 for token in tokens if token.kind == "unknown")
    return DecodeResult(
        lines=lines,
        tokens=tokens,
        cells=len(cells),
        unknown_cells=unknown_cells,
        suspicious_tokens=sum(1 for token in tokens if token.suspicious),
    )


def patterns_from_masks(masks: Sequence[int]) -> list[Pattern]:
    """辅助函数：把点位掩码序列转成点位组合序列。"""
    return [pattern_from_mask(mask) for mask in masks]
