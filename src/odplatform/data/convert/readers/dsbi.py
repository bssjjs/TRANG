"""DSBI 读取器：正反面页面图与 txt 标注读成统一表示。

DSBI 的每页正面（``+recto``）、反面（``+verso``）各有一张图和一份 txt。txt 的前三行依次是
倾斜角、竖线位置、横线位置，之后每行是一个盲符：行号、列号、六个点位（点 1 到点 6，1 凸起、0 平）。
行号、列号从 1 起算；第 ``r`` 行第 ``c`` 列的盲符框由网格线算出：
``x1=v[2c-2]``、``x2=v[2c-1]``、``y1=h[3r-3]``、``y2=h[3r-1]``（v、h 从 0 起算下标）。

六个点位全为 0 的行是空格，不产生目标；盲符类别用统一的 ``b01``–``b63``。
整页图（没有 ``+recto``/``+verso`` 的图）与 ``M+7-盲文.txt`` 这类其他 txt 不是本数据集的标注，
扫描时跳过；每个保留样本的来源页、面、倾斜角和原始标注写进追溯信息。
"""

from __future__ import annotations

import logging
import math
from dataclasses import replace
from pathlib import Path, PurePosixPath
from typing import Any

from odplatform.data.convert.registry import READERS
from odplatform.data.convert.scan import Scan, check_format, pair, scan, source_data
from odplatform.data.core.braille import class_name, mask_from_dots
from odplatform.data.core.errors import AnnotationError
from odplatform.data.core.image import read_image_info
from odplatform.data.core.model import Box, Obj, Sample, SourceData

logger = logging.getLogger(__name__)


@READERS.register("dsbi", description="DSBI：每页正反面一张图、一个 txt（倾斜角、网格线与六点位）")
def read_dsbi(src: Path, *, missing_label: str = "unlabeled") -> SourceData:
    """读取 DSBI 目录，返回统一表示的样本。

    Args:
        src: 原始数据目录。
        missing_label: 侧面图缺少 txt 时的标注状态。

    Returns:
        样本与来源追溯信息；追溯信息包含书/文件夹名、页码、面（recto/verso）、倾斜角、网格与框数。

    Raises:
        AnnotationError: 没有侧面图、标注与图片对不上、两份标注争一张图，或者 txt 内容不合法。
    """
    found = scan(src)
    side_images = {
        sample_id: path
        for sample_id, path in found.images.items()
        if _side_of(PurePosixPath(sample_id).stem) is not None
    }
    if not side_images:
        raise AnnotationError(
            f"{src} 下没有找到 DSBI 的侧面图（文件名应以 +recto.jpg 或 +verso.jpg 结尾）",
            hint="DSBI 的标注在正反面图上；把 DSBI 的 data 目录整个放进 data/raw/dsbi/ 后再读",
        )
    side = Scan(src=found.src, images=side_images, others=found.others)
    candidates = [
        path
        for path in found.others
        if path.suffix.lower() == ".txt" and _side_of(path.stem) is not None
    ]
    matched, orphans = pair(side, candidates)
    if not matched:
        # 没有任何侧面 txt 配对成功时，要让“目录里其实是别的标注”显式报错，而不是悄悄全未标注
        all_txt = [path for path in found.others if path.suffix.lower() == ".txt"]
        check_format(side, "dsbi", matched, all_txt)
    if orphans:
        shown = "、".join(side.where(path) for path in orphans[:5])
        logger.warning("有 %d 个 DSBI 标注没找到对应图片：%s", len(orphans), shown)

    samples: list[Sample] = []
    provenance: dict[str, dict[str, Any]] = {}
    for sample_id, path in side_images.items():
        parsed = _side_of(PurePosixPath(sample_id).stem)
        if parsed is None:  # 上面的筛选已经保证不会发生，留作防御
            continue
        page, face = parsed
        info = read_image_info(path)
        parent = PurePosixPath(sample_id).parent
        base: dict[str, Any] = {
            "book": parent.name,
            "page": page,
            "side": face,
            "image": side.where(path),
        }
        label_path = matched.get(sample_id)
        if label_path is None:
            samples.append(Sample(sample_id, info.width, info.height, missing_label))
            provenance[sample_id] = {**base, **_missing_meta()}
            continue
        where = side.where(label_path)
        objects, meta = _parse_annotation(side.read_text(label_path), where)
        status = "labeled" if objects else "no_objects"
        samples.append(Sample(sample_id, info.width, info.height, status, objects))
        provenance[sample_id] = {**base, "annotation": where, **meta}
    return replace(source_data(side, samples), provenance=provenance)


def _side_of(stem: str) -> tuple[str, str] | None:
    """从文件名去掉扩展名的部分拆出页码和面；不是 DSBI 侧面图时返回 None。

    例如 ``M+1+recto`` → (``M+1``, ``recto``)。页码本身可以带加号，所以从最后一个加号拆。
    """
    page, separator, face = stem.rpartition("+")
    if not separator or not page or face.lower() not in ("recto", "verso"):
        return None
    return page, face.lower()


def _missing_meta() -> dict[str, Any]:
    """缺少标注 txt 时的追溯字段。"""
    return {
        "annotation": None,
        "annotation_state": "missing",
        "skew_angle_deg": None,
        "grid_rows": 0,
        "grid_cols": 0,
        "raw_cells": 0,
        "skipped_empty_masks": 0,
        "objects": 0,
    }


def _parse_annotation(text: str, where: str) -> tuple[tuple[Obj, ...], dict[str, Any]]:
    """解析一份 DSBI txt，返回目标和追溯字段。

    Raises:
        AnnotationError: 行数、数字、网格或点位格式不对；错误信息带文件名和行号。
    """
    lines = [
        (number, raw.strip()) for number, raw in enumerate(text.splitlines(), 1) if raw.strip()
    ]
    if not lines:
        return (), {
            "annotation_state": "empty",
            "skew_angle_deg": None,
            "grid_rows": 0,
            "grid_cols": 0,
            "raw_cells": 0,
            "skipped_empty_masks": 0,
            "objects": 0,
        }
    if len(lines) < 3:
        raise AnnotationError(
            f"{where}：DSBI 标注至少要有三行（倾斜角、竖线位置、横线位置），实际只有 {len(lines)} 行",
            hint="检查文件是不是被截断了；空标注请保留一个空文件。",
        )
    angle = _number(lines[0], where, "倾斜角")
    vertical = _numbers(lines[1], where, "竖线位置")
    horizontal = _numbers(lines[2], where, "横线位置")
    if len(vertical) < 2 or len(vertical) % 2:
        raise AnnotationError(
            f"{where} 第 {lines[1][0]} 行：竖线位置应为偶数个（每列一左一右两个数），"
            f"实际有 {len(vertical)} 个",
            hint="检查 DSBI 标注是否损坏，或者这个 txt 是不是 DSBI 的标注格式。",
        )
    if len(horizontal) < 3 or len(horizontal) % 3:
        raise AnnotationError(
            f"{where} 第 {lines[2][0]} 行：横线位置应为 3 的倍数（每行上、中、下三条线），"
            f"实际有 {len(horizontal)} 个",
            hint="检查 DSBI 标注是否损坏，或者这个 txt 是不是 DSBI 的标注格式。",
        )
    for index in range(0, len(vertical), 2):
        if not vertical[index] < vertical[index + 1]:
            raise AnnotationError(
                f"{where} 第 {lines[1][0]} 行：第 {index // 2 + 1} 列的左右边界应严格递增，"
                f"实际是 {vertical[index]}、{vertical[index + 1]}",
                hint="检查这行竖线位置是不是写反了。",
            )
    for index in range(0, len(horizontal), 3):
        if not horizontal[index] < horizontal[index + 1] < horizontal[index + 2]:
            raise AnnotationError(
                f"{where} 第 {lines[2][0]} 行：第 {index // 3 + 1} 行的上、中、下三条横线应严格递增，"
                f"实际是 {horizontal[index]}、{horizontal[index + 1]}、{horizontal[index + 2]}",
                hint="检查这行横线位置是不是写反了。",
            )

    rows = len(horizontal) // 3
    cols = len(vertical) // 2
    objects: list[Obj] = []
    skipped = 0
    for line_number, line in lines[3:]:
        tokens = line.split()
        if len(tokens) != 8:
            raise AnnotationError(
                f"{where} 第 {line_number} 行：盲符行应有 8 个数（行号、列号、六个点位），"
                f"实际有 {len(tokens)} 个",
                hint="每行写法例如：4 9 1 1 0 1 1 0。",
            )
        try:
            values = [int(token) for token in tokens]
        except ValueError:
            raise AnnotationError(
                f"{where} 第 {line_number} 行：盲符行的 8 个数都应为整数，实际是 {line!r}",
                hint="每行写法例如：4 9 1 1 0 1 1 0。",
            ) from None
        row, col = values[0], values[1]
        if not (1 <= row <= rows and 1 <= col <= cols):
            raise AnnotationError(
                f"{where} 第 {line_number} 行：行号 {row}、列号 {col} 超出网格",
                hint=f"这份标注的网格有 {rows} 行、{cols} 列，行号列号从 1 起算。",
            )
        bits = values[2:]
        if any(bit not in (0, 1) for bit in bits):
            raise AnnotationError(
                f"{where} 第 {line_number} 行：六个点位只能是 0 或 1，实际是 {bits}",
                hint="0 表示该点平，1 表示该点凸起。",
            )
        if not any(bits):
            skipped += 1
            continue
        x1 = vertical[2 * (col - 1)]
        x2 = vertical[2 * (col - 1) + 1]
        y1 = horizontal[3 * (row - 1)]
        y2 = horizontal[3 * (row - 1) + 2]
        objects.append(Obj(class_name(mask_from_dots(bits)), Box(x1, y1, x2, y2)))
    raw_cells = len(lines) - 3
    return tuple(objects), {
        "annotation_state": "labeled" if objects else "no_objects",
        "skew_angle_deg": angle,
        "grid_rows": rows,
        "grid_cols": cols,
        "raw_cells": raw_cells,
        "skipped_empty_masks": skipped,
        "objects": len(objects),
    }


def _number(item: tuple[int, str], where: str, label: str) -> float:
    """解析一个有限数字；失败时报带行号的 AnnotationError。"""
    line_number, token = item
    try:
        value = float(token)
    except ValueError:
        raise AnnotationError(
            f"{where} 第 {line_number} 行：{label}应为数字，实际是 {token!r}",
            hint="检查 DSBI 标注格式；数字可以用小数点。",
        ) from None
    if not math.isfinite(value):
        raise AnnotationError(
            f"{where} 第 {line_number} 行：{label}必须是有限数字，实际是 {token!r}",
            hint="检查 DSBI 标注格式；不要写 nan 或 inf。",
        )
    return value


def _numbers(item: tuple[int, str], where: str, label: str) -> list[float]:
    """解析一行里的若干有限数字；失败时报带行号的 AnnotationError。"""
    line_number, text = item
    values: list[float] = []
    for token in text.split():
        try:
            value = float(token)
        except ValueError:
            raise AnnotationError(
                f"{where} 第 {line_number} 行：{label}应为数字，实际是 {token!r}",
                hint="检查 DSBI 标注格式；数字可以用小数点。",
            ) from None
        if not math.isfinite(value):
            raise AnnotationError(
                f"{where} 第 {line_number} 行：{label}必须是有限数字，实际是 {token!r}",
                hint="检查 DSBI 标注格式；不要写 nan 或 inf。",
            )
        values.append(value)
    return values
