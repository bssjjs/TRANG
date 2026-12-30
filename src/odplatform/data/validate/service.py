"""数据质检服务（odp data check）。

读样本清单、划分记录、来源追溯与 YOLO 训练目录，逐项核对图像、标注与类别分布；
所有发现写进运行目录的 report.json / report.md，并保存若干张叠加框图供人工抽查。
数据本身的问题不算命令异常：它们进报告，由调用方决定是否返回非零退出码；
缺少样本清单、划分记录这类“还没做准备步骤”的情况才直接报 CheckError。
"""

from __future__ import annotations

import hashlib
import logging
import math
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps, ImageStat

from odplatform.common.fileio import atomic_write_text, read_json, read_jsonl, read_yaml, write_json
from odplatform.common.paths import processed_dir
from odplatform.common.run import Run
from odplatform.data.core.config import DatasetConfig
from odplatform.data.core.manifest import MANIFEST, read_manifest
from odplatform.data.core.model import Sample
from odplatform.data.validate.errors import CheckError
from odplatform.data.validate.report import CheckReport, Finding, render_markdown
from odplatform.data.validate.visuals import render_overlays

logger = logging.getLogger(__name__)

SPLITS = ("train", "val", "test")
SPLIT_TEXT = {"train": "训练集", "val": "验证集", "test": "测试集"}
PROVENANCE = "provenance.jsonl"
SPLIT_JSON = "split.json"
YOLO_DIR = "yolo"
SMALL_SIDE = 16  # 短边小于 16 像素算小目标
TOO_SMALL_SIDE = 32  # 宽或高小于 32 像素的图像无法正常训练
BOX_TOLERANCE = 0.05  # YOLO 标签坐标往返换算允许的像素误差
IMBALANCE_WARN = 10.0  # 最多/最少类别的框数比达到这个值给出警告
RARE_TRAIN = 10  # 训练集中少于这个框数的类别给出警告
SMALL_RATIO_WARN = 0.2  # 小目标占比超过这个值给出警告
HASH_CHUNK_SIZE = 1024 * 1024  # 计算图片内容指纹时每次读取的字节数
BLANK_STDDEV = 1.0  # 灰度标准差低于该值视为纯色占位图，不参与重复图片比较

SPLIT_NOTES = {
    "dsbi": "按 DSBI 官方清单划分：官方 26 页训练（其中固定留出 6 页做验证）、88 页测试；同一页的正面/背面总在同一集合，同一本书可能跨集合。",
    "angelina": "按 Angelina 官方清单划分：books 169/43、handwritten 22/6、not_braille 44 张全部进训练、uploaded 50 张全部进测试；同一本书或手写组可能跨集合。",
}

# 报告的“检查计数”一栏会读取这些键；先全部填 0，免得模板里出现 KeyError
REPORT_CODES = (
    "image.unreadable",
    "image.dimensions",
    "image.too_small",
    "image.exif_rotated",
    "image.duplicate",
    "label.out_of_bounds",
    "label.unknown_class",
    "label.malformed",
    "label.duplicate",
    "label.missing",
    "label.unexpected",
    "label.empty",
    "label.inconsistent",
    "label.conflict",
    "label.small_targets",
    "split.coverage",
    "split.manifest_mismatch",
    "split.counts",
    "split.classes",
    "split.page_leak",
    "split.book_overlap",
    "split.group_overlap",
    "yolo.data_yaml",
    "yolo.missing_image",
    "yolo.missing_label",
    "yolo.extra_file",
    "classes.missing",
    "classes.unseen_in_train",
    "classes.imbalance",
    "classes.rare_train",
    "data.unlabeled",
    "data.no_negatives",
)


def check_dataset(cfg: DatasetConfig, run: Run) -> CheckReport:
    """检查数据集的图像、标注、划分与 YOLO 训练目录，写出报告与抽样图。

    Args:
        cfg: 已解析的数据集配置。
        run: 当前运行；报告、抽样图都写在它的运行目录下。

    Returns:
        质检结果摘要；数据层面的问题在 errors/warnings/infos 里，不在这里抛异常。

    Raises:
        CheckError: 缺少样本清单、来源追溯、划分记录或 YOLO 训练目录，无法开始检查。
    """
    processed = processed_dir(cfg.name)
    manifest_path = processed / MANIFEST
    provenance_path = processed / PROVENANCE
    split_path = processed / SPLIT_JSON
    yolo_dir = processed / YOLO_DIR
    data_yaml = yolo_dir / "data.yaml"
    for path, hint in (
        (manifest_path, f"先执行 odp data convert {cfg.name} --to yolo"),
        (provenance_path, f"先执行 odp data convert {cfg.name} --to yolo"),
        (split_path, f"先执行 odp data split {cfg.name}"),
        (yolo_dir, f"先执行 odp data split {cfg.name}"),
        (data_yaml, f"先执行 odp data split {cfg.name}"),
    ):
        if not path.exists():
            raise CheckError(f"找不到质检需要的产物：{path}", hint=hint)

    samples = read_manifest(manifest_path)
    if not samples:
        raise CheckError(f"样本清单是空的：{manifest_path}", hint="重新读取并转换数据集")
    provenance = _read_provenance(provenance_path, samples)
    findings: list[Finding] = []

    def add(level: str, code: str, message: str, sample: str | None = None) -> None:
        findings.append(Finding(level, code, message, sample))

    assignments, notes = _read_split(cfg, split_path, manifest_path, samples, add)
    _check_leakage(samples, provenance, assignments, add)
    _check_data_yaml(cfg, yolo_dir, data_yaml, assignments, add)
    _check_yolo_files(yolo_dir, samples, assignments, add)

    classes = list(cfg.classes)
    class_counts: dict[str, dict[str, int]] = {
        split: {name: 0 for name in classes} for split in ("train", "val", "test", "overall")
    }
    statuses = {status: 0 for status in ("labeled", "no_objects", "unlabeled")}
    split_stats = {
        split: {
            "samples": 0,
            "objects": 0,
            "labeled": 0,
            "no_objects": 0,
            "unlabeled": 0,
            "classes_present": 0,
        }
        for split in SPLITS
    }
    total_objects = 0
    small = 0
    image_sizes: dict[str, int | None] = {
        "count": 0,
        "min_width": None,
        "max_width": None,
        "min_height": None,
        "max_height": None,
    }
    exif_rotated = 0
    fingerprints: dict[str, list[tuple[Sample, Path]]] = defaultdict(list)

    for sample in samples:
        split = assignments.get(sample.id)
        statuses[sample.status] += 1
        total_objects += len(sample.objects)
        if split is not None:
            stats = split_stats[split]
            stats["samples"] += 1
            stats["objects"] += len(sample.objects)
            stats[statuses_key(sample.status)] += 1
        for obj in sample.objects:
            if obj.cls in class_counts["overall"]:
                class_counts["overall"][obj.cls] += 1
                if split is not None:
                    class_counts[split][obj.cls] += 1
            else:
                add(
                    "error",
                    "label.unknown_class",
                    f"样本清单里的类别 {obj.cls!r} 不在配置的类别表中",
                    sample=sample.id,
                )
            if min(obj.box.width, obj.box.height) < SMALL_SIDE:
                small += 1

        if split is None:
            continue
        image_path = yolo_dir / "images" / split / sample.id
        label_path = yolo_dir / "labels" / split / _label_name(sample.id)
        if image_path.is_file():
            width, height, orientation = _image_problem(image_path, sample, add)
            if width is not None and height is not None:
                image_sizes["count"] += 1
                image_sizes["min_width"] = _min(image_sizes["min_width"], width)
                image_sizes["max_width"] = _max(image_sizes["max_width"], width)
                image_sizes["min_height"] = _min(image_sizes["min_height"], height)
                image_sizes["max_height"] = _max(image_sizes["max_height"], height)
                if not _is_featureless(image_path):
                    try:
                        fingerprint = _file_sha256(image_path)
                    except OSError as exc:
                        add(
                            "error",
                            "image.unreadable",
                            f"图像无法读取以计算内容指纹：{image_path}（{type(exc).__name__}: {exc}）",
                            sample=sample.id,
                        )
                    else:
                        fingerprints[fingerprint].append((sample, label_path))
            if orientation not in (None, 1):
                exif_rotated += 1
        _check_label(sample, label_path, classes, add)

    for split in SPLITS:
        split_stats[split]["classes_present"] = sum(
            1 for count in class_counts[split].values() if count > 0
        )
    duplicates = _check_duplicate_images(fingerprints, yolo_dir, classes, add)

    if exif_rotated:
        add(
            "info",
            "image.exif_rotated",
            f"有 {exif_rotated} 张图像带 EXIF 旋转标记；尺寸与标注已按显示方向核对，训练前建议确认是否需要统一转正。",
        )
    ratio = small / total_objects if total_objects else 0.0
    if small:
        message = f"短边小于 {SMALL_SIDE} 像素的小目标 {small} 个，占全部框的 {ratio:.1%}；训练时可关注小目标召回。"
        if ratio > SMALL_RATIO_WARN:
            add("warning", "label.small_targets", message)
        else:
            add("info", "label.small_targets", message)

    nonzero = [
        (name, class_counts["overall"][name])
        for name in classes
        if class_counts["overall"][name] > 0
    ]
    if nonzero:
        most_name, most = max(nonzero, key=lambda item: (item[1], item[0]))
        least_name, least = min(nonzero, key=lambda item: (item[1], item[0]))
        imbalance_ratio = most / least
        imbalance_text = f"{imbalance_ratio:.1f}（{most_name} {most} / {least_name} {least}）"
        if imbalance_ratio >= IMBALANCE_WARN:
            add(
                "warning",
                "classes.imbalance",
                f"类别框数不均衡：最多的是 {most_name}（{most} 个），最少的是 {least_name}（{least} 个），相差 {imbalance_ratio:.1f} 倍。",
            )
    else:
        imbalance_text = "无"

    for name in classes:
        if class_counts["overall"][name] == 0:
            add("warning", "classes.missing", f"整个数据集没有类别 {name} 的标注框。")
    for split in ("val", "test"):
        absent = [
            name
            for name in classes
            if class_counts[split][name] > 0 and class_counts["train"][name] == 0
        ]
        if absent:
            add(
                "warning",
                "classes.unseen_in_train",
                f"{SPLIT_TEXT[split]}有 {len(absent)} 个类别在训练集没有出现：{'、'.join(absent)}；"
                "这些类别在当前模型上无法被学到，报告指标时不要把这类退化只归因于模型。",
            )
    rare = [
        f"{name}（{class_counts['train'][name]}）"
        for name in classes
        if 0 < class_counts["train"][name] < RARE_TRAIN
    ]
    if rare:
        add(
            "warning",
            "classes.rare_train",
            f"训练集有 {len(rare)} 个类别不足 {RARE_TRAIN} 个框：{'、'.join(rare)}；样本太少，模型容易记不住。",
        )
    if statuses["unlabeled"]:
        add(
            "warning",
            "data.unlabeled",
            f"有 {statuses['unlabeled']} 张未标注样本；它们不参与有监督训练，确认不需要标注后可改为无目标或移除。",
        )
    if statuses["no_objects"] == 0:
        add(
            "info",
            "data.no_negatives",
            "数据集没有无目标（no_objects）负样本，训练后模型可能对空白页更容易误检。",
        )

    notes_list = [SPLIT_NOTES.get(cfg.name, "按 split.json 记录的训练/验证/测试集合检查。"), *notes]
    payload, overlays, mosaic = _build_payload(
        cfg,
        run,
        yolo_dir,
        samples,
        assignments,
        findings,
        class_counts,
        statuses,
        split_stats,
        image_sizes,
        exif_rotated,
        duplicates,
        total_objects,
        small,
        ratio,
        imbalance_text,
        notes_list,
    )
    report_json = run.path("report.json")
    report_md = run.path("report.md")
    write_json(report_json, payload)
    atomic_write_text(report_md, render_markdown(payload))
    logger.info(
        "数据 %s 质检完成：错误 %d 个，警告 %d 个，说明 %d 条，报告 %s",
        cfg.name,
        sum(1 for f in findings if f.level == "error"),
        sum(1 for f in findings if f.level == "warning"),
        sum(1 for f in findings if f.level == "info"),
        report_md,
    )
    return CheckReport(
        dataset=cfg.name,
        out_dir=run.dir,
        report_md=report_md,
        report_json=report_json,
        samples_dir=run.dir / "samples",
        errors=tuple(f for f in findings if f.level == "error"),
        warnings=tuple(f for f in findings if f.level == "warning"),
        infos=tuple(f for f in findings if f.level == "info"),
        overlays=tuple(overlays),
        mosaic=mosaic,
    )


def statuses_key(status: str) -> str:
    """统一表示里的状态名恰好也是统计用的键，这里转一下让类型检查更清楚。"""
    return status


def _min(current: int | None, value: int) -> int:
    return value if current is None else min(current, value)


def _max(current: int | None, value: int) -> int:
    return value if current is None else max(current, value)


def _label_name(sample_id: str) -> str:
    """样本 ID 对应的 YOLO 标签相对路径。"""
    return Path(sample_id).with_suffix(".txt").as_posix()


def _file_sha256(path: Path) -> str:
    """流式读取文件并返回 SHA-256 十六进制摘要，避免把大图整张读进内存。"""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(HASH_CHUNK_SIZE):
            digest.update(chunk)
    return digest.hexdigest()


def _is_featureless(path: Path) -> bool:
    """判断图像是否几乎没有任何明暗变化（纯色或空白占位图）。

    这类图片不携带视觉内容，不作为“跨样本重复图片”比较对象：测试夹具、
    上传占位图或误拍空白页常常是同一张纯色图，若参与比较会把无关样本误报为
    同图异标。真正有内容的重复图片仍按字节指纹检查。
    """
    try:
        with Image.open(path) as opened:
            grayscale = ImageOps.grayscale(opened)
            stat = ImageStat.Stat(grayscale)
    except (OSError, ValueError):
        return False
    return len(stat.stddev) == 0 or float(stat.stddev[0]) < BLANK_STDDEV


def _label_signature(
    sample: Sample,
    label_path: Path,
    classes: list[str],
) -> tuple[tuple[int, float, float, float, float], ...] | str | None:
    """把标签文件解析成与空白、行序无关的内容签名。

    Returns:
        "unlabeled" 表示未标注且没有标签文件；元组是解析后的
        （类别编号, x_center, y_center, 宽, 高）列表。标签缺失、畸形、与样本状态
        矛盾或读取失败时返回 None，交由既有逐样本检查报告，跨样本比较跳过该组。
    """
    if sample.status == "unlabeled":
        return None if label_path.exists() else "unlabeled"
    if not label_path.is_file():
        return None
    try:
        text = label_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if sample.status == "no_objects":
        return () if not lines else None
    if not lines:
        return None
    signature: list[tuple[int, float, float, float, float]] = []
    for line in lines:
        parts = line.split()
        if len(parts) != 5:
            return None
        try:
            class_index = int(parts[0])
            xc, yc, bw, bh = (float(value) for value in parts[1:])
        except ValueError:
            return None
        if class_index < 0 or class_index >= len(classes):
            return None
        if not all(math.isfinite(value) for value in (xc, yc, bw, bh)) or bw <= 0 or bh <= 0:
            return None
        signature.append((class_index, xc, yc, bw, bh))
    return tuple(sorted(signature))


def _duplicate_member_text(sample: Sample, label_path: Path, yolo_dir: Path) -> str:
    """写出冲突组里一个样本及其标注文件的位置，便于直接定位。"""
    if sample.status == "unlabeled":
        return f"{sample.id}（未标注，无标签文件）"
    relative = label_path.relative_to(yolo_dir).as_posix()
    return f"{sample.id}（{relative}）"


def _check_duplicate_images(
    fingerprints: dict[str, list[tuple[Sample, Path]]],
    yolo_dir: Path,
    classes: list[str],
    add: Any,
) -> dict[str, int]:
    """按内容指纹检查跨样本重复图片：同图同标警告，同图异标报错。

    Returns:
        实际可比较并报告的重复组统计：``groups`` 为组数、``images`` 为涉及图片数、
        ``conflict_groups`` 为同图异标冲突组数。
    """
    duplicate_groups = sorted(
        ((digest, members) for digest, members in fingerprints.items() if len(members) > 1),
        key=lambda item: sorted(sample.id for sample, _ in item[1]),
    )
    evaluated: list[
        tuple[
            str,
            list[tuple[Sample, Path]],
            list[tuple[tuple[int, float, float, float, float], ...] | str],
        ]
    ] = []
    for digest, members in duplicate_groups:
        ordered = sorted(members, key=lambda item: item[0].id)
        signatures: list[tuple[tuple[int, float, float, float, float], ...] | str] = []
        skip = False
        for sample, label_path in ordered:
            signature = _label_signature(sample, label_path, classes)
            if signature is None:
                skip = True
                break
            signatures.append(signature)
        if skip:
            continue
        evaluated.append((digest, ordered, signatures))

    total_groups = len(evaluated)
    total_images = sum(len(members) for _, members, _ in evaluated)
    conflict_groups = sum(1 for _, _, signatures in evaluated if len(set(signatures)) > 1)
    for number, (digest, members, signatures) in enumerate(evaluated, start=1):
        group_text = (
            f"第 {number}/{total_groups} 组；共 {total_groups} 组、涉及 {total_images} 张图片"
        )
        if len(set(signatures)) > 1:
            details = "、".join(
                _duplicate_member_text(sample, label_path, yolo_dir)
                for sample, label_path in members
            )
            add(
                "error",
                "label.conflict",
                f"同图异标冲突（{group_text}）：{len(members)} 张图片字节完全相同"
                f"（SHA-256 {digest[:12]}…），但标注内容不一致：{details}。",
                sample=members[0][0].id,
            )
        else:
            ids = "、".join(sample.id for sample, _ in members)
            add(
                "warning",
                "image.duplicate",
                f"重复图片（{group_text}）：{len(members)} 张图片字节完全相同"
                f"（SHA-256 {digest[:12]}…），样本：{ids}；标注内容一致。",
                sample=members[0][0].id,
            )
    return {
        "groups": total_groups,
        "images": total_images,
        "conflict_groups": conflict_groups,
    }


def _read_provenance(path: Path, samples: list[Sample]) -> dict[str, dict[str, Any]]:
    """读来源追溯清单，核对它与样本清单一一对应。"""
    rows = read_jsonl(path)
    result: dict[str, dict[str, Any]] = {}
    for row in rows:
        sample_id = row.get("id")
        if not isinstance(sample_id, str) or not sample_id:
            raise CheckError(
                f"来源追溯清单 {path} 有一行缺少有效的 id",
                hint="重新执行 odp data convert 生成 provenance.jsonl",
            )
        if sample_id in result:
            raise CheckError(
                f"来源追溯清单 {path} 里样本 ID 重复：{sample_id}",
                hint="重新执行 odp data convert 生成 provenance.jsonl",
            )
        result[sample_id] = {key: value for key, value in row.items() if key != "id"}
    ids = {sample.id for sample in samples}
    missing = sorted(ids - set(result))
    extra = sorted(set(result) - ids)
    if missing or extra:
        detail = []
        if missing:
            detail.append(f"缺少 {len(missing)} 条（如 {'、'.join(missing[:3])}）")
        if extra:
            detail.append(f"多出 {len(extra)} 条（如 {'、'.join(extra[:3])}）")
        raise CheckError(
            f"来源追溯清单与样本清单不配套：{'，'.join(detail)}",
            hint="样本清单与 provenance.jsonl 必须一一对应，重新执行 odp data convert",
        )
    return result


def _read_split(
    cfg: DatasetConfig,
    split_path: Path,
    manifest_path: Path,
    samples: list[Sample],
    add: Any,
) -> tuple[dict[str, str], list[str]]:
    """读划分记录并核对覆盖、哈希与计数；返回（样本 → 集合，划分记录里的说明）。"""
    try:
        raw = read_json(split_path)
    except Exception as exc:
        raise CheckError(
            f"划分记录无法读取：{split_path}（{exc}）",
            hint=f"重新执行 odp data split {cfg.name}",
        ) from None
    if not isinstance(raw, dict) or not isinstance(raw.get("assignments"), dict):
        raise CheckError(
            f"划分记录格式不对：{split_path}",
            hint=f"重新执行 odp data split {cfg.name}",
        )
    raw_assignments = raw["assignments"]
    if set(raw_assignments) - set(SPLITS):
        unknown = "、".join(sorted(set(raw_assignments) - set(SPLITS)))
        raise CheckError(
            f"划分记录出现非法集合名：{unknown}",
            hint="集合只能是 train、val、test；重新执行 odp data split",
        )
    assignments: dict[str, str] = {}
    for split in SPLITS:
        entries = raw_assignments.get(split, [])
        if not isinstance(entries, list) or not all(isinstance(item, str) for item in entries):
            raise CheckError(
                f"划分记录里 {split} 的样本列表格式不对：{split_path}",
                hint=f"重新执行 odp data split {cfg.name}",
            )
        for sample_id in entries:
            if sample_id in assignments:
                add(
                    "error",
                    "split.coverage",
                    f"样本 {sample_id} 在划分记录里出现了多次（{assignments[sample_id]} 与 {split}），只保留第一次。",
                    sample=sample_id,
                )
                continue
            assignments[sample_id] = split

    ids = {sample.id for sample in samples}
    missing = sorted(ids - set(assignments))
    extra = sorted(set(assignments) - ids)
    if missing:
        add(
            "error",
            "split.coverage",
            f"划分漏掉了 {len(missing)} 条样本（如 {'、'.join(missing[:5])}），这些样本没有参与检查。",
        )
    if extra:
        add(
            "error",
            "split.coverage",
            f"划分记录里有 {len(extra)} 条样本不在当前样本清单中（如 {'、'.join(extra[:5])}）。",
        )
    assignments = {key: value for key, value in assignments.items() if key in ids}

    expected_hash = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    if raw.get("manifest_sha256") != expected_hash:
        add(
            "error",
            "split.manifest_mismatch",
            "划分记录里的 manifest_sha256 与当前样本清单不一致：清单在划分之后被改过，需要重新划分。",
        )

    declared = raw.get("counts")
    if isinstance(declared, dict):
        for split in SPLITS:
            item = declared.get(split)
            actual_samples = sum(1 for value in assignments.values() if value == split)
            actual_objects = sum(
                len(sample.objects) for sample in samples if assignments.get(sample.id) == split
            )
            if (
                not isinstance(item, dict)
                or item.get("samples") != actual_samples
                or item.get("objects") != actual_objects
            ):
                add(
                    "error",
                    "split.counts",
                    f"{SPLIT_TEXT[split]}的计数与当前样本不一致：记录为 {item!r}，实际应为 samples={actual_samples}、objects={actual_objects}。",
                )
    else:
        add("error", "split.counts", "划分记录缺少 counts 统计。")

    recorded_classes = raw.get("classes")
    classes_ok = isinstance(recorded_classes, dict) and all(
        isinstance(recorded_classes.get(split), dict)
        and set(recorded_classes[split]) == set(cfg.classes)
        for split in SPLITS
    )
    if not classes_ok:
        add(
            "error",
            "split.classes",
            "划分记录里的类别表与配置不一致；修改类别表后需要重新划分。",
        )

    notes = raw.get("notes") if isinstance(raw.get("notes"), list) else []
    return assignments, [str(note) for note in notes]


def _check_leakage(
    samples: list[Sample],
    provenance: dict[str, dict[str, Any]],
    assignments: dict[str, str],
    add: Any,
) -> None:
    """检查页面泄漏（错误）与同书/同组跨集合（警告）。"""
    pages: dict[str, set[str]] = defaultdict(set)
    groups: dict[tuple[str, str], set[str]] = defaultdict(set)
    for sample in samples:
        split = assignments.get(sample.id)
        if split is None:
            continue
        meta = provenance.get(sample.id) or {}
        book, page = meta.get("book"), meta.get("page")
        if isinstance(book, str) and book and isinstance(page, str) and page:
            pages[f"{book}/{page}"].add(split)
            groups[("book", book)].add(split)
        group = meta.get("group")
        if isinstance(group, str) and group:
            groups[("group", group)].add(split)
    for page in sorted(pages):
        values = pages[page]
        if len(values) > 1:
            add(
                "error",
                "split.page_leak",
                f"同一页的图片被分到了不同集合：{page}（{'、'.join(sorted(values))}），训练会看到测试页。",
                sample=page,
            )
    for (kind, name), values in sorted(groups.items()):
        if len(values) > 1:
            code = "split.book_overlap" if kind == "book" else "split.group_overlap"
            label = "书" if kind == "book" else "分组"
            message = f"{label}“{name}”同时出现在 {'、'.join(sorted(values))}；" + (
                "这是官方按页划分时已知的情况，保留原划分并提示。"
                if kind == "book"
                else "请确认这种按图/按组划分是否符合实验预期。"
            )
            add("warning", code, message)


def _check_data_yaml(
    cfg: DatasetConfig,
    yolo_dir: Path,
    data_yaml: Path,
    assignments: dict[str, str],
    add: Any,
) -> None:
    """核对 data.yaml 的路径、类别与 train/val/test 指向。"""
    try:
        data = read_yaml(data_yaml)
    except Exception as exc:
        add("error", "yolo.data_yaml", f"data.yaml 无法读取：{data_yaml}（{exc}）")
        return
    if not isinstance(data, dict):
        add("error", "yolo.data_yaml", f"data.yaml 的内容不是映射：{data_yaml}")
        return
    raw_path = data.get("path")
    if not isinstance(raw_path, str) or not raw_path.strip():
        add("error", "yolo.data_yaml", "data.yaml 缺少 path（训练目录）。")
    else:
        candidate = Path(raw_path)
        actual = (
            candidate.resolve() if candidate.is_absolute() else (yolo_dir / candidate).resolve()
        )
        if actual != yolo_dir.resolve():
            add(
                "error",
                "yolo.data_yaml",
                f"data.yaml 的 path 指向 {raw_path}，与当前 YOLO 目录 {yolo_dir} 不一致；"
                "工作区搬动后需要重新执行 odp data split。",
            )
    names = data.get("names")
    normalized: list[Any] | None = None
    if isinstance(names, list):
        normalized = names
    elif isinstance(names, dict):
        try:
            normalized = [names[index] for index in range(len(names))]
        except KeyError:
            normalized = None
    if normalized != list(cfg.classes):
        add(
            "error",
            "yolo.data_yaml",
            f"data.yaml 的 names 与配置类别表不一致：应为 {len(cfg.classes)} 个类别，"
            f"实际是 {'、'.join(map(str, normalized or [])) or '空或格式不对'}。",
        )
    if data.get("nc") != len(cfg.classes):
        add(
            "error",
            "yolo.data_yaml",
            f"data.yaml 的 nc 是 {data.get('nc')!r}，应为 {len(cfg.classes)}。",
        )
    present = set(assignments.values())
    for split in SPLITS:
        if split not in data:
            if split == "test" and "test" not in present:
                continue
            add("error", "yolo.data_yaml", f"data.yaml 缺少 {split} 项。")
            continue
        value = data[split]
        if not isinstance(value, str) or not value:
            add("error", "yolo.data_yaml", f"data.yaml 的 {split} 应当是一个路径字符串。")
            continue
        candidate = Path(value)
        actual = (
            candidate.resolve() if candidate.is_absolute() else (yolo_dir / candidate).resolve()
        )
        expected = (yolo_dir / "images" / split).resolve()
        if actual != expected:
            add(
                "error",
                "yolo.data_yaml",
                f"data.yaml 的 {split} 指向 {value}，应为 images/{split}。",
            )


def _check_yolo_files(
    yolo_dir: Path,
    samples: list[Sample],
    assignments: dict[str, str],
    add: Any,
) -> None:
    """核对 YOLO images/labels 下的文件是否与样本清单、划分集合一一对应。"""
    expected: dict[str, dict[str, set[str]]] = {
        split: {"images": set(), "labels": set()} for split in SPLITS
    }
    for sample in samples:
        split = assignments.get(sample.id)
        if split is None:
            continue
        expected[split]["images"].add(sample.id)
        if sample.status != "unlabeled":
            expected[split]["labels"].add(_label_name(sample.id))
    for split in SPLITS:
        for kind, code_missing in (
            ("images", "yolo.missing_image"),
            ("labels", "yolo.missing_label"),
        ):
            folder = yolo_dir / kind / split
            actual = (
                {
                    path.relative_to(folder).as_posix()
                    for path in folder.rglob("*")
                    if path.is_file()
                }
                if folder.is_dir()
                else set()
            )
            for rel in sorted(expected[split][kind] - actual):
                label = "图像" if kind == "images" else "标注"
                add(
                    "error",
                    code_missing,
                    f"YOLO {kind}/{split} 缺少{label}：{rel}",
                    sample=rel,
                )
            for rel in sorted(actual - expected[split][kind]):
                add(
                    "error",
                    "yolo.extra_file",
                    f"YOLO {kind}/{split} 里有样本清单之外的文件：{rel}",
                    sample=rel,
                )
    for kind in ("images", "labels"):
        base = yolo_dir / kind
        if not base.is_dir():
            continue
        for entry in sorted(base.iterdir()):
            if entry.is_dir() and entry.name in SPLITS:
                continue
            if entry.is_dir():
                extras = [
                    path.relative_to(base).as_posix() for path in entry.rglob("*") if path.is_file()
                ]
            else:
                extras = [entry.relative_to(base).as_posix()]
            for rel in extras:
                add(
                    "error",
                    "yolo.extra_file",
                    f"YOLO {kind} 目录里有未登记的集合或文件：{rel}",
                    sample=rel,
                )


def _image_problem(
    image_path: Path,
    sample: Sample,
    add: Any,
) -> tuple[int | None, int | None, int | None]:
    """读取图像并核对尺寸；返回（显示方向宽、高、EXIF 方向）。"""
    try:
        with Image.open(image_path) as opened:
            opened.load()
            orientation = opened.getexif().get(274, 1)
            display = ImageOps.exif_transpose(opened)
            width, height = display.size
    except Exception as exc:
        add(
            "error",
            "image.unreadable",
            f"图像无法读取：{image_path}（{type(exc).__name__}: {exc}）",
            sample=sample.id,
        )
        return None, None, None
    if (width, height) != (sample.width, sample.height):
        add(
            "error",
            "image.dimensions",
            f"图像尺寸与样本清单不一致：清单为 {sample.width}×{sample.height}，实际（按显示方向）为 {width}×{height}。",
            sample=sample.id,
        )
    if width < TOO_SMALL_SIDE or height < TOO_SMALL_SIDE:
        add(
            "error",
            "image.too_small",
            f"图像尺寸过小：{width}×{height}，宽或高小于 {TOO_SMALL_SIDE} 像素无法正常训练。",
            sample=sample.id,
        )
    return width, height, orientation


def _check_label(
    sample: Sample,
    label_path: Path,
    classes: list[str],
    add: Any,
) -> None:
    """检查一个样本的 YOLO 标签文件，并与样本清单里的目标核对。"""
    if sample.status == "unlabeled":
        if label_path.exists():
            add(
                "error",
                "label.unexpected",
                f"未标注样本不应该有标签文件：{label_path.name}",
                sample=sample.id,
            )
        return
    if not label_path.is_file():
        add(
            "error",
            "label.missing",
            f"缺少标签文件：{label_path.name}",
            sample=sample.id,
        )
        return
    try:
        text = label_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        add("error", "label.malformed", f"标签文件无法按 UTF-8 读取：{exc}", sample=sample.id)
        return
    nonblank = [
        (number, line.strip())
        for number, line in enumerate(text.splitlines(), start=1)
        if line.strip()
    ]
    if not nonblank and sample.status == "labeled":
        add("error", "label.empty", "样本清单显示有标注，但标签文件是空的。", sample=sample.id)

    parsed: list[tuple[str, float, float, float, float]] = []
    seen: set[tuple[str, float, float, float, float]] = set()
    invalid = False
    width, height = sample.width, sample.height
    for number, line in nonblank:
        parts = line.split()
        if len(parts) != 5:
            add(
                "error",
                "label.malformed",
                f"标签第 {number} 行应有 5 列（类别 x_center y_center 宽 高），实际有 {len(parts)} 列。",
                sample=sample.id,
            )
            invalid = True
            continue
        try:
            class_index = int(parts[0])
            xc, yc, bw, bh = (float(value) for value in parts[1:])
        except ValueError:
            add("error", "label.malformed", f"标签第 {number} 行有不是数字的值。", sample=sample.id)
            invalid = True
            continue
        if class_index < 0 or class_index >= len(classes):
            add(
                "error",
                "label.unknown_class",
                f"标签第 {number} 行的类别编号 {class_index} 超出类别表范围 0–{len(classes) - 1}。",
                sample=sample.id,
            )
            invalid = True
            continue
        if not all(math.isfinite(value) for value in (xc, yc, bw, bh)) or bw <= 0 or bh <= 0:
            add(
                "error",
                "label.malformed",
                f"标签第 {number} 行的框宽高无效（宽 {bw}，高 {bh}）。",
                sample=sample.id,
            )
            invalid = True
            continue
        x1, y1 = (xc - bw / 2) * width, (yc - bh / 2) * height
        x2, y2 = (xc + bw / 2) * width, (yc + bh / 2) * height
        cls = classes[class_index]
        key = (cls, round(x1, 2), round(y1, 2), round(x2, 2), round(y2, 2))
        if key in seen:
            add(
                "error",
                "label.duplicate",
                f"标签第 {number} 行与前面的框完全重复（类别 {cls}，坐标 {key[1:]})。",
                sample=sample.id,
            )
        seen.add(key)
        if (
            x1 < -BOX_TOLERANCE
            or y1 < -BOX_TOLERANCE
            or x2 > width + BOX_TOLERANCE
            or y2 > height + BOX_TOLERANCE
        ):
            add(
                "error",
                "label.out_of_bounds",
                f"标签第 {number} 行的框越界：({x1:.2f}, {y1:.2f})–({x2:.2f}, {y2:.2f})，图像为 {width}×{height}。",
                sample=sample.id,
            )
        parsed.append((cls, x1, y1, x2, y2))

    if invalid:
        return
    expected = [(obj.cls, obj.box.x1, obj.box.y1, obj.box.x2, obj.box.y2) for obj in sample.objects]
    if not _boxes_match(expected, parsed):
        add(
            "error",
            "label.inconsistent",
            f"YOLO 标签与样本清单不一致：清单有 {len(expected)} 个框，标签有 {len(parsed)} 个可解析的框；"
            "或某类别的框位置偏差超过 0.05 像素。",
            sample=sample.id,
        )


def _boxes_match(
    expected: list[tuple[str, float, float, float, float]],
    actual: list[tuple[str, float, float, float, float]],
) -> bool:
    """按类别分组后为每个清单框匹配最近的标签框，允许 YOLO 往返的极小误差。

    机器标注里常有大量相邻小框，两个框的左边界可能只差万分之一像素；
    直接对两个列表排序再逐项比较，会因这点浮点误差交换先后而错配。
    逐框寻找最近的未匹配框则不依赖排序，结果更稳定。
    """
    by_expected: dict[str, list[tuple[float, float, float, float]]] = defaultdict(list)
    by_actual: dict[str, list[tuple[float, float, float, float]]] = defaultdict(list)
    for cls, x1, y1, x2, y2 in expected:
        by_expected[cls].append((x1, y1, x2, y2))
    for cls, x1, y1, x2, y2 in actual:
        by_actual[cls].append((x1, y1, x2, y2))
    if set(by_expected) != set(by_actual):
        return False
    for cls, wanted in by_expected.items():
        remaining = list(by_actual[cls])
        if len(wanted) != len(remaining):
            return False
        for left in wanted:
            best_index = -1
            best_diff = BOX_TOLERANCE
            for index, right in enumerate(remaining):
                diff = max(abs(a - b) for a, b in zip(left, right, strict=True))
                if diff <= best_diff:
                    best_index = index
                    best_diff = diff
                    if diff == 0:
                        break
            if best_index < 0:
                return False
            remaining.pop(best_index)
    return True


def _build_payload(
    cfg: DatasetConfig,
    run: Run,
    yolo_dir: Path,
    samples: list[Sample],
    assignments: dict[str, str],
    findings: list[Finding],
    class_counts: dict[str, dict[str, int]],
    statuses: dict[str, int],
    split_stats: dict[str, dict[str, int]],
    image_sizes: dict[str, int | None],
    exif_rotated: int,
    duplicates: dict[str, int],
    total_objects: int,
    small: int,
    small_ratio: float,
    imbalance_text: str,
    notes: list[str],
) -> tuple[dict[str, Any], list[Path], Path | None]:
    """组装 report.json 的内容，并生成抽样叠加图。"""
    samples_dir = run.path("samples")
    mosaic_path = run.path("overlay_mosaic.jpg")
    overlay_info, mosaic = render_overlays(
        samples,
        assignments,
        source_root=yolo_dir / "images",
        samples_dir=samples_dir,
        mosaic_path=mosaic_path,
    )
    overlay_paths = [run.dir / item["file"] for item in overlay_info]
    counts = {code: 0 for code in REPORT_CODES}
    counts.update(Counter(finding.code for finding in findings))
    summary: dict[str, Any] = {
        "samples": len(samples),
        "objects": total_objects,
        "classes": len(cfg.classes),
        "statuses": statuses,
        "errors": sum(1 for finding in findings if finding.level == "error"),
        "warnings": sum(1 for finding in findings if finding.level == "warning"),
        "infos": sum(1 for finding in findings if finding.level == "info"),
        "boxes": {
            "small": small,
            "small_ratio": round(small_ratio, 4),
            "small_threshold": SMALL_SIDE,
        },
        "imbalance_text": imbalance_text,
        "image_sizes": image_sizes,
        "exif_rotated": exif_rotated,
        "duplicates": duplicates,
        "counts": counts,
    }
    payload: dict[str, Any] = {
        "dataset": cfg.name,
        "run": run.ref,
        "summary": summary,
        "splits": split_stats,
        "classes": list(cfg.classes),
        "class_counts": class_counts,
        "notes": notes,
        "findings": [finding.to_dict() for finding in findings],
        "overlays": overlay_info,
        "mosaic": mosaic_path.name if mosaic is not None else None,
    }
    return payload, overlay_paths, mosaic
