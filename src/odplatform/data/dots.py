"""派生盲文凸点数据集：把 DSBI 的盲符格标注转换成单类凸点检测标注。

DSBI 原始标注只给出每个盲符格（b01–b63）和六点位是否凸起，本项目按统一几何把
每个凸点还原为独立的 ``dot`` 框，生成可直接用于 YOLO 训练的派生数据集；同时保留
每个格子的六点位真值供网格拟合、漏点检查与盲符识别准确率评估使用。模块还提供：

- 数据集自检（格内凸点数、自拍标注漏点、YOLO 标签、按页划分与镜像背面干扰统计）；
- 模拟手机拍摄鲁棒性测试集（透视、旋转、模糊、噪声、光照变化与 JPEG 压缩）；
- 自拍图片导入、凸点位置标注校验与按页转换为 YOLO 数据集。
"""

from __future__ import annotations

import hashlib
import math
import re
import shutil
import tempfile
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from odplatform.common.errors import FileFormatError, OdpError
from odplatform.common.fileio import (
    atomic_write_bytes,
    atomic_write_text,
    link_or_copy,
    read_json,
    read_jsonl,
    replace_dir,
    write_json,
    write_jsonl,
    write_yaml,
)
from odplatform.common.naming import check_name
from odplatform.common.paths import get_workspace, processed_dir
from odplatform.data.core.model import Box, Obj, Sample

DOT_CLASSES: tuple[str, ...] = ("dot",)
"""派生凸点数据集的类别表：单类别，0 号类别为 dot。"""

# 凸点中心相对盲符格框的几何比例（由 DSBI 训练页实测统计得到）：左右两列与上中下三行。
DOT_COL_X: tuple[float, float] = (0.02, 0.96)
DOT_ROW_Y: tuple[float, float, float] = (-0.035, 0.45, 0.955)
DOT_HALF_RATIO: float = 0.24
"""凸点框半边长相对盲符格短边的比例（直径约为短边的 48%）。"""
DOT_SIDE_Y_OFFSET: dict[str, float] = {"recto": -1.0, "verso": 7.0}
"""原 DSBI 格框相对真实凸点高亮中心的纵向系统偏差（像素，按扫描正反面修正）。"""
SIDE_TOKENS: tuple[str, ...] = ("recto", "verso")
SELF_SHOT_SPLITS: tuple[str, ...] = ("train", "val", "test")
SELF_SHOT_COVERAGE_TOLERANCE: float = 0.32
"""自拍标注中 dots 框中心与 cells 凸起槽位中心匹配时的容差比例（相对格子短边）。"""

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff"}


class DotsDataError(OdpError):
    """凸点数据派生、检查或导入失败时抛出的错误。"""


def _round_box(box: Sequence[float]) -> list[float]:
    """把框坐标保留两位小数并返回列表。"""
    return [round(float(v), 2) for v in box]


def cell_dot_slots(
    cell_box: Sequence[float], mask: int, *, y_offset: float = 0.0
) -> list[dict[str, Any]]:
    """由盲符格框与 1–63 的六点位掩码还原六个点位的框。

    位序按现行盲文：点 1、2、3 为左列从上到下，点 4、5、6 为右列从上到下。

    Args:
        cell_box: 盲符格框 ``[x1, y1, x2, y2]``。
        mask: 六点位掩码（1–63），第 ``bit`` 位（从 0 起）为 1 表示该点凸起。
        y_offset: 纵向整体偏移（像素）；用于修正 DSBI 正反面扫描的格框偏差。

    Returns:
        长度为 6 的列表，每项含 ``slot``（1–6）、``present``、``box``（两位小数列表）。

    Raises:
        DotsDataError: 掩码不在 1–63。
    """
    if not 1 <= int(mask) <= 63:
        raise DotsDataError(f"盲符掩码必须在 1–63 之间，当前为 {mask}")
    x1, y1, x2, y2 = (float(v) for v in cell_box)
    width = x2 - x1
    height = y2 - y1
    half = max(2.0, DOT_HALF_RATIO * min(width, height))
    slots: list[dict[str, Any]] = []
    for bit in range(6):
        row = bit // 2
        col = bit % 2
        cx = x1 + DOT_COL_X[col] * width
        cy = y1 + DOT_ROW_Y[row] * height + float(y_offset)
        box = [max(0.0, cx - half), max(0.0, cy - half), cx + half, cy + half]
        slots.append(
            {
                "slot": bit + 1,
                "present": bool((int(mask) >> bit) & 1),
                "box": _round_box(box),
            }
        )
    return slots


def _load_source(name: str) -> tuple[list[Sample], dict[str, Any], dict[str, dict[str, Any]]]:
    """读取 DSBI 派生源：样本清单、划分记录（含每个样本的来源追溯）。"""
    base = processed_dir(name)
    manifest = base / "manifest.jsonl"
    split_path = base / "split.json"
    if not manifest.is_file() or not split_path.is_file():
        raise DotsDataError(
            f"找不到数据集 {name} 的样本清单或划分记录：{base}",
            hint=f"请先准备 {name} 数据集并完成按页划分",
        )
    samples = [Sample.from_dict(row) for row in read_jsonl(manifest)]
    split = read_json(split_path)
    provenance: dict[str, dict[str, Any]] = {}
    prov_path = base / "provenance.jsonl"
    if prov_path.is_file():
        for row in read_jsonl(prov_path):
            sample_id = row.get("id")
            if isinstance(sample_id, str):
                provenance[sample_id] = row
    return samples, split, provenance


def _page_key(sample_id: str) -> str:
    """同一页正反面的归组键：目录名 + 去掉末尾 +recto/+verso 的页码。"""
    path = Path(sample_id)
    stem = path.stem
    for token in SIDE_TOKENS:
        suffix = f"+{token}"
        if stem.endswith(suffix):
            stem = stem[: -len(suffix)]
            break
    return f"{path.parent.as_posix()}/{stem}"


def _side_from_id(sample_id: str) -> str:
    """从样本文件名末尾的 +recto/+verso 推断正反面；无法判断时返回空字符串。"""
    stem = Path(sample_id).stem.lower()
    for token in SIDE_TOKENS:
        if stem.endswith(f"+{token}"):
            return token
    return ""


def _mirror_backside_check(
    samples: list[Sample],
    dot_boxes_by_id: Mapping[str, Sequence[Sequence[float]]],
    *,
    page_by_id: Mapping[str, str] | None = None,
    side_by_id: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """按页检查正反面凸点的镜像投影重叠，作为背面干扰的几何风险提示。

    纸张反面凸点在正面成像时位置关于纸面中轴镜像；这里把同页另一面的凸点
    x 坐标按图片宽度翻折（两面尺寸不同时先按宽高比例归一），统计与当前面
    凸点中心距离小于 7 像素的比例。DSBI 从文件名识别页面与正反面；自拍数据
    由标注文件显式给出 page 与 side。
    """
    pages: dict[str, list[Sample]] = {}
    for sample in samples:
        page = page_by_id.get(sample.id) if page_by_id else None
        pages.setdefault(page or _page_key(sample.id), []).append(sample)
    pair_count = 0
    per_sample: dict[str, dict[str, Any]] = {}
    for _page, members in pages.items():
        if len(members) < 2:
            continue
        by_side: dict[str, Sample] = {}
        for member in members:
            side = side_by_id.get(member.id) if side_by_id else None
            side = side if side in SIDE_TOKENS else _side_from_id(member.id)
            if side in SIDE_TOKENS and side not in by_side:
                by_side[side] = member
        if not all(token in by_side for token in SIDE_TOKENS):
            continue
        pair_count += 1
        for side in ("recto", "verso"):
            other = "verso" if side == "recto" else "recto"
            current = by_side[side]
            opposite = by_side[other]
            current_centers = np.array(
                [
                    ((box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0)
                    for box in dot_boxes_by_id.get(current.id, ())
                ],
                dtype=np.float32,
            ).reshape(-1, 2)
            opposite_centers = np.array(
                [
                    ((box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0)
                    for box in dot_boxes_by_id.get(opposite.id, ())
                ],
                dtype=np.float32,
            ).reshape(-1, 2)
            if len(current_centers) == 0 or len(opposite_centers) == 0:
                per_sample[current.id] = {"backside_overlap": 0, "backside_ratio": 0.0}
                continue
            mirrored = opposite_centers.copy()
            scale_x = float(current.width) / max(1.0, float(opposite.width))
            scale_y = float(current.height) / max(1.0, float(opposite.height))
            mirrored[:, 0] = float(current.width) - mirrored[:, 0] * scale_x
            mirrored[:, 1] = mirrored[:, 1] * scale_y
            # 最近邻距离，逐点计算，规模在每页几百个点以内。
            distances = np.sqrt(
                (current_centers[:, None, 0] - mirrored[None, :, 0]) ** 2
                + (current_centers[:, None, 1] - mirrored[None, :, 1]) ** 2
            )
            overlaps = int((distances.min(axis=1) < 7.0).sum())
            per_sample[current.id] = {
                "backside_overlap": overlaps,
                "backside_ratio": round(overlaps / len(current_centers), 4),
                "backside_pair": opposite.id,
            }
    ratios = [float(item["backside_ratio"]) for item in per_sample.values()]
    return {
        "page_pairs": pair_count,
        "checked_samples": len(per_sample),
        "max_overlap_ratio": max(ratios) if ratios else 0.0,
        "mean_overlap_ratio": round(float(np.mean(ratios)), 4) if ratios else 0.0,
        "high_risk_samples": [
            sample_id
            for sample_id, item in per_sample.items()
            if float(item.get("backside_ratio", 0.0)) >= 0.25
        ],
        "per_sample": per_sample,
    }


def _record_dot_boxes(record: Mapping[str, Any]) -> list[list[float]]:
    """读取记录里的凸点框：自拍记录优先用 dots，DSBI 派生记录从格子槽位提取。"""
    direct = record.get("dots")
    if isinstance(direct, list):
        return [[float(v) for v in box] for box in direct]
    return [
        [float(v) for v in slot["box"]]
        for cell in record.get("cells", [])
        for slot in cell["slots"]
        if slot["present"]
    ]


def _write_yolo_labels(record: Mapping[str, Any], path: Path) -> None:
    """把一张凸点样本的凸点框写为 YOLO 检测标签（相对坐标，8 位小数）。"""
    width = float(record["width"])
    height = float(record["height"])
    lines: list[str] = []
    for box in _record_dot_boxes(record):
        x1, y1, x2, y2 = box
        bw = max(0.0, min(width, x2) - max(0.0, x1))
        bh = max(0.0, min(height, y2) - max(0.0, y1))
        if bw <= 0.0 or bh <= 0.0:
            continue
        cx = (max(0.0, x1) + min(width, x2)) / 2.0 / width
        cy = (max(0.0, y1) + min(height, y2)) / 2.0 / height
        lines.append(f"0 {cx:.8f} {cy:.8f} {bw / width:.8f} {bh / height:.8f}\n")
    atomic_write_text(path, "".join(lines))


def _dot_objects(record: Mapping[str, Any]) -> list[Obj]:
    """从记录里提取凸点目标对象（自拍用 dots，DSBI 派生用格子槽位）。"""
    return [Obj(DOT_CLASSES[0], Box.from_list(box)) for box in _record_dot_boxes(record)]


def _parse_box(
    box: Any,
    width: int,
    height: int,
    label: str,
) -> list[float]:
    """校验一个像素框 ``[x1, y1, x2, y2]`` 并返回保留两位小数的列表。

    Raises:
        DotsDataError: 框不是四个数字、坐标越界或宽高不为正。
    """
    if isinstance(box, (str, bytes)) or not isinstance(box, Sequence) or len(box) != 4:
        raise DotsDataError(f"{label} 必须是 [x1, y1, x2, y2] 四个数字：{box!r}")
    try:
        x1, y1, x2, y2 = (float(v) for v in box)
    except (TypeError, ValueError) as exc:
        raise DotsDataError(f"{label} 必须全部是数字：{box!r}") from exc
    if not all(math.isfinite(v) for v in (x1, y1, x2, y2)):
        raise DotsDataError(f"{label} 含非有限数字：{box!r}")
    if x2 <= x1 or y2 <= y1:
        raise DotsDataError(f"{label} 的右下角必须大于左上角：{box!r}")
    if x1 < 0 or y1 < 0 or x2 > float(width) + 0.5 or y2 > float(height) + 0.5:
        raise DotsDataError(
            f"{label} 超出图片范围（宽 {width}、高 {height}）：{_round_box([x1, y1, x2, y2])}"
        )
    return _round_box([x1, y1, x2, y2])


def _dot_coverage_errors(
    sample_id: str,
    cells: Sequence[Mapping[str, Any]],
    dots: Sequence[Sequence[float]],
) -> list[str]:
    """核对 dots 是否覆盖 cells 六点位中每个凸起槽位，返回疑似漏点/多余点错误。"""
    expected: list[tuple[int, float, float, float]] = []
    for cell in cells:
        cell_box = [float(v) for v in cell["cell_box"]]
        tolerance = max(
            4.0,
            SELF_SHOT_COVERAGE_TOLERANCE
            * min(cell_box[2] - cell_box[0], cell_box[3] - cell_box[1]),
        )
        for slot in cell.get("slots", []):
            if slot.get("present"):
                box = slot["box"]
                expected.append(
                    (
                        int(slot["slot"]),
                        (float(box[0]) + float(box[2])) / 2.0,
                        (float(box[1]) + float(box[3])) / 2.0,
                        tolerance,
                    )
                )
    dot_centers = [
        ((float(box[0]) + float(box[2])) / 2.0, (float(box[1]) + float(box[3])) / 2.0)
        for box in dots
    ]
    pairs: list[tuple[float, int, int]] = []
    for expected_index, (_slot, ex, ey, tolerance) in enumerate(expected):
        for dot_index, (dx, dy) in enumerate(dot_centers):
            distance = math.hypot(ex - dx, ey - dy)
            if distance <= tolerance:
                pairs.append((distance, expected_index, dot_index))
    pairs.sort()
    used_expected: set[int] = set()
    used_dots: set[int] = set()
    for _distance, expected_index, dot_index in pairs:
        if expected_index in used_expected or dot_index in used_dots:
            continue
        used_expected.add(expected_index)
        used_dots.add(dot_index)
    errors: list[str] = []
    missing = [index for index in range(len(expected)) if index not in used_expected]
    if missing:
        details: list[str] = []
        for index in range(len(expected)):
            if index in missing:
                slot, ex, ey, _tol = expected[index]
                details.append(f"槽位 {slot}（期望中心约 ({ex:.1f}, {ey:.1f})）")
        errors.append(
            f"{sample_id} 疑似漏点 {len(missing)} 处：{'、'.join(details)} 在 dots 中没有对应凸点标注"
        )
    extra_count = len(dot_centers) - len(used_dots)
    if extra_count > 0:
        errors.append(
            f"{sample_id} 有 {extra_count} 个 dots 凸点未匹配到 cells 的凸起槽位，请检查 mask 是否漏填或多标了凸点"
        )
    return errors


def derive_dots_dataset(source: str = "dsbi", name: str = "dsbi_dots") -> dict[str, Any]:
    """从 DSBI 的盲符格标注派生单类凸点 YOLO 数据集。

    输出到 ``data/processed/<name>/``：``manifest.jsonl``、``dots_cells.jsonl``、
    ``split.json`` 与 ``yolo/``。划分沿用 DSBI 的按页官方划分；同一页的 recto/verso
    始终留在同一集合，不跨集合泄漏。

    Args:
        source: 源数据集名（已转换并按页划分好的 DSBI）。
        name: 派生数据集名。

    Returns:
        统计摘要，包含各划分样本数、凸点数、格数、漏点检查与背面干扰统计。
    """
    check_name(name)
    samples, split, _provenance = _load_source(source)
    raw_assignments = split.get("assignments") or {}
    if not isinstance(raw_assignments, dict):
        raise DotsDataError(f"源数据集 {source} 的 split.json 缺少 assignments")
    assignments: dict[str, str] = {}
    for part, members in raw_assignments.items():
        if isinstance(members, list):
            for sample_id in members:
                assignments[str(sample_id)] = str(part)
        elif isinstance(members, str):
            assignments[str(part)] = members
    records: list[dict[str, Any]] = []
    cells_by_id: dict[str, list[dict[str, Any]]] = {}
    derived_samples: list[Sample] = []
    total_cells = total_dots = empty_cells = 0
    for sample in samples:
        if assignments.get(sample.id) not in ("train", "val", "test"):
            continue
        cells: list[dict[str, Any]] = []
        for obj in sample.objects:
            if not obj.cls.startswith("b") or not obj.cls[1:].isdigit():
                raise DotsDataError(f"样本 {sample.id} 含非盲符格类别：{obj.cls}")
            mask = int(obj.cls[1:])
            lowered = sample.id.lower()
            side = "verso" if "+verso" in lowered else ("recto" if "+recto" in lowered else "")
            y_offset = DOT_SIDE_Y_OFFSET.get(side, 0.0)
            slots = cell_dot_slots(obj.box.to_list(), mask, y_offset=y_offset)
            cells.append({"cell_box": _round_box(obj.box.to_list()), "mask": mask, "slots": slots})
        record = {
            "id": sample.id,
            "width": sample.width,
            "height": sample.height,
            "status": sample.status,
            "cells": cells,
        }
        dot_count = sum(1 for cell in cells for slot in cell["slots"] if slot["present"])
        record["dot_count"] = dot_count
        records.append(record)
        cells_by_id[sample.id] = cells
        total_cells += len(cells)
        total_dots += dot_count
        empty_cells += int(dot_count == 0)
        objects = tuple(_dot_objects(record))
        derived_samples.append(
            Sample(
                sample.id,
                sample.width,
                sample.height,
                "labeled" if objects else "no_objects",
                objects,
            )
        )
    if not derived_samples:
        raise DotsDataError(
            f"源数据集 {source} 没有可用于派生的已划分样本",
            hint=f"请先执行 odp data convert {source} --to yolo 与 odp data split {source}",
        )
    cells_boxes_by_id = {
        sample_id: [slot["box"] for cell in cells for slot in cell["slots"] if slot["present"]]
        for sample_id, cells in cells_by_id.items()
    }
    backside = _mirror_backside_check(samples, cells_boxes_by_id)
    for record in records:
        record["backside"] = backside["per_sample"].get(record["id"], {})

    out = processed_dir(name)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=f".{name}-", dir=out.parent))
    try:
        write_jsonl(tmp / "manifest.jsonl", (item.to_dict() for item in derived_samples))
        write_jsonl(tmp / "dots_cells.jsonl", records)
        yolo_dir = tmp / "yolo"
        raw_root = get_workspace() / "data" / "raw" / source
        counts: dict[str, dict[str, int]] = {}
        for part in ("train", "val", "test"):
            members = [item for item in derived_samples if assignments.get(item.id) == part]
            if not members:
                continue
            (yolo_dir / "images" / part).mkdir(parents=True, exist_ok=True)
            (yolo_dir / "labels" / part).mkdir(parents=True, exist_ok=True)
            part_dots = 0
            for item in members:
                image_src = raw_root / item.id
                if not image_src.is_file():
                    raise DotsDataError(
                        f"找不到源图片：{image_src}",
                        hint="请确认 DSBI 原始数据完整地放在 data/raw/dsbi 下",
                    )
                link_or_copy(image_src, yolo_dir / "images" / part / item.id)
                record = records[derived_samples.index(item)]
                label_path = yolo_dir / "labels" / part / Path(item.id).with_suffix(".txt")
                label_path.parent.mkdir(parents=True, exist_ok=True)
                _write_yolo_labels(record, label_path)
                part_dots += len(item.objects)
            counts[part] = {"samples": len(members), "objects": part_dots}
        derived_assignments = {item.id: assignments[item.id] for item in derived_samples}
        new_split = {
            "dataset": name,
            "method": "preset",
            "preset": "dsbi",
            "source_dataset": source,
            "assignments": derived_assignments,
            "counts": counts,
            "classes": {"dot": total_dots},
            "notes": [
                "由 DSBI 官方按页划分派生：训练 20 页、验证 6 页、测试 88 页，同页正反面不跨集合。",
                "每个盲符格按六点位掩码展开为 1–6 个 dot 框；格内漏点/多点在 derive 自检中为 0 才可通过。",
                "背面干扰检查采用同页正反面凸点镜像投影最近邻重叠的几何风险估计，只记录不修改原始数据。",
            ],
        }
        write_json(tmp / "split.json", new_split)
        derive_summary = {
            "source": source,
            "name": name,
            "geometry": {
                "col_x": list(DOT_COL_X),
                "row_y": list(DOT_ROW_Y),
                "half_ratio": DOT_HALF_RATIO,
                "side_y_offset": dict(DOT_SIDE_Y_OFFSET),
            },
            "samples": len(derived_samples),
            "cells": total_cells,
            "dots": total_dots,
            "empty_cells": empty_cells,
            "counts": counts,
            "backside": {k: v for k, v in backside.items() if k != "per_sample"},
            "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        }
        write_json(tmp / "derive.json", derive_summary)
        replace_dir(tmp, out)
        # replace_dir 之后数据位于最终目录，data.yaml 的绝对 path 必须指向最终路径。
        write_yaml(
            out / "yolo" / "data.yaml",
            {
                "path": (out / "yolo").resolve().as_posix(),
                "train": "images/train",
                "val": "images/val",
                "test": "images/test",
                "names": list(DOT_CLASSES),
                "nc": len(DOT_CLASSES),
            },
            header=f"YOLO 训练配置：{name}，由 DSBI 盲符格标注派生的单类凸点检测数据集",
        )
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return derive_summary


def check_dots_dataset(name: str = "dsbi_dots") -> dict[str, Any]:
    """检查凸点数据集：漏点/多点、YOLO 标签一致性、按页不泄漏与背面风险。

    同时兼容 DSBI 派生的格子数据集与自拍标注转换的数据集：前者从 ``cells`` 的
    六点位槽位推导期望凸点数；后者若含 ``dots`` 直接标注，则以 ``dots`` 为期望，
    并在同时提供 ``cells`` 时核对每个凸起槽位都能找到对应凸点，报告疑似漏点。

    Args:
        name: 凸点数据集名。

    Returns:
        含 ``errors``、``warnings`` 与统计数字的检查结果字典。
    """
    base = processed_dir(name)
    manifest = [Sample.from_dict(row) for row in read_jsonl(base / "manifest.jsonl")]
    records = read_jsonl(base / "dots_cells.jsonl")
    split = read_json(base / "split.json")
    raw_assignments = split.get("assignments") or {}
    assignments: dict[str, str] = {}
    for part, members in raw_assignments.items():
        if isinstance(members, list):
            for sample_id in members:
                assignments[str(sample_id)] = str(part)
        elif isinstance(members, str):
            assignments[str(part)] = members
    by_id = {sample.id: sample for sample in manifest}
    errors: list[str] = []
    warnings: list[str] = []
    cells_checked = dots_expected = labels_seen = 0
    record_pages: dict[str, str] = {}
    for record in records:
        sample_id = record.get("id")
        if isinstance(sample_id, str):
            record_pages[sample_id] = str(record.get("page") or _page_key(sample_id))
    pages_split: dict[str, set[str]] = {}
    for sample_id, part in assignments.items():
        pages_split.setdefault(record_pages.get(sample_id, _page_key(sample_id)), set()).add(part)
    leakage = [page for page, parts in pages_split.items() if len(parts) > 1]
    if leakage:
        errors.append(f"按页划分泄漏：{len(leakage)} 页的图片被分到多个集合，例如 {leakage[0]}")
    seen_ids: set[str] = set()
    for record in records:
        sample_id = record["id"]
        if sample_id in seen_ids:
            errors.append(f"样本重复：{sample_id}")
        seen_ids.add(sample_id)
        sample = by_id.get(sample_id)
        if sample is None:
            errors.append(f"dots_cells 中的样本不在 manifest：{sample_id}")
            continue
        width, height = int(record["width"]), int(record["height"])
        part = assignments.get(sample_id)
        if part not in ("train", "val", "test"):
            errors.append(f"样本未出现在划分中：{sample_id}")
            continue
        has_direct = "dots" in record
        raw_direct = record.get("dots")
        direct_boxes: list[list[float]] = []
        direct_invalid = False
        if has_direct:
            if not isinstance(raw_direct, list):
                errors.append(f"{sample_id} 的 dots 必须是凸点框列表")
                direct_invalid = True
                raw_direct = []
            for dot_index, box in enumerate(raw_direct):
                try:
                    direct_boxes.append(
                        _parse_box(
                            box,
                            width,
                            height,
                            f"{sample_id} 第 {dot_index + 1} 个 dots 凸点框",
                        )
                    )
                except DotsDataError as exc:
                    errors.append(str(exc))
                    direct_invalid = True
        cells = record.get("cells") or []
        expected_from_cells = 0
        for cell in cells:
            cells_checked += 1
            mask = int(cell["mask"])
            slots = cell["slots"]
            if len(slots) != 6:
                errors.append(f"{sample_id} 的格子点位不是 6 个")
                continue
            present = [slot for slot in slots if slot.get("present")]
            expected_count = bin(mask).count("1")
            if len(present) != expected_count:
                errors.append(
                    f"{sample_id} 格子漏点/多点：mask={mask} 应有 {expected_count} 点，实际 {len(present)} 点"
                )
            for slot in slots:
                x1, y1, x2, y2 = (float(v) for v in slot["box"])
                if (
                    x1 < 0
                    or y1 < 0
                    or x2 > width + 0.5
                    or y2 > height + 0.5
                    or x2 <= x1
                    or y2 <= y1
                ):
                    errors.append(f"{sample_id} 凸点框越界或退化：{slot['box']}")
            expected_from_cells += len(present)
        if has_direct:
            expected = len(raw_direct) if isinstance(raw_direct, list) else 0
            if cells and not direct_invalid:
                errors.extend(_dot_coverage_errors(sample_id, cells, direct_boxes))
        else:
            expected = expected_from_cells
        dots_expected += expected
        if len(sample.objects) != expected:
            if has_direct:
                errors.append(
                    f"{sample_id} manifest 凸点数 {len(sample.objects)} 与凸点标注 {expected} 不一致"
                )
            else:
                errors.append(
                    f"{sample_id} manifest 凸点数 {len(sample.objects)} 与格子展开 {expected} 不一致"
                )
        label_path = base / "yolo" / "labels" / part / Path(sample_id).with_suffix(".txt")
        image_path = base / "yolo" / "images" / part / sample_id
        if not image_path.is_file():
            errors.append(f"缺少 YOLO 图片：{image_path}")
        if not label_path.is_file():
            errors.append(f"缺少 YOLO 标签：{label_path}")
            continue
        lines = [
            line for line in label_path.read_text(encoding="utf-8").splitlines() if line.strip()
        ]
        labels_seen += len(lines)
        if len(lines) != expected:
            errors.append(f"{sample_id} 的 YOLO 标签数 {len(lines)} 与凸点数 {expected} 不一致")
        for line in lines:
            tokens = line.split()
            if len(tokens) != 5 or tokens[0] != "0":
                errors.append(f"{sample_id} 的 YOLO 标签行格式错误：{line!r}")
                break
            try:
                values = [float(v) for v in tokens[1:]]
            except ValueError:
                errors.append(f"{sample_id} 的 YOLO 标签行不是数字：{line!r}")
                break
            if any(v < 0.0 or v > 1.0 for v in values):
                errors.append(f"{sample_id} 的 YOLO 标签越界：{line!r}")
                break
    if len(seen_ids) != len(by_id):
        errors.append("manifest 与 dots_cells 的样本数量不一致")
    data_yaml_path = base / "yolo" / "data.yaml"
    if not data_yaml_path.is_file():
        errors.append("缺少 yolo/data.yaml")
    else:
        from odplatform.common.fileio import read_yaml

        data_yaml = read_yaml(data_yaml_path)
        names = list(data_yaml.get("names") or [])
        if names != list(DOT_CLASSES):
            errors.append(f"yolo/data.yaml 类别表应为 {DOT_CLASSES}，实际为 {names}")
    derive = read_json(base / "derive.json") if (base / "derive.json").is_file() else {}
    backside = derive.get("backside") or {}
    if backside.get("high_risk_samples"):
        warnings.append(
            f"背面镜像投影重叠率≥25% 的样本 {len(backside['high_risk_samples'])} 张（几何风险提示，不修改标注）"
        )
    return {
        "dataset": name,
        "samples": len(manifest),
        "cells": cells_checked,
        "dots_expected": dots_expected,
        "yolo_labels": labels_seen,
        "page_leakage": leakage,
        "backside": backside,
        "errors": errors,
        "warnings": warnings,
    }


def _variant_specs(strength: float) -> list[dict[str, Any]]:
    """三种模拟手机拍摄强度：透视/旋转抖动、模糊、噪声、曝光、JPEG 质量。"""
    specs = [
        {
            "name": "phone_mild",
            "perspective": 0.012 * strength,
            "rotation": 1.2 * strength,
            "blur": 0.6,
            "noise": 2.0,
            "brightness": 6.0,
            "contrast": 0.04,
            "jpeg": 84,
        },
        {
            "name": "phone_medium",
            "perspective": 0.022 * strength,
            "rotation": 2.4 * strength,
            "blur": 1.0,
            "noise": 3.5,
            "brightness": -6.0,
            "contrast": 0.08,
            "jpeg": 68,
        },
        {
            "name": "phone_strong",
            "perspective": 0.032 * strength,
            "rotation": 3.2 * strength,
            "blur": 1.5,
            "noise": 5.5,
            "brightness": 10.0,
            "contrast": 0.14,
            "jpeg": 52,
        },
    ]
    return specs


def _homography(
    width: int, height: int, perspective: float, rng: np.random.Generator
) -> np.ndarray:
    """生成带轻微旋转与透视的手机拍摄模拟单应矩阵。"""
    w, h = float(width), float(height)
    angle = math.radians(float(rng.uniform(-1.0, 1.0)) * perspective / 0.02)
    # 以图像中心旋转后再对四角加透视抖动。
    rot = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), angle, 1.0)
    src = np.array([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]], dtype=np.float32)
    dst = cv2.transform(src.reshape(1, 4, 2), rot).reshape(4, 2)
    margin_x = perspective * w
    margin_y = perspective * h
    jitter = rng.uniform(-1.0, 1.0, size=(4, 2)) * np.array([margin_x, margin_y], dtype=np.float32)
    dst = dst + jitter
    return cv2.getPerspectiveTransform(src, dst.astype(np.float32))


def _transform_box(
    matrix: np.ndarray, box: Sequence[float], width: int, height: int
) -> list[float] | None:
    """用单应矩阵变换框的四个角，返回裁剪到图像内的轴对齐包围框。"""
    x1, y1, x2, y2 = (float(v) for v in box)
    pts = np.array([[[x1, y1]], [[x2, y1]], [[x2, y2]], [[x1, y2]]], dtype=np.float32)
    transformed = cv2.perspectiveTransform(pts, matrix).reshape(4, 2)
    nx1 = float(np.clip(transformed[:, 0].min(), 0.0, width - 0.01))
    ny1 = float(np.clip(transformed[:, 1].min(), 0.0, height - 0.01))
    nx2 = float(np.clip(transformed[:, 0].max(), 0.01, width))
    ny2 = float(np.clip(transformed[:, 1].max(), 0.01, height))
    if nx2 - nx1 < 1.0 or ny2 - ny1 < 1.0:
        return None
    return _round_box([nx1, ny1, nx2, ny2])


def derive_mobile_dataset(
    source: str = "dsbi_dots",
    name: str = "dsbi_dots_mobile",
    *,
    parts: Sequence[str] = ("val", "test"),
    strength: float = 1.0,
) -> dict[str, Any]:
    """生成模拟手机拍摄鲁棒性测试集（几何变换后同步变换凸点与盲符格真值）。

    训练使用干净派生集；本数据集只用于测试鲁棒性，避免把模拟退化样本混入训练。
    """
    check_name(name)
    base = processed_dir(source)
    manifest = [Sample.from_dict(row) for row in read_jsonl(base / "manifest.jsonl")]
    records = {row["id"]: row for row in read_jsonl(base / "dots_cells.jsonl")}
    split = read_json(base / "split.json")
    assignments = split.get("assignments") or {}
    raw_root = get_workspace() / "data" / "raw" / "dsbi"
    specs = _variant_specs(float(strength))
    out = processed_dir(name)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=f".{name}-", dir=out.parent))
    new_samples: list[Sample] = []
    new_records: list[dict[str, Any]] = []
    new_assignments: dict[str, str] = {}
    counts: dict[str, dict[str, int]] = {}
    total_boxes = 0
    try:
        for sample in manifest:
            part = assignments.get(sample.id)
            if part not in parts:
                continue
            source_record = records.get(sample.id)
            if source_record is None:
                raise DotsDataError(f"缺少样本 {sample.id} 的格子记录")
            image_src = raw_root / sample.id
            image = cv2.imdecode(np.fromfile(image_src, dtype=np.uint8), cv2.IMREAD_COLOR)
            if image is None:
                raise DotsDataError(f"无法读取源图片：{image_src}")
            height, width = image.shape[:2]
            for spec in specs:
                seed_bytes = hashlib.sha256(
                    f"{sample.id}|{spec['name']}|{strength}".encode()
                ).digest()
                rng = np.random.default_rng(int.from_bytes(seed_bytes[:8], "little"))
                matrix = _homography(width, height, float(spec["perspective"]), rng)
                warped = cv2.warpPerspective(
                    image,
                    matrix,
                    (width, height),
                    flags=cv2.INTER_LINEAR,
                    borderMode=cv2.BORDER_REPLICATE,
                )
                if spec["blur"] > 0:
                    sigma = float(spec["blur"])
                    warped = cv2.GaussianBlur(warped, (0, 0), sigma)
                # 光照变化：线性对比度/亮度 + 轻微的斜向亮度渐变。
                gradient = np.linspace(-1.0, 1.0, width, dtype=np.float32)[None, :, None]
                warped = np.clip(
                    warped.astype(np.float32) * (1.0 + float(spec["contrast"]))
                    + float(spec["brightness"])
                    + gradient * 4.0 * float(spec["contrast"]),
                    0,
                    255,
                ).astype(np.uint8)
                noise_sigma = float(spec["noise"])
                if noise_sigma > 0:
                    noise = rng.normal(0.0, noise_sigma, warped.shape).astype(np.float32)
                    warped = np.clip(warped.astype(np.float32) + noise, 0, 255).astype(np.uint8)
                new_id = f"{Path(sample.id).with_suffix('').as_posix()}__{spec['name']}.jpg"
                image_dst = tmp / "yolo" / "images" / part / new_id
                image_dst.parent.mkdir(parents=True, exist_ok=True)
                ok, encoded = cv2.imencode(
                    ".jpg", warped, [int(cv2.IMWRITE_JPEG_QUALITY), int(spec["jpeg"])]
                )
                if not ok:
                    raise DotsDataError(f"JPEG 编码失败：{new_id}")
                from odplatform.common.fileio import atomic_write_bytes

                atomic_write_bytes(image_dst, encoded.tobytes())
                cells: list[dict[str, Any]] = []
                for cell in source_record["cells"]:
                    cell_box = _transform_box(matrix, cell["cell_box"], width, height)
                    slots: list[dict[str, Any]] = []
                    for slot in cell["slots"]:
                        transformed = _transform_box(matrix, slot["box"], width, height)
                        if transformed is None:
                            transformed = list(slot["box"])
                        slots.append(
                            {
                                "slot": slot["slot"],
                                "present": bool(slot["present"]),
                                "box": transformed,
                            }
                        )
                    cells.append(
                        {
                            "cell_box": cell_box or list(cell["cell_box"]),
                            "mask": int(cell["mask"]),
                            "slots": slots,
                        }
                    )
                record = {
                    "id": new_id,
                    "source": sample.id,
                    "variant": spec["name"],
                    "width": width,
                    "height": height,
                    "status": "labeled",
                    "cells": cells,
                    "dot_count": sum(1 for c in cells for s in c["slots"] if s["present"]),
                }
                label_path = tmp / "yolo" / "labels" / part / Path(new_id).with_suffix(".txt")
                label_path.parent.mkdir(parents=True, exist_ok=True)
                _write_yolo_labels(record, label_path)
                objects = tuple(_dot_objects(record))
                new_sample = Sample(new_id, width, height, "labeled", objects)
                new_samples.append(new_sample)
                new_records.append(record)
                new_assignments[new_id] = part
                total_boxes += len(objects)
        write_jsonl(tmp / "manifest.jsonl", (item.to_dict() for item in new_samples))
        write_jsonl(tmp / "dots_cells.jsonl", new_records)
        for part in ("train", "val", "test"):
            members = [item for item in new_samples if new_assignments.get(item.id) == part]
            if members:
                counts[part] = {
                    "samples": len(members),
                    "objects": sum(len(i.objects) for i in members),
                }
        write_yaml(
            tmp / "yolo" / "data.yaml",
            {
                "path": (tmp / "yolo").resolve().as_posix(),
                "train": "images/train",
                "val": "images/val",
                "test": "images/test",
                "names": list(DOT_CLASSES),
                "nc": 1,
            },
            header=f"YOLO 训练配置：{name}，模拟手机拍摄鲁棒性数据集；path 是本机绝对路径",
        )
        # data.yaml 中的 path 在临时目录切换到最终目录后需要更新为最终路径。
        write_json(
            tmp / "split.json",
            {
                "dataset": name,
                "method": "preset",
                "preset": "dsbi",
                "source_dataset": source,
                "assignments": new_assignments,
                "counts": counts,
                "classes": {"dot": total_boxes},
                "variants": [spec["name"] for spec in specs],
                "notes": [
                    "由净版凸点验证/测试集生成的模拟手机拍摄鲁棒性集：透视、轻微旋转、模糊、噪声、亮度对比度与 JPEG 压缩。",
                    "每个样本的凸点框与六点位真值经同一单应矩阵同步变换，只用于鲁棒性评估，不参与训练。",
                ],
            },
        )
        write_json(
            tmp / "derive.json",
            {
                "name": name,
                "source": source,
                "samples": len(new_samples),
                "dots": total_boxes,
                "counts": counts,
                "variants": [spec["name"] for spec in specs],
                "strength": strength,
                "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            },
        )
        replace_dir(tmp, out)
        # 更新最终 data.yaml 中的绝对 path。
        yaml_path = out / "yolo" / "data.yaml"
        data = {
            "path": (out / "yolo").resolve().as_posix(),
            "train": "images/train",
            "val": "images/val",
            "test": "images/test",
            "names": list(DOT_CLASSES),
            "nc": 1,
        }
        write_yaml(yaml_path, data, header=f"YOLO 训练配置：{name}，模拟手机拍摄鲁棒性数据集")
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return {
        "name": name,
        "source": source,
        "samples": len(new_samples),
        "dots": total_boxes,
        "counts": counts,
        "variants": [spec["name"] for spec in specs],
    }


def _selfshot_raw_dir(name: str) -> Path:
    """返回自拍原始数据目录 ``data/raw/selfshot/<name>``。"""
    return get_workspace() / "data" / "raw" / "selfshot" / name


def _load_selfshot_manifest(name: str) -> tuple[Path, list[dict[str, Any]]]:
    """读取自拍数据集的 manifest，返回目录与记录列表。"""
    check_name(name)
    base = _selfshot_raw_dir(name)
    manifest_path = base / "manifest.jsonl"
    if not manifest_path.is_file():
        raise DotsDataError(
            f"未找到自拍数据集 {name} 的图片清单：{manifest_path}",
            hint=f"先执行 odp dots selfshot <照片目录> --name {name} 导入照片",
        )
    rows: list[dict[str, Any]] = []
    for index, row in enumerate(read_jsonl(manifest_path), start=1):
        if (
            not isinstance(row, Mapping)
            or not isinstance(row.get("id"), str)
            or not isinstance(row.get("width"), int)
            or not isinstance(row.get("height"), int)
        ):
            raise DotsDataError(
                f"自拍数据集 {name} 的清单第 {index} 行格式不正确（缺少 id/width/height）",
                hint="删除该自拍数据集目录后重新导入图片",
            )
        rows.append(dict(row))
    return base, rows


def _selfshot_page_from_name(original_name: str) -> str:
    """从 ``第03页_+recto.jpg`` 之类的原始文件名提取页标识；没有则用文件名本身。"""
    stem = Path(original_name).stem
    match = re.search(r"第\s*(\d+)\s*页", stem)
    if match:
        return f"page{match.group(1).zfill(2)}"
    return stem


def selfshot_annotation_template(name: str) -> dict[str, Any]:
    """生成自拍数据集的人工标注模板。

    每个样本的 ``dots`` 是凸点像素框 ``[x1, y1, x2, y2]`` 列表；也可以填写六点
    盲符格 ``cells``（``box`` + 1 到 63 的 ``mask``），由程序展开出凸点框。两者
    同时填写时程序会核对 ``dots`` 是否覆盖了 ``cells`` 中所有凸起槽位。

    Args:
        name: 已导入的自拍数据集名称。

    Returns:
        可直接写入 JSON 的模板字典。
    """
    _base, rows = _load_selfshot_manifest(name)
    splits: dict[str, str] = {}
    annotations: list[dict[str, Any]] = []
    for row in rows:
        original = str(row.get("original_name") or row["id"])
        page = _selfshot_page_from_name(original)
        # 未指定划分时先全部放 train；人工标注时按页调整 val/test，避免同页泄漏。
        splits.setdefault(page, "train")
        annotations.append(
            {
                "id": row["id"],
                "original_name": original,
                "page": page,
                "side": _side_from_id(original),
                "width": row["width"],
                "height": row["height"],
                "dots": [],
                "cells": [],
            }
        )
    return {
        "dataset": name,
        "splits": splits,
        "annotations": annotations,
        "notes": [
            "splits 把页标识映射到 train/val/test；同一页（即使有正面和反面两张图）必须分到同一个划分。",
            "dots 直接填写凸点像素框 [x1, y1, x2, y2]；cells 可填 {box:[x1,y1,x2,y2], mask:1..63}，mask 为六点位凸起位图，程序自动展开凸点。",
            "同时填写 dots 与 cells 时程序会核对每个凸起槽位是否都有对应凸点（检查漏点和多标），不一致会指出样本与槽位。",
            "side 可填 recto/verso 或留空；同一页的正反面会检查镜像背面凸点干扰风险。",
        ],
    }


def write_selfshot_annotation_template(name: str, output: Path | str | None = None) -> Path:
    """把自拍标注模板写入文件，默认写到原始数据集目录下。

    为避免覆盖人工已经填写的标注，目标文件已存在时拒绝写入，并提示换路径或先备份。

    Args:
        name: 已导入的自拍数据集名称。
        output: 输出路径；省略时写入 ``data/raw/selfshot/<name>/annotations.template.json``。

    Returns:
        实际写入的模板文件路径。
    """
    check_name(name)
    template = selfshot_annotation_template(name)
    target = (
        Path(output)
        if output is not None
        else _selfshot_raw_dir(name) / "annotations.template.json"
    )
    if target.exists():
        raise DotsDataError(
            f"标注模板已存在：{target}",
            hint="为避免覆盖人工修改，请给 --output 换一个新文件名；确需重建请先备份并移走旧模板",
        )
    write_json(target, template)
    return target


def _check_selfshot_cell(
    raw_cell: Any,
    label: str,
    width: int,
    height: int,
) -> dict[str, Any]:
    """校验一个自拍盲符格标注并展开六点位。"""
    if not isinstance(raw_cell, Mapping) or "box" not in raw_cell or "mask" not in raw_cell:
        raise DotsDataError(f"{label} 必须是含 box 与 mask 的 JSON 对象")
    cell_box = _parse_box(raw_cell["box"], width, height, f"{label} 的 box")
    raw_mask = raw_cell["mask"]
    if isinstance(raw_mask, bool):
        raise DotsDataError(f"{label} 的 mask 必须是 1–63 的整数，当前为 {raw_mask!r}")
    try:
        mask_value = float(raw_mask)
    except (TypeError, ValueError) as exc:
        raise DotsDataError(f"{label} 的 mask 必须是 1–63 的整数，当前为 {raw_mask!r}") from exc
    if not mask_value.is_integer() or not 1 <= int(mask_value) <= 63:
        raise DotsDataError(f"{label} 的 mask 必须是 1–63 的整数，当前为 {raw_mask!r}")
    mask = int(mask_value)
    slots = cell_dot_slots(cell_box, mask, y_offset=0.0)
    for slot in slots:
        if slot["present"]:
            try:
                _parse_box(
                    slot["box"], width, height, f"{label} 槽位 {slot['slot']} 展开出的凸点框"
                )
            except DotsDataError as exc:
                raise DotsDataError(
                    f"{exc}；若盲符格贴近图片边缘导致展开框越界，可改用 dots 直接标注凸点框"
                ) from exc
    return {"cell_box": cell_box, "mask": mask, "slots": slots}


def build_selfshot_dataset(
    name: str,
    annotations: Path | str | None = None,
) -> dict[str, Any]:
    """校验自拍人工标注并转换为可按页划分的 YOLO 凸点数据集。

    标注文件支持两种凸点写法：

    - ``dots``：直接给出凸点像素框 ``[x1, y1, x2, y2]``；
    - ``cells``：给出六点盲符格 ``box`` 与 1–63 的 ``mask``，由程序展开出凸点框。

    两者同时给出时，程序会逐个盲符格核对 ``dots`` 是否覆盖所有凸起槽位，并指出
    疑似漏点或多余凸点；转换前还会按页检查正面/反面镜像的背面干扰风险。任何标注
    错误会一次性汇总抛出，且不写入派生数据集。

    Args:
        name: 自拍数据集名称。
        annotations: 人工标注 JSON 路径；省略时读取原始数据集目录下的 ``annotations.json``。

    Returns:
        转换摘要：样本数、盲符格数、凸点框数、按划分统计与背面干扰检查摘要。
    """
    check_name(name)
    raw_base, raw_rows = _load_selfshot_manifest(name)
    annotations_path = (
        Path(annotations) if annotations is not None else raw_base / "annotations.json"
    )
    if not annotations_path.is_file():
        raise DotsDataError(
            f"找不到自拍标注文件：{annotations_path}",
            hint=(
                f"先执行 odp dots selfshot-template --name {name} 生成模板，"
                "填写 dots/cells 与 splits 后另存为 annotations.json（或通过 --annotations 指定路径）"
            ),
        )
    try:
        payload = read_json(annotations_path)
    except FileFormatError as exc:
        raise DotsDataError(f"自拍标注文件不是合法 JSON：{annotations_path}（{exc}）") from exc
    if not isinstance(payload, Mapping):
        raise DotsDataError(f"自拍标注文件顶层必须是 JSON 对象：{annotations_path}")
    splits_raw = payload.get("splits")
    if not isinstance(splits_raw, Mapping) or not splits_raw:
        raise DotsDataError(
            f"自拍标注文件 {annotations_path} 缺少 splits（页标识到 train/val/test 的映射）",
            hint="按页把每个 page 映射到 train、val 或 test，同一页正反面放入同一划分",
        )
    splits: dict[str, str] = {}
    for page, split in splits_raw.items():
        if not isinstance(page, str) or not page or not isinstance(split, str):
            raise DotsDataError(
                f"splits 的每一项必须是 页标识 -> train/val/test，当前为 {page!r}: {split!r}"
            )
        if split not in SELF_SHOT_SPLITS:
            raise DotsDataError(
                f"splits[{page!r}] 的值 {split!r} 不在 {list(SELF_SHOT_SPLITS)} 中",
                hint="划分只能填 train、val 或 test",
            )
        splits[page] = split
    annotations_raw = payload.get("annotations")
    if not isinstance(annotations_raw, list) or not annotations_raw:
        raise DotsDataError(
            f"自拍标注文件 {annotations_path} 的 annotations 必须是非空数组",
            hint="至少填写一张图片的 dots 或 cells 标注",
        )
    raw_by_id: dict[str, dict[str, Any]] = {}
    for row in raw_rows:
        sample_id = str(row["id"])
        if sample_id in raw_by_id:
            raise DotsDataError(f"自拍数据集 {name} 的 manifest 中样本 {sample_id} 重复")
        raw_by_id[sample_id] = row
    errors: list[str] = []
    records: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for annotation_index, item in enumerate(annotations_raw):
        label = f"annotations[{annotation_index}]"
        try:
            if not isinstance(item, Mapping):
                raise DotsDataError(f"{label} 必须是 JSON 对象")
            sample_id = item.get("id")
            if not isinstance(sample_id, str) or not sample_id:
                raise DotsDataError(f"{label} 缺少样本 id")
            if sample_id not in raw_by_id:
                raise DotsDataError(f"{label} 的样本 {sample_id!r} 不在自拍数据集 {name} 中")
            if sample_id in seen_ids:
                raise DotsDataError(f"{label} 的样本 {sample_id} 重复标注")
            raw = raw_by_id[sample_id]
            original_name = str(raw.get("original_name") or sample_id)
            label = f"{label}（{sample_id}）"
            width = int(raw["width"])
            height = int(raw["height"])
            if width <= 0 or height <= 0:
                raise DotsDataError(f"{label} 的图片宽高无效：{width}×{height}")
            page = item.get("page")
            if not isinstance(page, str) or not page:
                raise DotsDataError(f"{label} 缺少 page（页标识，用于按页划分并防止同页泄漏）")
            if page not in splits:
                raise DotsDataError(
                    f"{label} 的 page={page!r} 未出现在 splits 中",
                    hint="在 splits 中为该页指定 train/val/test",
                )
            split = splits[page]
            if "side" in item:
                side_raw = item.get("side")
                if not isinstance(side_raw, str):
                    raise DotsDataError(f"{label} 的 side 必须是字符串（recto/verso 或留空）")
                side = side_raw.strip().lower()
            else:
                side = _side_from_id(original_name)
            if side not in ("", *SIDE_TOKENS):
                raise DotsDataError(
                    f"{label} 的 side={side!r} 无法识别，只能填 recto、verso 或留空"
                )
            if Path(sample_id).is_absolute() or ".." in Path(sample_id).parts:
                raise DotsDataError(f"{label} 的样本路径不合法：{sample_id}")
            image_path = raw_base / sample_id
            if not image_path.is_file():
                raise DotsDataError(
                    f"{label} 对应的图片文件不存在：{image_path}",
                    hint="图片可能被移走；请重新导入该照片",
                )
            dots_raw = item.get("dots")
            cells_raw = item.get("cells")
            if dots_raw is not None and not isinstance(dots_raw, list):
                raise DotsDataError(f"{label} 的 dots 必须是凸点框数组")
            if cells_raw is not None and not isinstance(cells_raw, list):
                raise DotsDataError(f"{label} 的 cells 必须是盲符格对象数组")
            dots_list = dots_raw or []
            cells_list = cells_raw or []
            if not dots_list and not cells_list:
                raise DotsDataError(f"{label} 没有任何标注：dots 或 cells 至少填写一项")
            cells: list[dict[str, Any]] = []
            for cell_index, raw_cell in enumerate(cells_list):
                cells.append(
                    _check_selfshot_cell(
                        raw_cell,
                        f"{label} 第 {cell_index + 1} 个盲符格",
                        width,
                        height,
                    )
                )
            dots: list[list[float]] = []
            if dots_list:
                for dot_index, raw_box in enumerate(dots_list):
                    dots.append(
                        _parse_box(
                            raw_box,
                            width,
                            height,
                            f"{label} 第 {dot_index + 1} 个 dots 凸点框",
                        )
                    )
            else:
                # 只填 cells 时，凸点框就是所有 masks 中取值为 1 的六点位框。
                dots = [
                    [float(value) for value in slot["box"]]
                    for cell in cells
                    for slot in cell["slots"]
                    if slot["present"]
                ]
                for dot_index, box in enumerate(dots, start=1):
                    _parse_box(
                        box, width, height, f"{label} 由 cells 展开的第 {dot_index} 个凸点框"
                    )
            if not dots:
                raise DotsDataError(f"{label} 的 cells 中没有任何凸起槽位，无法生成凸点标注")
            if cells and dots_list:
                coverage_errors = _dot_coverage_errors(sample_id, cells, dots)
                if coverage_errors:
                    raise DotsDataError("；".join(coverage_errors))
            records.append(
                {
                    "id": sample_id,
                    "original_name": original_name,
                    "page": page,
                    "side": side,
                    "split": split,
                    "width": width,
                    "height": height,
                    "dots": dots,
                    "cells": cells,
                }
            )
            seen_ids.add(sample_id)
        except DotsDataError as exc:
            errors.append(str(exc))
    if errors:
        raise DotsDataError(
            f"自拍标注检查未通过，共 {len(errors)} 个问题：\n"
            + "\n".join(f"- {message}" for message in errors),
            hint="修正标注后重新运行 build_selfshot_dataset（或 odp dots selfshot-build）；本次未写入派生数据集",
        )
    records.sort(key=lambda record: record["id"])
    assignments = {record["id"]: record["split"] for record in records}
    pages_used: dict[str, str] = {}
    for record in records:
        pages_used.setdefault(record["page"], record["split"])
    dot_boxes_by_id = {record["id"]: record["dots"] for record in records}
    page_by_id = {record["id"]: record["page"] for record in records}
    side_by_id = {record["id"]: record["side"] for record in records}
    backside_samples = [
        Sample(record["id"], record["width"], record["height"], "labeled", ()) for record in records
    ]
    backside = _mirror_backside_check(
        backside_samples,
        dot_boxes_by_id,
        page_by_id=page_by_id,
        side_by_id=side_by_id,
    )
    for record in records:
        record["backside"] = backside["per_sample"].get(
            record["id"],
            {"backside_overlap": 0, "backside_ratio": 0.0},
        )
    backside_summary = {key: value for key, value in backside.items() if key != "per_sample"}
    samples = [
        Sample(
            record["id"],
            record["width"],
            record["height"],
            "labeled",
            tuple(_dot_objects(record)),
        )
        for record in records
    ]
    counts: dict[str, dict[str, int]] = {}
    for part in SELF_SHOT_SPLITS:
        members = [sample for sample in samples if assignments[sample.id] == part]
        if members:
            counts[part] = {
                "samples": len(members),
                "objects": sum(len(sample.objects) for sample in members),
            }
    out = processed_dir(name)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=f".{name}-", dir=out.parent))
    total_cells = sum(len(record["cells"]) for record in records)
    total_dots = sum(len(record["dots"]) for record in records)
    try:
        write_jsonl(
            tmp / "manifest.jsonl",
            (sample.to_dict() for sample in samples),
        )
        write_json(
            tmp / "split.json",
            {
                "dataset": name,
                "method": "manual",
                "source_dataset": name,
                "assignments": assignments,
                "counts": counts,
                "classes": {"dot": total_dots},
                "pages": pages_used,
                "notes": [
                    f"由人工标注按页划分为 {len(records)} 张图片；同一页的正反面必须位于同一划分。",
                    "凸点框可由 dots 直接指定，或由 cells 的六点位 mask 展开；二者同时给出时会核对漏点/多点。",
                    "背面干扰检查按同页正反面凸点镜像投影的最近邻重叠给出几何风险提示，只记录不改标注。",
                ],
            },
        )
        write_json(
            tmp / "image_sources.json",
            {sample_id: (raw_base / sample_id).resolve().as_posix() for sample_id in assignments},
        )
        write_jsonl(tmp / "dots_cells.jsonl", records)
        yolo_dir = tmp / "yolo"
        for part in SELF_SHOT_SPLITS:
            members = [record for record in records if record["split"] == part]
            if not members:
                continue
            (yolo_dir / "images" / part).mkdir(parents=True, exist_ok=True)
            (yolo_dir / "labels" / part).mkdir(parents=True, exist_ok=True)
            for record in members:
                sample_id = record["id"]
                image_src = raw_base / sample_id
                image_dst = yolo_dir / "images" / part / sample_id
                image_dst.parent.mkdir(parents=True, exist_ok=True)
                link_or_copy(image_src, image_dst)
                label_path = yolo_dir / "labels" / part / Path(sample_id).with_suffix(".txt")
                label_path.parent.mkdir(parents=True, exist_ok=True)
                _write_yolo_labels(record, label_path)
        replace_dir(tmp, out)
        data = {
            "path": (out / "yolo").resolve().as_posix(),
            "train": "images/train",
            "val": "images/val",
            "test": "images/test",
            "names": list(DOT_CLASSES),
            "nc": 1,
        }
        write_yaml(
            out / "yolo" / "data.yaml",
            data,
            header=f"YOLO 训练配置：{name}，自拍人工标注凸点数据集（单类 dot）",
        )
        write_json(
            out / "derive.json",
            {
                "name": name,
                "source": "selfshot",
                "raw_dataset": name,
                "annotations": annotations_path.name,
                "samples": len(records),
                "cells": total_cells,
                "dots": total_dots,
                "counts": counts,
                "pages": pages_used,
                "unannotated": len(raw_rows) - len(records),
                "backside": backside_summary,
                "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            },
        )
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return {
        "name": name,
        "source": "selfshot",
        "annotations": annotations_path.as_posix(),
        "samples": len(records),
        "cells": total_cells,
        "dots": total_dots,
        "counts": counts,
        "pages": pages_used,
        "unannotated": len(raw_rows) - len(records),
        "backside": backside_summary,
    }


def import_selfshot(source: Path, name: str) -> dict[str, Any]:
    """导入手机自拍图片，登记到 ``data/raw/selfshot/<name>/`` 并生成标注模板。

    自拍图按哈希命名只复制一次，在 ``manifest.jsonl`` 与 ``metadata.json`` 里登记
    宽高、哈希、原始文件名与导入时间。导入后不改动文件内容；首次导入会写出
    ``annotations.template.json`` 供人工标注凸点/盲符格与页面划分，标注完成后通过
    ``build_selfshot_dataset`` 转换为 YOLO 数据集。重复图片会被跳过。
    """
    check_name(name)
    source_dir = Path(source)
    if not source_dir.is_dir():
        raise DotsDataError(f"自拍图片目录不存在：{source_dir}", hint="请选择包含手机照片的文件夹")
    out = _selfshot_raw_dir(name)
    images_dir = out / "images"
    images_dir.mkdir(parents=True, exist_ok=True)
    existing_rows: list[dict[str, Any]] = []
    manifest_path = out / "manifest.jsonl"
    if manifest_path.is_file():
        existing_rows = read_jsonl(manifest_path)
    known_hash = {str(row.get("sha256")) for row in existing_rows}
    imported: list[dict[str, Any]] = []
    skipped = 0
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    for path in sorted(source_dir.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in IMAGE_SUFFIXES:
            continue
        data = path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if digest in known_hash:
            skipped += 1
            continue
        image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            skipped += 1
            continue
        height, width = image.shape[:2]
        relative = path.relative_to(source_dir).as_posix()
        safe_name = hashlib.sha256(f"{relative}|{digest}".encode()).hexdigest()[:16]
        dest = images_dir / f"{safe_name}{path.suffix.lower()}"
        atomic_write_bytes(dest, data)
        row = {
            "id": f"images/{dest.name}",
            "original_name": relative,
            "sha256": digest,
            "width": int(width),
            "height": int(height),
            "imported_at": now,
            "status": "unlabeled",
        }
        imported.append(row)
        existing_rows.append(row)
        known_hash.add(digest)
    write_jsonl(manifest_path, existing_rows)
    template_path = out / "annotations.template.json"
    template_created = False
    if not template_path.exists():
        write_json(template_path, selfshot_annotation_template(name))
        template_created = True
    write_json(
        out / "metadata.json",
        {
            "name": name,
            "updated_at": now,
            "images": len(existing_rows),
            "new_imported": len(imported),
            "skipped": skipped,
            "note": (
                "自拍图片作为原始数据保存；请人工填写标注（dots 或 cells）并配置 splits 后，"
                "另存为 annotations.json，再执行 odp dots selfshot-build --name 数据集名。"
            ),
        },
    )
    return {
        "name": name,
        "directory": out.as_posix(),
        "imported": len(imported),
        "skipped": skipped,
        "total": len(existing_rows),
        "template": template_path.as_posix(),
        "template_created": template_created,
    }
