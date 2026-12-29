"""Angelina 官方划分：各组目录下的 train.txt / val.txt / test.txt。

books、handwritten 各有 train/val，not_braille 只有 train，uploaded 只有 test。
清单里写的是相对组目录的图片路径（如 chudo_derevo_redmi\\xxx.labeled.jpg），
加上“组名/”前缀后正好对应样本 ID。
"""

from pathlib import Path
from typing import Any

from odplatform.data.core.model import Sample
from odplatform.data.split.errors import SplitError
from odplatform.data.split.registry import PRESETS

GROUPS = ("books", "handwritten", "not_braille", "uploaded")
SPLIT_FILES = (("train", "train.txt"), ("val", "val.txt"), ("test", "test.txt"))


@PRESETS.register("angelina", description="Angelina 各组官方 train/val/test 清单")
def assign_angelina(
    samples: list[Sample],
    provenance: dict[str, dict[str, Any]],
    raw_dir: Path,
) -> tuple[dict[str, str], list[str]]:
    """按各组官方清单，为每条样本指定 train/val/test。"""
    known = {sample.id for sample in samples}
    assignments: dict[str, str] = {}
    for group in GROUPS:
        group_dir = raw_dir / group
        found = 0
        for split, filename in SPLIT_FILES:
            path = group_dir / filename
            if not path.is_file():
                continue
            found += 1
            for number, raw in enumerate(
                path.read_text(encoding="utf-8-sig").splitlines(), start=1
            ):
                rel = _clean(raw)
                if not rel:
                    continue
                sample_id = f"{group}/{rel}"
                if sample_id in assignments:
                    raise SplitError(
                        f"官方清单把同一张图放在了两个集合：{sample_id}"
                        f"（{assignments[sample_id]} 和 {split}；{path} 第 {number} 行）",
                        hint="每张图片只能出现在一个集合的清单里，检查各组 txt",
                    )
                if sample_id not in known:
                    raise SplitError(
                        f"{path} 第 {number} 行列出的图片不在样本清单里：{sample_id}",
                        hint="确认 data/raw/angelina 与官方清单是同一版本，然后重新执行 "
                        "odp data convert angelina --to yolo",
                    )
                assignments[sample_id] = split
        if found == 0:
            raise SplitError(
                f"找不到组 {group} 的官方清单（train.txt/val.txt/test.txt）：{group_dir}",
                hint="确认 data/raw/angelina 是从 AngelinaDataset 原样复制的四个组目录",
            )

    missing = sorted(known - set(assignments))
    if missing:
        raise SplitError(
            f"有 {len(missing)} 张图片不在任何官方清单里：{'、'.join(missing[:5])}",
            hint="检查各组 txt 是否完整；本项目的四个组目录必须与官方清单逐项对应",
        )
    notes = [
        "按 Angelina 各组官方清单划分：books 169 train/43 val、handwritten 22 train/6 val、"
        "not_braille 44 train（负样本）、uploaded 50 test；各集合样本 ID 不重叠。",
        "官方在 books 与 handwritten 内部按图片划分 train/val，部分同一本书或目录的图片会同时出现在 "
        "train 和 val；这里保留官方划分，不自行重划。",
    ]
    return assignments, notes


def _clean(raw: str) -> str:
    """把清单行规整成相对组目录的 POSIX 路径；空行与注释返回空串。"""
    line = raw.strip()
    if not line or line.startswith("#"):
        return ""
    rel = line.replace("\\", "/")
    while rel.startswith("./"):
        rel = rel[2:]
    return rel
