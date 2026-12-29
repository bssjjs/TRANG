"""数据划分服务：把样本清单固定分成 train/val/test，并生成可直接训练的 YOLO 目录。

划分记录写在 data/processed/<数据集>/split.json；材料化结果写在 data/processed/<数据集>/yolo/。
材料化时会核对源标注文件是否齐全，但不会改动 data/processed/<数据集>/convert/ 下的任何内容。
"""

from __future__ import annotations

import hashlib
import logging
import shutil
import tempfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from odplatform.common.fileio import (
    link_or_copy,
    read_jsonl,
    replace_dir,
    write_json,
    write_yaml,
)
from odplatform.common.paths import processed_dir, raw_source_dir
from odplatform.data.core.config import DatasetConfig
from odplatform.data.core.manifest import MANIFEST, read_manifest
from odplatform.data.core.model import Sample
from odplatform.data.split.errors import SplitError
from odplatform.data.split.registry import SPLITTERS

logger = logging.getLogger(__name__)

PROVENANCE = "provenance.jsonl"
"""读取器提供的来源追溯清单文件名，和 data/convert/service.py 保持一致。"""

SPLITS = ("train", "val", "test")  # 输出顺序固定，保证报告与文件稳定
SPLIT_JSON = "split.json"
YOLO_DIR = "yolo"


@dataclass(frozen=True)
class SplitResult:
    """一次数据划分的结果。

    Attributes:
        dataset: 数据集名称。
        method: 划分方法名（注册表里的名字）。
        preset: 预置方案名；不是 preset 方法时为 None。
        split_path: split.json 的路径。
        yolo_dir: 材料化后的 YOLO 目录。
        data_yaml: YOLO 训练配置 data.yaml 的路径。
        counts: 各集合的样本数。
        objects: 各集合的标注框数。
        classes: 各集合各类别的框数（包含数量为 0 的类别，键为类别名）。
        manifest_sha256: 生成划分时样本清单的 SHA-256，用于核对划分与清单是否配套。
        notes: 划分说明（官方清单来源、已知限制等）。
    """

    dataset: str
    method: str
    preset: str | None
    split_path: Path
    yolo_dir: Path
    data_yaml: Path
    counts: dict[str, int]
    objects: dict[str, int]
    classes: dict[str, dict[str, int]]
    manifest_sha256: str
    notes: tuple[str, ...]


def split_dataset(cfg: DatasetConfig) -> SplitResult:
    """按数据集配置生成固定划分，材料化成 YOLO 目录，并写入 split.json。

    Args:
        cfg: 已解析的数据集配置；必须包含 split 段。

    Returns:
        本次划分的结果。

    Raises:
        SplitError: 没有配置 split、样本清单或追溯文件不完整、划分结果非法、
            官方清单与样本对不上、或者源标注文件缺失。
    """
    if cfg.split is None:
        raise SplitError(
            f"数据集 {cfg.name} 没有配置 split 段，无法划分",
            hint="在 configs/datasets/"
            + cfg.name
            + ".yaml 里加上 split: {method: preset, preset: 方案名}",
        )
    method_name = cfg.split.method
    preset_name = cfg.split.preset
    method = SPLITTERS.get(method_name)
    if method_name == "preset" and preset_name is None:
        raise SplitError(
            f"数据集 {cfg.name} 的 split.preset 为空",
            hint="在 split 段里写 preset: 方案名，例如 preset: dsbi",
        )

    processed = processed_dir(cfg.name)
    manifest_path = processed / MANIFEST
    provenance_path = processed / PROVENANCE
    if not manifest_path.is_file():
        raise SplitError(
            f"找不到样本清单：{manifest_path}",
            hint=f"先执行 odp data convert {cfg.name} --to yolo",
        )
    if not provenance_path.is_file():
        raise SplitError(
            f"找不到来源追溯清单：{provenance_path}",
            hint=f"先执行 odp data convert {cfg.name} --to yolo 重新生成",
        )
    samples = read_manifest(manifest_path)
    if not samples:
        raise SplitError(f"样本清单是空的：{manifest_path}", hint="重新读取并转换数据集")

    provenance_rows = read_jsonl(provenance_path)
    provenance = _index_provenance(
        provenance_rows, {sample.id for sample in samples}, provenance_path
    )
    raw_dir = raw_source_dir(cfg.name)
    assignments, notes = method(samples, provenance, raw_dir, preset=preset_name)
    assignments = _check_assignments(assignments, samples)
    _check_group_leakage(samples, provenance, assignments)

    manifest_sha256 = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    classes = list(cfg.classes)
    counts, objects, class_counts = _summarize(samples, assignments, classes)
    split_path = processed / SPLIT_JSON
    yolo_dir = processed / YOLO_DIR
    data_yaml = yolo_dir / "data.yaml"

    _materialize_yolo(cfg, processed, assignments, samples, classes)
    payload: dict[str, Any] = {
        "dataset": cfg.name,
        "method": method_name,
        "preset": preset_name,
        "manifest_sha256": manifest_sha256,
        "assignments": {
            split: sorted(sample_id for sample_id, value in assignments.items() if value == split)
            for split in SPLITS
        },
        "counts": {
            split: {"samples": counts[split], "objects": objects[split]} for split in SPLITS
        },
        "classes": class_counts,
        "notes": list(notes),
    }
    write_json(split_path, payload)
    logger.info(
        "数据集 %s 划分完成：训练 %d 张 / 验证 %d 张 / 测试 %d 张",
        cfg.name,
        counts["train"],
        counts["val"],
        counts["test"],
    )
    return SplitResult(
        dataset=cfg.name,
        method=method_name,
        preset=preset_name,
        split_path=split_path,
        yolo_dir=yolo_dir,
        data_yaml=data_yaml,
        counts=counts,
        objects=objects,
        classes=class_counts,
        manifest_sha256=manifest_sha256,
        notes=tuple(notes),
    )


def _index_provenance(
    rows: list[dict[str, Any]],
    sample_ids: set[str],
    path: Path,
) -> dict[str, dict[str, Any]]:
    """把来源追溯行按样本 ID 建索引，并核对它与样本清单一一对应。"""
    result: dict[str, dict[str, Any]] = {}
    for row in rows:
        sample_id = row.get("id")
        if not isinstance(sample_id, str) or not sample_id:
            raise SplitError(
                f"来源追溯清单 {path} 有一行缺少有效的 id",
                hint="重新执行 odp data convert 生成 provenance.jsonl",
            )
        if sample_id in result:
            raise SplitError(
                f"来源追溯清单 {path} 里样本 ID 重复：{sample_id}",
                hint="重新执行 odp data convert 生成 provenance.jsonl",
            )
        result[sample_id] = {key: value for key, value in row.items() if key != "id"}
    missing = sorted(sample_ids - set(result))
    extra = sorted(set(result) - sample_ids)
    if missing:
        raise SplitError(
            f"有 {len(missing)} 条样本缺少来源追溯信息：{'、'.join(missing[:5])}",
            hint="样本清单与 provenance.jsonl 不配套，重新执行 odp data convert",
        )
    if extra:
        raise SplitError(
            f"来源追溯清单里有 {len(extra)} 条记录不在样本清单中：{'、'.join(extra[:5])}",
            hint="样本清单与 provenance.jsonl 不配套，重新执行 odp data convert",
        )
    return result


def _check_assignments(assignments: dict[str, str], samples: list[Sample]) -> dict[str, str]:
    """核对划分覆盖全部样本、每张图恰好一个集合、且集合取值合法。"""
    ids = {sample.id for sample in samples}
    missing = sorted(ids - set(assignments))
    extra = sorted(set(assignments) - ids)
    if missing:
        raise SplitError(
            f"划分漏掉了 {len(missing)} 条样本：{'、'.join(missing[:5])}",
            hint="检查划分方案是否覆盖了全部样本",
        )
    if extra:
        raise SplitError(
            f"划分结果里有 {len(extra)} 条样本不在样本清单中：{'、'.join(extra[:5])}",
            hint="检查划分清单是否与当前数据版本一致",
        )
    bad = sorted({value for value in assignments.values() if value not in SPLITS})
    if bad:
        raise SplitError(
            f"划分结果出现非法集合名：{'、'.join(bad)}",
            hint="集合只能是 train、val、test",
        )
    counts = Counter(assignments.values())
    if counts["train"] == 0:
        raise SplitError("划分后的训练集是空的", hint="检查官方清单或划分规则")
    if counts["val"] == 0:
        raise SplitError("划分后的验证集是空的", hint="检查是否有页面或样本被分到 val")
    return assignments


def _check_group_leakage(
    samples: list[Sample],
    provenance: dict[str, dict[str, Any]],
    assignments: dict[str, str],
) -> None:
    """如果追溯信息带“书/页”，同一页的图必须落在同一个集合，不能跨集合泄漏。"""
    page_splits: dict[str, set[str]] = {}
    for sample in samples:
        meta = provenance.get(sample.id) or {}
        book, page = meta.get("book"), meta.get("page")
        if not isinstance(book, str) or not isinstance(page, str) or not book or not page:
            continue
        page_splits.setdefault(f"{book}/{page}", set()).add(assignments[sample.id])
    leaked = sorted(key for key, values in page_splits.items() if len(values) > 1)
    if leaked:
        raise SplitError(
            f"有 {len(leaked)} 页的图片被拆到了不同集合：{'、'.join(leaked[:5])}",
            hint="同一页的 recto/verso 必须同属一个集合，检查划分规则",
        )


def _summarize(
    samples: list[Sample],
    assignments: dict[str, str],
    classes: list[str],
) -> tuple[dict[str, int], dict[str, int], dict[str, dict[str, int]]]:
    """统计各集合的样本数、框数、每类框数；后两项的键顺序固定为 SPLITS。"""
    counts = {split: 0 for split in SPLITS}
    objects = {split: 0 for split in SPLITS}
    class_counts: dict[str, dict[str, int]] = {
        split: {name: 0 for name in classes} for split in SPLITS
    }
    for sample in samples:
        split = assignments[sample.id]
        counts[split] += 1
        for obj in sample.objects:
            objects[split] += 1
            class_counts[split][obj.cls] = class_counts[split].get(obj.cls, 0) + 1
    return counts, objects, class_counts


def _materialize_yolo(
    cfg: DatasetConfig,
    processed: Path,
    assignments: dict[str, str],
    samples: list[Sample],
    classes: list[str],
) -> None:
    """把 YOLO 格式的图片与标签按集合链接进 yolo/，并写出 data.yaml。"""
    source_root = processed / "convert" / "yolo"
    source_images = source_root / "images"
    source_labels = source_root / "labels"
    classes_path = source_root / "classes.txt"
    if not classes_path.is_file():
        raise SplitError(
            f"找不到源 YOLO 类别表：{classes_path}",
            hint=f"先执行 odp data convert {cfg.name} --to yolo",
        )
    source_classes = [
        line.strip()
        for line in classes_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if source_classes != classes:
        raise SplitError(
            f"源 YOLO 类别表与配置不一致：{classes_path}",
            hint=f"配置里是 {len(classes)} 类，源类别表是 {len(source_classes)} 类；"
            "修改配置后重新执行 convert 与 split",
        )

    yolo_dir = processed / YOLO_DIR
    tmp = Path(tempfile.mkdtemp(prefix=".yolo-", dir=processed))
    try:
        for split in SPLITS:
            members = sorted(
                sample_id for sample_id, value in assignments.items() if value == split
            )
            if not members:
                continue
            by_id = {sample.id: sample for sample in samples}
            for sample_id in members:
                relative = Path(sample_id)
                image_src = source_images / relative
                if not image_src.is_file():
                    raise SplitError(
                        f"找不到样本图片：{image_src}",
                        hint=f"先执行 odp data convert {cfg.name} --to yolo",
                    )
                link_or_copy(image_src, tmp / "images" / split / relative)
                sample = by_id[sample_id]
                if sample.status == "unlabeled":
                    continue
                label_src = source_labels / relative.with_suffix(".txt")
                if not label_src.is_file():
                    raise SplitError(
                        f"样本 {sample.id} 的标注文件不存在：{label_src}",
                        hint=f"先执行 odp data convert {cfg.name} --to yolo",
                    )
                link_or_copy(label_src, tmp / "labels" / split / relative.with_suffix(".txt"))
        replace_dir(tmp, yolo_dir)
    except BaseException:
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)
        raise

    data: dict[str, Any] = {
        "path": yolo_dir.resolve().as_posix(),
        "train": "images/train",
        "val": "images/val",
    }
    if any(value == "test" for value in assignments.values()):
        data["test"] = "images/test"
    data["names"] = classes
    data["nc"] = len(classes)
    write_yaml(
        yolo_dir / "data.yaml",
        data,
        header=f"YOLO 训练配置：{cfg.name}，由 odp data split 生成；path 是本机绝对路径",
    )
