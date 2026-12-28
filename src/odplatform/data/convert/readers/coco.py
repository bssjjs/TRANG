"""COCO 读取器：一个 JSON 管很多张图。

标准位置是 images/ 放图片、annotations.json 放标注；也认 Roboflow 的 train/_annotations.coco.json、
官方 COCO 的 train2017/ + annotations/instances_train2017.json，以及外面再多套一层文件夹的摆法。
图片按 scan.py 的规则自动扫描、算身份；JSON 里的 file_name 依次按“JSON 所在目录、扫描根目录、
JSON 文件名里的划分名（train2017、val2017 等）、唯一的文件名”配到扫描到的图片，分不清就报错。

bbox 是左上角加宽高；iscrowd 记成 crowd；segmentation 的多边形记成 polygons（RLE 轮廓暂不读）；
keypoints 展平存成 (x, y, v)。JSON 里列了但没有任何标注的图片是“无目标”；图片不在任何 JSON 里的
按配置的 missing_label 解释。标注里声明的尺寸与图片对不上、类别不在 categories 里、bbox 不是四个数，
都报 AnnotationError。
"""

from __future__ import annotations

import logging
import math
import re
from pathlib import Path, PurePosixPath
from typing import Any

from odplatform.data.convert.registry import READERS
from odplatform.data.convert.scan import Scan, check_format, identity, scan, source_data
from odplatform.data.core.errors import AnnotationError
from odplatform.data.core.image import align_to_display, read_image_info
from odplatform.data.core.model import Box, Obj, Sample, SourceData

logger = logging.getLogger(__name__)

_COCO_KEYS = ("images", "annotations", "categories")


@READERS.register("coco", description="COCO：一个 JSON 管很多张图，bbox 为左上角加宽高")
def read_coco(src: Path, *, missing_label: str = "unlabeled") -> SourceData:
    """读取 COCO 目录，得到统一表示。

    Args:
        src: 原始数据目录，图片和 JSON 的摆法不限，外面可以多套文件夹。
        missing_label: 图片没有被任何 COCO 标注文件提到时的状态（unlabeled 或 no_objects）。

    Raises:
        AnnotationError: 没有图片，JSON 结构不对，类别表不一致，两份标注争同一张图，
            图片对不上，或者 bbox、轮廓、关键点、类别编号不正确。
    """
    found = scan(src)
    json_files = [p for p in found.others if p.suffix.lower() == ".json"]
    documents = [(path, found.read_json(path)) for path in json_files]
    coco_documents = [(path, data) for path, data in documents if _is_coco_candidate(data)]
    if not coco_documents:
        # 目录里可能有 LabelMe 等其他 JSON；交给统一的提示，说清有几个 .json
        check_format(found, "coco", {}, json_files)
        samples = []
        for sample_id, path in found.images.items():
            info = read_image_info(path)
            samples.append(Sample(sample_id, info.width, info.height, missing_label))
        return source_data(found, samples)

    records: list[tuple[str, str, dict[str, Any], dict[str, str], list[dict[str, Any]]]] = []
    claimed: dict[str, Path] = {}
    category_table: frozenset[str] | None = None
    category_source: Path | None = None

    for path, data in coco_documents:
        where = found.where(path)
        categories, entries = _parse_document(data, where)
        names = frozenset(categories.values())
        if category_table is None:
            category_table, category_source = names, path
        elif names != category_table and category_source is not None:
            other = found.where(category_source)
            raise AnnotationError(
                f"{where} 和 {other} 的类别表不一致：{_difference(names, category_table)}",
                hint="同一批数据只能用一张类别表；检查两个 JSON 的 categories 是否被改过",
            )
        for entry, anns in entries:
            file_name = entry["file_name"]
            sample_id = _resolve_image(found, path, where, file_name)
            if sample_id in claimed:
                raise AnnotationError(
                    f"图片 {sample_id} 有多份 COCO 标注："
                    f"{found.where(claimed[sample_id])}、{where}",
                    hint="一张图片只能保留一份标注：把多余的那份标注或重复的图片移到别处",
                )
            claimed[sample_id] = path
            records.append((sample_id, where, entry, categories, anns))

    by_sample = {record[0]: record for record in records}
    samples: list[Sample] = []
    for sample_id, path in found.images.items():
        info = read_image_info(path)
        record = by_sample.get(sample_id)
        if record is None:
            samples.append(Sample(sample_id, info.width, info.height, missing_label))
            continue
        _, where, entry, categories, annotations = record
        declared = _declared_size(entry, where, entry["file_name"])
        objects = _objects(annotations, categories, where, entry["file_name"])
        objects = align_to_display(objects, declared, info, where)
        status = "labeled" if objects else "no_objects"
        samples.append(Sample(sample_id, info.width, info.height, status, objects))
    return source_data(found, samples)


def _is_coco_candidate(data: Any) -> bool:
    """像不像 COCO 标注：是对象，并且至少提到 images、annotations、categories 之一。

    只认这三个键，避免把同一目录里的 LabelMe JSON（shapes）误当成坏掉的 COCO 文件；
    三个键都写了却缺一个或类型不对的，会在解析时报错，不悄悄跳过。
    """
    return isinstance(data, dict) and any(key in data for key in _COCO_KEYS)


def _id_key(value: Any) -> str:
    """把 JSON 里的图片编号、类别编号统一成字典键；数字和字符串写法都接受。"""
    if isinstance(value, bool) or value is None or isinstance(value, (list, dict)):
        raise ValueError("编号只能是数字或字符串")
    if isinstance(value, float):
        if not value.is_integer():
            raise ValueError("编号只能是整数或字符串")
        return str(int(value))
    if isinstance(value, (int, str)):
        return str(value)
    raise ValueError("编号只能是数字或字符串")


def _parse_document(
    data: Any, where: str
) -> tuple[dict[str, str], list[tuple[dict[str, Any], list[dict[str, Any]]]]]:
    """检查一个 COCO JSON 的骨架，返回类别表和（图片条目、该图的标注列表）。"""
    if not isinstance(data, dict) or any(not isinstance(data.get(k), list) for k in _COCO_KEYS):
        raise AnnotationError(
            f"{where}：不是完整的 COCO 标注（images、annotations、categories 都应是列表）",
            hint="重新导出 COCO 标注，或者对照标准 COCO 格式检查这个文件",
        )
    categories = _categories(data["categories"], where)
    images: dict[str, dict[str, Any]] = {}
    entries: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []
    for index, entry in enumerate(data["images"], start=1):
        if not isinstance(entry, dict):
            raise AnnotationError(f"{where}：第 {index} 个图片条目不是对象")
        if "id" not in entry or "file_name" not in entry:
            raise AnnotationError(
                f"{where}：第 {index} 个图片条目缺少 id 或 file_name",
                hint="COCO 的每个图片条目都要有编号和文件名",
            )
        try:
            key = _id_key(entry["id"])
        except ValueError as exc:
            raise AnnotationError(f"{where}：第 {index} 个图片条目的 id 不对（{exc}）") from None
        if key in images:
            raise AnnotationError(f"{where}：图片 id {entry['id']!r} 出现了两次")
        file_name = entry["file_name"]
        if not isinstance(file_name, str) or not file_name.strip():
            raise AnnotationError(f"{where}：图片 id {entry['id']!r} 的 file_name 不是有效的文件名")
        images[key] = entry
        entries.append((entry, []))
    annotations_by_image: dict[str, list[dict[str, Any]]] = {key: [] for key in images}
    for index, annotation in enumerate(data["annotations"], start=1):
        label = _annotation_label(annotation, index)
        if not isinstance(annotation, dict):
            raise AnnotationError(f"{where}：第 {index} 个标注不是对象")
        if "image_id" not in annotation or "category_id" not in annotation:
            raise AnnotationError(
                f"{where}：{label} 缺少 image_id 或 category_id",
                hint="每个标注都要说明属于哪张图、哪个类别",
            )
        try:
            image_key = _id_key(annotation["image_id"])
            category_key = _id_key(annotation["category_id"])
        except ValueError as exc:
            raise AnnotationError(f"{where}：{label} 的编号不对（{exc}）") from None
        if image_key not in images:
            raise AnnotationError(
                f"{where}：{label} 的 image_id {annotation['image_id']!r} 不在 images 里",
                hint="检查 annotations 和 images 是不是同一批数据",
            )
        if category_key not in categories:
            raise AnnotationError(
                f"{where}：{label} 的 category_id {annotation['category_id']!r} 不在 categories 里",
                hint="检查 categories 里的类别编号，或者修正标注的 category_id",
            )
        annotations_by_image[image_key].append(annotation)
    result = [(entry, annotations_by_image[_id_key(entry["id"])]) for entry, _ in entries]
    return categories, result


def _categories(raw: list[Any], where: str) -> dict[str, str]:
    """读取类别表：编号 → 类别名。编号和名字都不允许重复。"""
    categories: dict[str, str] = {}
    names: set[str] = set()
    for index, item in enumerate(raw, start=1):
        if not isinstance(item, dict) or "id" not in item or "name" not in item:
            raise AnnotationError(
                f"{where}：第 {index} 个类别缺少 id 或 name",
                hint='COCO 的类别写成 {"id": 编号, "name": "类别名"}',
            )
        try:
            key = _id_key(item["id"])
        except ValueError as exc:
            raise AnnotationError(f"{where}：第 {index} 个类别的 id 不对（{exc}）") from None
        name = item["name"]
        if not isinstance(name, str) or not name.strip():
            raise AnnotationError(f"{where}：类别 id {item['id']!r} 的 name 不是有效的类别名")
        if key in categories:
            raise AnnotationError(f"{where}：类别 id {item['id']!r} 出现了两次")
        if name in names:
            raise AnnotationError(f"{where}：类别名“{name}”出现了两次")
        categories[key] = name
        names.add(name)
    return categories


def _annotation_label(annotation: Any, index: int) -> str:
    """错误提示里用来指代一个标注：有 id 就写 id，没有就写第几个。"""
    if isinstance(annotation, dict) and "id" in annotation:
        return f"标注 {annotation['id']!r}"
    return f"第 {index} 个标注"


def _difference(new: frozenset[str], old: frozenset[str]) -> str:
    """两个类别表差在哪里：分别列出多出来和少掉的类别名。"""
    extra = sorted(new - old)
    missing = sorted(old - new)
    parts = []
    if extra:
        parts.append("多出 " + "、".join(extra))
    if missing:
        parts.append("缺少 " + "、".join(missing))
    return "；".join(parts) or "类别表不同"


def _image_names(found: Scan) -> dict[str, list[str]]:
    """图片文件名 → 样本身份列表，用于文件名唯一时的兜底配对和歧义提示。"""
    by_name: dict[str, list[str]] = {}
    for sample_id in found.images:
        by_name.setdefault(PurePosixPath(sample_id).name, []).append(sample_id)
    return by_name


def _resolve_image(found: Scan, label_path: Path, where: str, file_name: str) -> str:
    """把 COCO 的 file_name 配到一个扫描到的样本身份；分不清或找不到就报错。"""
    fname = file_name.replace("\\", "/")
    if fname.startswith("/") or ".." in PurePosixPath(fname).parts:
        raise AnnotationError(
            f"{where}：图片的 file_name “{file_name}” 应是数据目录里的相对路径",
            hint="改成相对路径，例如 train/a.jpg 或 a.jpg",
        )
    json_dir = label_path.relative_to(found.src).parent

    # 1. 先看 JSON 所在目录：train/_annotations.coco.json 里的 a.jpg 属于 train/a.jpg
    for rel in (json_dir / fname, Path(fname)):
        try:
            candidate = identity(rel)
        except (TypeError, ValueError):
            continue
        if candidate in found.images:
            return candidate

    base = PurePosixPath(fname).name
    # 2. 官方 COCO：instances_train2017.json 配上 train2017/a.jpg（即使外面多套了一层文件夹）
    generic = {"annotations", "annotation", "instances", "instance", "coco", "dataset"}
    tokens = [
        t
        for t in re.findall(r"[a-z0-9]+", PurePosixPath(label_path.name).stem.lower())
        if len(t) >= 3 and t not in generic
    ]
    image_dirs = {
        sample_id: {p.lower() for p in PurePosixPath(sample_id).parts[:-1]}
        for sample_id in found.images
    }
    hinted: list[str] = []
    for sample_id in found.images:
        if PurePosixPath(sample_id).name != base:
            continue
        dirs = image_dirs[sample_id]
        exact = any(token == directory for token in tokens for directory in dirs)
        prefix = any(
            len(token) >= 3
            and any(
                directory.startswith(token) or token.startswith(directory) for directory in dirs
            )
            for token in tokens
        )
        if exact or prefix:
            hinted.append(sample_id)
    if len(hinted) == 1:
        return hinted[0]
    if len(hinted) > 1:
        raise AnnotationError(
            f"{where}：图片“{file_name}”可能对应多张图片：{'、'.join(hinted)}",
            hint="检查 JSON 的 file_name，或者把不同划分的图片放进不同的目录并让文件名唯一",
        )

    # 3. 名字在整个数据里唯一时才按名字兜底；有重名就不猜
    matches = _image_names(found).get(base, [])
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise AnnotationError(
            f"{where}：图片“{file_name}”在目录里有多个同名文件：{'、'.join(matches)}",
            hint="COCO 的 file_name 写完整的相对路径（例如 train/a.jpg），或者改掉重名的文件",
        )
    raise AnnotationError(
        f"{where}：图片“{file_name}”在目录里找不到",
        hint="检查 JSON 里的 file_name 和图片文件名、路径是否一致",
    )


def _declared_size(entry: dict[str, Any], where: str, file_name: str) -> tuple[int, int] | None:
    """图片条目里声明的尺寸；没有写就是不声明（按显示方向理解）。"""
    raw_width, raw_height = entry.get("width"), entry.get("height")
    if raw_width is None or raw_height is None:
        return None
    try:
        width, height = int(raw_width), int(raw_height)
    except (TypeError, ValueError):
        raise AnnotationError(
            f"{where}：图片“{file_name}”的 width、height 不是整数：{raw_width!r}、{raw_height!r}"
        ) from None
    if width <= 0 or height <= 0:
        raise AnnotationError(
            f"{where}：图片“{file_name}”声明的尺寸 {width}×{height} 不合法",
            hint="width、height 应是图片的像素尺寸，必须是正数",
        )
    return width, height


def _objects(
    annotations: list[dict[str, Any]],
    categories: dict[str, str],
    where: str,
    file_name: str,
) -> tuple[Obj, ...]:
    """把一张图的 COCO 标注变成目标列表。"""
    objects: list[Obj] = []
    for index, annotation in enumerate(annotations, start=1):
        label = _annotation_label(annotation, index)
        cls = categories[_id_key(annotation["category_id"])]
        bbox = annotation.get("bbox")
        if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
            raise AnnotationError(
                f"{where}：图片“{file_name}”的{label} bbox 不是四个数",
                hint="COCO 的 bbox 写成 [左上角 x, 左上角 y, 宽, 高]",
            )
        try:
            x, y, width, height = (float(v) for v in bbox)
        except (TypeError, ValueError):
            raise AnnotationError(
                f"{where}：图片“{file_name}”的{label} bbox 里有不是数字的值：{bbox!r}",
                hint="COCO 的 bbox 写成 [左上角 x, 左上角 y, 宽, 高]",
            ) from None
        if not all(math.isfinite(v) for v in (x, y, width, height)):
            raise AnnotationError(
                f"{where}：图片“{file_name}”的{label} bbox 里有无穷大或 NaN：{bbox!r}",
                hint="检查标注坐标是否被写坏",
            )
        box = Box(x, y, x + width, y + height)
        objects.append(
            Obj(
                cls,
                box,
                crowd=bool(annotation.get("iscrowd", False)),
                polygons=_polygons(annotation.get("segmentation"), where, file_name, label),
                keypoints=_keypoints(annotation.get("keypoints"), where, file_name, label),
            )
        )
    return tuple(objects)


def _polygons(raw: Any, where: str, file_name: str, label: str) -> tuple[tuple[float, ...], ...]:
    """把 segmentation 的多边形读成轮廓；RLE（字典）暂不展开，只保留框。"""
    if raw is None or raw == [] or isinstance(raw, dict):
        if isinstance(raw, dict):
            logger.warning(
                "%s：图片“%s”的%s segmentation 是 RLE 轮廓，暂只保留框", where, file_name, label
            )
        return ()
    if not isinstance(raw, (list, tuple)):
        raise AnnotationError(
            f"{where}：图片“{file_name}”的{label} segmentation 应为多边形列表",
            hint="每个多边形写成 [x1, y1, x2, y2, …]，至少三个点",
        )
    # 有的工具把单个多边形写成一层列表 [x1, y1, x2, y2, …]；两种写法都认
    polygon_list = (
        [raw]
        if raw and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in raw)
        else raw
    )
    polygons: list[tuple[float, ...]] = []
    for polygon in polygon_list:
        if not isinstance(polygon, (list, tuple)):
            raise AnnotationError(
                f"{where}：图片“{file_name}”的{label} segmentation 里有多边形不是列表",
                hint="segmentation 写成 [[x1, y1, x2, y2, …], …]",
            )
        try:
            values = tuple(float(v) for v in polygon)
        except (TypeError, ValueError):
            raise AnnotationError(
                f"{where}：图片“{file_name}”的{label} segmentation 里有不是数字的值"
            ) from None
        if len(values) < 6 or len(values) % 2 or not all(math.isfinite(v) for v in values):
            raise AnnotationError(
                f"{where}：图片“{file_name}”的{label} segmentation 里有不完整或无效的多边形",
                hint="每个多边形至少三个点（六个坐标），坐标都是有限数字",
            )
        polygons.append(values)
    return tuple(polygons)


def _keypoints(
    raw: Any, where: str, file_name: str, label: str
) -> tuple[tuple[float, float, int], ...]:
    """把关键点从展平的 [x, y, v, …] 读成 ((x, y, v), …)。"""
    if raw is None or raw == []:
        return ()
    if not isinstance(raw, (list, tuple)):
        raise AnnotationError(
            f"{where}：图片“{file_name}”的{label} keypoints 应为数字列表",
            hint="keypoints 写成 [x1, y1, v1, x2, y2, v2, …]",
        )
    if len(raw) % 3:
        raise AnnotationError(
            f"{where}：图片“{file_name}”的{label} keypoints 个数 {len(raw)} 不是 3 的倍数",
            hint="keypoints 写成 [x1, y1, v1, x2, y2, v2, …]",
        )
    try:
        values = [float(v) for v in raw]
    except (TypeError, ValueError):
        raise AnnotationError(
            f"{where}：图片“{file_name}”的{label} keypoints 里有不是数字的值"
        ) from None
    if not all(math.isfinite(v) for v in values):
        raise AnnotationError(f"{where}：图片“{file_name}”的{label} keypoints 里有无穷大或 NaN")
    triples: list[tuple[float, float, int]] = []
    for start in range(0, len(values), 3):
        x, y, visibility = values[start : start + 3]
        if visibility not in (0.0, 1.0, 2.0):
            raise AnnotationError(
                f"{where}：图片“{file_name}”的{label} 关键点可见性 {visibility:g} 不对",
                hint="COCO 的关键点可见性只能是 0（没标注）、1（遮挡）或 2（可见）",
            )
        triples.append((x, y, int(visibility)))
    return tuple(triples)
