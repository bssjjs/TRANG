"""Angelina 读取器：俄文盲文数据集（CSV 归一化标注与 LabelMe JSON 标注）读成统一表示。

每个样本是一张 ``.jpg``，通常同时有同名 ``.csv`` 和 ``.json``：

- CSV 每行 ``left;top;right;bottom;label``，前四个数是相对图片宽高的比例，label 是 1–63 的点位模式；
- JSON 是 LabelMe 格式，坐标是绝对像素，label 是人工标签（俄文/英文字母、符号，或 ``~点号串``）。
  原始 JSON 用 cp1251 编码，这里兼容 UTF-8 与 cp1251。

两个文件都在时以 CSV 为准（官方导出的归一化版本），只有 JSON 时读 JSON；类别统一换成 ``b01``–``b63``。
图像坐标按显示方向理解（CSV 按显示方向宽高换算，JSON 按声明的图片尺寸做 EXIF 方向校正）。
"""

from __future__ import annotations

import csv
import io
import json
import logging
import math
from dataclasses import replace
from pathlib import Path, PurePosixPath
from typing import Any

from odplatform.data.convert.registry import READERS
from odplatform.data.convert.scan import Scan, check_format, pair, scan, source_data
from odplatform.data.core.braille import class_name
from odplatform.data.core.errors import AnnotationError
from odplatform.data.core.image import ImageInfo, align_to_display, read_image_info
from odplatform.data.core.model import Box, Obj, Sample, SourceData

logger = logging.getLogger(__name__)

# 以下六张表与 AngelinaDataset/src/letters.py 一致。键是点号串（如 "124" 表示点 1、2、4），值是标签字符。
_SYMBOLS: dict[str, str] = {
    "256": ".",
    "2": ",",
    "25": ":",
    "26": "?",
    "23": ";",
    "235": "!",
    "2356": "()",
    "126": "(",
    "345": ")",
    "36": "-",
    "34": "/",
    "3456": "##",
    "123456": "XX",
}
_RUSSIAN: dict[str, str] = {
    "1": "а",
    "12": "б",
    "2456": "в",
    "1245": "г",
    "145": "д",
    "15": "е",
    "16": "ё",
    "245": "ж",
    "1356": "з",
    "24": "и",
    "12346": "й",
    "13": "к",
    "123": "л",
    "134": "м",
    "1345": "н",
    "135": "о",
    "1234": "п",
    "1235": "р",
    "234": "с",
    "2345": "т",
    "136": "у",
    "124": "ф",
    "125": "х",
    "14": "ц",
    "12345": "ч",
    "156": "ш",
    "1346": "щ",
    "12356": "ъ",
    "2346": "ы",
    "23456": "ь",
    "246": "э",
    "1256": "ю",
    "1246": "я",
    "45": "CC",
    "236": "«",
    "356": "»",
    "4": "'",
    "456": "|",
    "346": "§",
}
_ENGLISH: dict[str, str] = {
    "1": "a",
    "12": "b",
    "14": "c",
    "145": "d",
    "15": "e",
    "124": "f",
    "1245": "g",
    "125": "h",
    "24": "i",
    "245": "j",
    "13": "k",
    "123": "l",
    "134": "m",
    "1345": "n",
    "135": "o",
    "1234": "p",
    "12345": "q",
    "1235": "r",
    "234": "s",
    "2345": "t",
    "136": "u",
    "1236": "v",
    "2456": "w",
    "1346": "x",
    "13456": "y",
    "1356": "z",
    "3": "'",
    "236": "«",
    "356": "»",
}
_DIGITS: dict[str, str] = {
    "1": "1",
    "12": "2",
    "14": "3",
    "145": "4",
    "15": "5",
    "124": "6",
    "1245": "7",
    "125": "8",
    "24": "9",
    "245": "0",
}
_DENOMINATORS: dict[str, str] = {
    "2": "/1",
    "23": "/2",
    "25": "/3",
    "256": "/4",
    "26": "/5",
    "235": "/6",
    "2356": "/7",
    "236": "/8",
    "35": "/9",
    "356": "/0",
}
# 与上游 math_RU 字面量一致：'246' 与 '135' 各出现两次，后一个键值生效。
_MATH: dict[str, str] = {
    "2": ",",
    "3": "..",
    "235": "+",
    "36": "-",
    "236": "*",
    "256": "::",
    "246": "{",
    "135": "}",
    "2356": "=",
    "126": "(",
    "345": ")",
    "12356": "[",
    "23456": "]",
    "456": "|",
    "6": "en",
    "46": "EN",
}
_SYNONYMS: dict[str, str] = {
    "xx": "XX",
    "хх": "XX",
    "cc": "CC",
    "сс": "CC",
    "<<": "«",
    ">>": "»",
    "((": "()",
    "))": "()",
    "№": "н",
    "&&": "§",
}
_TABLES: tuple[dict[str, str], ...] = (
    _SYMBOLS,
    _RUSSIAN,
    _ENGLISH,
    _DIGITS,
    _DENOMINATORS,
    _MATH,
)


def _build_reverse() -> dict[str, frozenset[str]]:
    """标签字符 → 所有可能的点号串；同一字符有多个点号串时留给调用处报歧义。"""
    reverse: dict[str, set[str]] = {}
    for table in _TABLES:
        for pattern, symbol in table.items():
            reverse.setdefault(symbol, set()).add(pattern)
    return {symbol: frozenset(patterns) for symbol, patterns in reverse.items()}


_REVERSE_LABELS = _build_reverse()


def human_label_to_mask(label: str) -> int:
    """把 Angelina 人工标签换成 1–63 的点位模式。

    支持 ``~点号串``（如 ``~124``）、``b01``–``b63``，以及上游 ``letters.py`` 里的俄文/英文/符号标签
    和 ``label_tools.py`` 里的同义写法（如 ``cc``、``<<``、``&&``）。

    Raises:
        ValueError: 标签为空、无法识别、有多个含义，或者点号不在 1–6 之内。
    """
    text = label.strip().lower()
    if not text:
        raise ValueError("类别标签为空")
    if text.startswith("~"):
        digits = text[1:]
        if digits.endswith("~"):
            digits = digits[:-1]
        return _dots_to_mask(digits, label)
    if len(text) == 3 and text[0] == "b" and text[1:].isascii() and text[1:].isdigit():
        mask = int(text[1:])
        if 1 <= mask <= 63:
            return mask
        raise ValueError(f"类别标签 {label!r} 不在 b01–b63 之内")
    text = _SYNONYMS.get(text, text)
    patterns = _REVERSE_LABELS.get(text)
    if not patterns:
        raise ValueError(f"无法识别的类别标签 {label!r}")
    if len(patterns) > 1:
        listing = "、".join(sorted(patterns))
        raise ValueError(f"类别标签 {label!r} 有多个含义（点号串 {listing}），无法唯一确定盲符")
    return _dots_to_mask(next(iter(patterns)), label)


def _dots_to_mask(digits: str, original: str) -> int:
    """把点号串（如 ``124``）换成点位模式；点号从 1 起算。"""
    if not digits:
        raise ValueError(f"类别标签 {original!r} 的点号串为空")
    mask = 0
    for digit in digits:
        if digit not in "123456":
            raise ValueError(f"类别标签 {original!r} 的点号只能是 1–6，实际含 {digit!r}")
        mask |= 1 << (int(digit) - 1)
    return mask


@READERS.register(
    "angelina", description="Angelina 俄文盲文数据集（CSV 归一化标注 / LabelMe JSON）"
)
def read_angelina(src: Path, *, missing_label: str = "unlabeled") -> SourceData:
    """读取 Angelina 目录，返回统一表示的样本。

    Args:
        src: 原始数据目录。
        missing_label: 图片缺少 CSV 和 JSON 时的标注状态。

    Returns:
        样本与来源追溯信息；追溯信息包含所属组（books/handwritten 等）、实际采用的标注文件与格式。

    Raises:
        AnnotationError: 标注与图片对不上、两份同类标注争一张图，或者 CSV/JSON 内容不合法。
    """
    found = scan(src)
    csv_files = [path for path in found.others if path.suffix.lower() == ".csv"]
    json_files = [path for path in found.others if path.suffix.lower() == ".json"]
    matched_csv, orphans_csv = pair(found, csv_files)
    matched_json, orphans_json = pair(found, json_files)
    if not matched_csv and not matched_json:
        check_format(found, "angelina", {}, [*orphans_csv, *orphans_json])
    orphans = [*orphans_csv, *orphans_json]
    if orphans:
        shown = "、".join(found.where(path) for path in orphans[:5])
        logger.warning("有 %d 个标注没找到对应图片：%s", len(orphans), shown)

    samples: list[Sample] = []
    provenance: dict[str, dict[str, Any]] = {}
    for sample_id, path in found.images.items():
        info = read_image_info(path)
        parts = PurePosixPath(sample_id).parts
        group = parts[0] if len(parts) > 1 else ""
        base: dict[str, Any] = {"group": group, "image": found.where(path)}
        csv_path = matched_csv.get(sample_id)
        json_path = matched_json.get(sample_id)
        if csv_path is not None:
            where = found.where(csv_path)
            objects, raw_objects = _objects_from_csv(found.read_text(csv_path), info, where)
            annotation_format = "csv"
            annotation_path: str | None = where
        elif json_path is not None:
            where = found.where(json_path)
            objects, raw_objects = _objects_from_json(
                _read_angelina_json(found, json_path), info, where
            )
            annotation_format = "json"
            annotation_path = where
        else:
            samples.append(Sample(sample_id, info.width, info.height, missing_label))
            provenance[sample_id] = {
                **base,
                "annotation": None,
                "annotation_format": None,
                "annotation_state": "missing",
                "raw_objects": 0,
                "objects": 0,
            }
            continue
        status = "labeled" if objects else "no_objects"
        samples.append(Sample(sample_id, info.width, info.height, status, objects))
        provenance[sample_id] = {
            **base,
            "annotation": annotation_path,
            "annotation_format": annotation_format,
            "annotation_state": status,
            "raw_objects": raw_objects,
            "objects": len(objects),
        }
    return replace(source_data(found, samples), provenance=provenance)


def _objects_from_csv(text: str, info: ImageInfo, where: str) -> tuple[tuple[Obj, ...], int]:
    """解析 Angelina CSV；返回（目标元组，有效数据行数）。

    Raises:
        AnnotationError: 列数、数字、归一化范围或类别编号不合法；提示带文件名和行号。
    """
    objects: list[Obj] = []
    raw_objects = 0
    for row_number, row in enumerate(csv.reader(io.StringIO(text), delimiter=";"), 1):
        if not row or not any(cell.strip() for cell in row):
            continue
        raw_objects += 1
        if len(row) != 5:
            raise AnnotationError(
                f"{where} 第 {row_number} 行：CSV 应有 5 列（left;top;right;bottom;label），"
                f"实际有 {len(row)} 列",
                hint="每行写法例如：0.123;0.456;0.234;0.567;27。",
            )
        try:
            left, top, right, bottom = (float(cell) for cell in row[:4])
            mask = int(row[4].strip())
        except ValueError:
            raise AnnotationError(
                f"{where} 第 {row_number} 行：前四列应为小数、最后一列应为整数类别，实际是 {row!r}",
                hint="每行写法例如：0.123;0.456;0.234;0.567;27。",
            ) from None
        if not all(math.isfinite(value) for value in (left, top, right, bottom)):
            raise AnnotationError(
                f"{where} 第 {row_number} 行：坐标必须是有限数字，实际是 {row[:4]}",
                hint="检查标注是不是损坏了；不要写 nan 或 inf。",
            )
        if not (0 <= left < right <= 1 and 0 <= top < bottom <= 1):
            raise AnnotationError(
                f"{where} 第 {row_number} 行：归一化坐标应满足 0≤left<right≤1、0≤top<bottom≤1，"
                f"实际是 left={left}、top={top}、right={right}、bottom={bottom}",
                hint="CSV 前四列是相对图片宽高的比例，不是像素；检查这一行。",
            )
        if not 1 <= mask <= 63:
            raise AnnotationError(
                f"{where} 第 {row_number} 行：盲符类别编号应在 1–63 之内，实际是 {mask}",
                hint="0 是空盲符，不应出现在标注里；检查标注是不是写成了点位模式。",
            )
        objects.append(
            Obj(
                class_name(mask),
                Box(left * info.width, top * info.height, right * info.width, bottom * info.height),
            )
        )
    return tuple(objects), raw_objects


def _read_angelina_json(found: Scan, path: Path) -> Any:
    """读取 Angelina 的 LabelMe JSON：兼容 UTF-8 与原始数据使用的 cp1251。

    Raises:
        AnnotationError: 编码不对或 JSON 格式错误。
    """
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = raw.decode("cp1251")
        except UnicodeDecodeError:
            raise AnnotationError(
                f"{found.where(path)} 不是 UTF-8 或 cp1251 编码",
                hint="用文本编辑器打开，另存为 UTF-8 后再试",
            ) from None
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise AnnotationError(
            f"{found.where(path)} 第 {exc.lineno} 行：JSON 格式错误（{exc.msg}）",
            hint="重新导出这个文件，或者用文本编辑器打开检查",
        ) from None


def _objects_from_json(data: Any, info: ImageInfo, where: str) -> tuple[tuple[Obj, ...], int]:
    """解析 Angelina 的 LabelMe JSON；只接受矩形（上游数据全部是 rectangle）。

    Raises:
        AnnotationError: 不是 LabelMe JSON、形状不支持、点或类别不合法、声明尺寸对不上。
    """
    if not isinstance(data, dict) or not isinstance(data.get("shapes"), list):
        raise AnnotationError(
            f"{where}：不是 LabelMe 标注（缺少 shapes 列表）",
            hint="检查 source.format 是否写错；Angelina 的 JSON 应包含 shapes。",
        )
    declared = _declared_size(data, where)
    shapes = data["shapes"]
    objects: list[Obj] = []
    for index, shape in enumerate(shapes, 1):
        if not isinstance(shape, dict):
            raise AnnotationError(
                f"{where} 第 {index} 个标注不是对象", hint="重新导出这个 JSON 文件。"
            )
        label = shape.get("label")
        if not isinstance(label, str) or not label.strip():
            raise AnnotationError(
                f"{where} 第 {index} 个标注缺少类别名", hint="检查这个标注的 label 字段。"
            )
        try:
            mask = human_label_to_mask(label)
        except ValueError as exc:
            raise AnnotationError(
                f"{where} 第 {index} 个标注：{exc}",
                hint="类别标签应为 ~点号串、b01–b63，或 Angelina 支持的俄文/英文/符号标签。",
            ) from None
        kind = shape.get("shape_type", "rectangle")
        points = shape.get("points")
        if kind != "rectangle" or not isinstance(points, list) or len(points) != 2:
            raise AnnotationError(
                f"{where} 第 {index} 个标注：Angelina 的 JSON 只支持两个点的 rectangle，"
                f"实际是 {kind!r}",
                hint="检查这个形状的 shape_type 和 points；非矩形标注请改用 CSV 或修正 JSON。",
            )
        try:
            (ax, ay), (bx, by) = points
            xs = (float(ax), float(bx))
            ys = (float(ay), float(by))
        except (TypeError, ValueError):
            raise AnnotationError(
                f"{where} 第 {index} 个标注：矩形的两个点都应为数字，实际是 {points!r}",
                hint="检查这个标注的 points。",
            ) from None
        if not all(math.isfinite(value) for value in (*xs, *ys)):
            raise AnnotationError(
                f"{where} 第 {index} 个标注：坐标必须是有限数字，实际是 {points!r}",
                hint="不要写 nan 或 inf。",
            )
        objects.append(Obj(class_name(mask), Box(min(xs), min(ys), max(xs), max(ys))))
    aligned = align_to_display(tuple(objects), declared, info, where)
    return aligned, len(shapes)


def _declared_size(data: dict[str, Any], where: str) -> tuple[int, int] | None:
    """读取 LabelMe JSON 声明的图片尺寸；没有声明时返回 None。"""
    width = data.get("imageWidth")
    height = data.get("imageHeight")
    if width is None and height is None:
        return None
    if (
        isinstance(width, bool)
        or isinstance(height, bool)
        or not isinstance(width, (int, float))
        or not isinstance(height, (int, float))
        or width <= 0
        or height <= 0
    ):
        raise AnnotationError(
            f"{where}：imageWidth/imageHeight 应为正数，实际是 {width!r}×{height!r}",
            hint="检查标注声明的图片尺寸，或者删掉这两个字段。",
        )
    return (int(width), int(height))
