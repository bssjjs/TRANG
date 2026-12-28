"""样本清单 manifest.jsonl：统一表示落盘的形式（ADR 0013）。

一行一个样本，按样本身份排序。排序保证同样的数据总是写出逐字节相同的文件，这是后面计算指纹的前提。
"""

from __future__ import annotations

from collections.abc import Iterable
from itertools import pairwise
from pathlib import Path

from odplatform.common.fileio import read_jsonl, write_jsonl
from odplatform.data.core.model import Sample

MANIFEST = "manifest.jsonl"  # 样本清单的文件名


def write_manifest(path: Path, samples: Iterable[Sample]) -> int:
    """按样本身份排序后，原子地写出样本清单，返回样本数。

    Raises:
        ValueError: 有两个样本的身份相同。样本身份由读取器生成，重复说明读取器有缺陷。
    """
    ordered = sorted(samples, key=lambda s: s.id)
    for prev, cur in pairwise(ordered):  # 排好序之后，重复的身份一定相邻
        if prev.id == cur.id:
            raise ValueError(f"样本身份重复：{cur.id}")
    return write_jsonl(path, (s.to_dict() for s in ordered))


def read_manifest(path: Path) -> list[Sample]:
    """读出样本清单，按文件里的顺序（也就是样本身份的顺序）返回。"""
    return [Sample.from_dict(row) for row in read_jsonl(path)]
