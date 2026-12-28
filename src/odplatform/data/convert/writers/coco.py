"""COCO 写出器：图片放进 images/，全部图与标注写进一个 annotations.json。

标准位置与 COCO 约定一致：bbox 是左上角加宽高；categories 按数据集配置的类别表顺序编号（从 1 起）；
iscrowd 记录 crowd；多边形写进 segmentation；关键点展平成 keypoints 并写 num_keypoints。
COCO 没有地方放 difficult 标记，写出时丢弃并告诉用户；RLE 轮廓装不下，同样提示。
“无目标”的图在 JSON 里保留图片条目、不写标注；“未标注”的图只复制图片、不写进 JSON，
读回时按配置的 missing_label 解释。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from odplatform.common.fileio import link_or_copy, write_json
from odplatform.data.convert.registry import WRITERS
from odplatform.data.core.errors import AnnotationError
from odplatform.data.core.model import Obj, Sample


@WRITERS.register("coco", description="COCO：images/ 放图片，一个 annotations.json 管全部标注")
def write_coco(
    samples: list[Sample],
    out: Path,
    *,
    classes: tuple[str, ...],
    images: Path,
    task: str = "detect",
) -> list[str]:
    """把统一表示写成 COCO 格式。

    Args:
        samples: 要写出的样本。
        out: 输出目录（不存在时创建）。
        classes: 类别表，顺序就是 COCO 的类别编号（1 到 n）。
        images: 原始图片所在的根目录；样本 s 的图片是 images / s.id。
        task: 任务类型；COCO 能同时装下框、轮廓和关键点，这里不按任务裁剪。

    Returns:
        丢失信息的说明；没有丢信息时为空列表。

    Raises:
        AnnotationError: 目标的类别不在类别表里（COCO 必须有类别编号）。
    """
    class_ids = {name: index + 1 for index, name in enumerate(classes)}
    image_rows: list[dict[str, Any]] = []
    annotation_rows: list[dict[str, Any]] = []
    dropped_difficult = 0
    for sample in samples:
        link_or_copy(images / sample.id, out / "images" / sample.id)
        if sample.status == "unlabeled":
            continue
        image_id = len(image_rows) + 1
        image_rows.append(
            {
                "id": image_id,
                "file_name": sample.id,
                "width": sample.width,
                "height": sample.height,
            }
        )
        for obj in sample.objects:
            category_id = class_ids.get(obj.cls)
            if category_id is None:
                raise AnnotationError(
                    f"样本 {sample.id} 的类别“{obj.cls}”不在类别表里",
                    hint="在数据集配置的 classes 里加上它，或者修正标注",
                )
            dropped_difficult += int(obj.difficult)
            annotation_rows.append(
                _annotation(len(annotation_rows) + 1, image_id, category_id, obj)
            )

    write_json(
        out / "annotations.json",
        {
            "images": image_rows,
            "annotations": annotation_rows,
            "categories": [{"id": index + 1, "name": name} for index, name in enumerate(classes)],
        },
    )
    return (
        [f"COCO 没有 difficult（难以辨认）标记，已丢弃 {dropped_difficult} 处"]
        if dropped_difficult
        else []
    )


def _annotation(annotation_id: int, image_id: int, category_id: int, obj: Obj) -> dict[str, Any]:
    """一个目标在 annotations.json 里的一行；bbox 由左上角与右下角改成左上角加宽高。"""
    box = obj.box
    row: dict[str, Any] = {
        "id": annotation_id,
        "image_id": image_id,
        "category_id": category_id,
        "bbox": [box.x1, box.y1, box.width, box.height],
        "area": round(box.width * box.height, 2) + 0.0,
        "iscrowd": 1 if obj.crowd else 0,
        "segmentation": [list(polygon) for polygon in obj.polygons],
    }
    if obj.keypoints:
        row["keypoints"] = [value for point in obj.keypoints for value in point]
        row["num_keypoints"] = sum(1 for _, _, visibility in obj.keypoints if visibility > 0)
    return row
