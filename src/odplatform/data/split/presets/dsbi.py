"""DSBI 官方划分：仓库根目录的 train.txt / test.txt，训练页内再按页留出验证集。

原始清单已被复制到 data/raw/dsbi/splits/train.txt 与 test.txt。清单里写的是相对于 data/ 的
页面路径（如 Massage\\M+1.jpg）；样本清单里则是逐张的侧面图（如 Massage/M+1+recto.jpg）。
两者通过“书目录/页面主干”对应，保证同一页的正反面一起进同一个集合。
"""

from pathlib import Path, PurePosixPath
from typing import Any

from odplatform.data.core.model import Sample
from odplatform.data.split.errors import SplitError
from odplatform.data.split.registry import PRESETS

# 在 26 页官方训练页内固定留出的验证页：四本书各留出靠后的页面，共 6 页（12 张侧面图）。
VAL_PAGES = (
    "Massage/M+9",
    "Massage/M+10",
    "Math/math+9",
    "Math/math+10",
    "Ordinary Printed Document/OPD+3",
    "Shaver Yang Fengting/SYF+5",
)


@PRESETS.register("dsbi", description="DSBI 官方 26/88 页清单，训练页内留 6 页做验证")
def assign_dsbi(
    samples: list[Sample],
    provenance: dict[str, dict[str, Any]],
    raw_dir: Path,
) -> tuple[dict[str, str], list[str]]:
    """按 DSBI 官方清单与固定验证页，为每条样本指定 train/val/test。"""
    train_pages = _read_pages(raw_dir / "splits" / "train.txt", "训练")
    test_pages = _read_pages(raw_dir / "splits" / "test.txt", "测试")
    both = sorted(train_pages & test_pages)
    if both:
        raise SplitError(
            f"官方训练清单和测试清单有 {len(both)} 页重复：{'、'.join(both[:5])}",
            hint="两份清单必须是互斥的页面；检查 data/raw/dsbi/splits/ 下的文件是否对应正确",
        )
    missing_val = [page for page in VAL_PAGES if page not in train_pages]
    if missing_val:
        raise SplitError(
            f"验证页不在官方训练清单里：{'、'.join(missing_val)}",
            hint="检查 presets/dsbi.py 的 VAL_PAGES 或官方 train.txt 是否被改动",
        )

    page_of: dict[str, str] = {}
    for sample in samples:
        meta = provenance.get(sample.id) or {}
        book, page = meta.get("book"), meta.get("page")
        if not isinstance(book, str) or not isinstance(page, str) or not book or not page:
            raise SplitError(
                f"样本 {sample.id} 缺少追溯信息 book/page，无法按页划分",
                hint="先执行 odp data convert 重新生成 provenance.jsonl",
            )
        page_of[sample.id] = f"{book}/{page}"

    known = set(page_of.values())
    expected = train_pages | test_pages
    missing = sorted(expected - known)
    extra = sorted(known - expected)
    if missing:
        raise SplitError(
            f"官方清单里有 {len(missing)} 页在样本清单中找不到：{'、'.join(missing[:5])}",
            hint="确认 data/raw/dsbi 与官方清单是同一版本，然后重新执行 odp data convert dsbi --to yolo",
        )
    if extra:
        raise SplitError(
            f"样本清单里有 {len(extra)} 页不在官方清单里：{'、'.join(extra[:5])}",
            hint="检查 data/raw/dsbi/splits/ 下的清单是否完整",
        )

    val_pages = set(VAL_PAGES)
    assignments: dict[str, str] = {}
    for sample in samples:
        page = page_of[sample.id]
        if page in test_pages:
            split = "test"
        elif page in val_pages:
            split = "val"
        else:
            split = "train"
        assignments[sample.id] = split

    notes = [
        "官方清单共 26 页训练、88 页测试；训练页内固定留出 6 页验证："
        "Massage M+9/M+10、Math math+9/math+10、OPD OPD+3、SYF SYF+5，"
        "同一页的 recto/verso 始终在同一个集合。",
        "官方 test 中包含与训练集同书但不同页的页面（Massage、Math、OPD、SYF），"
        "以及 3 本训练时未见的书（Fundamentals of Massage、Ninth Grade Chinese Book 1/2）；"
        "这是按页面的官方划分，不是严格按整本书隔离。",
    ]
    return assignments, notes


def _read_pages(path: Path, label: str) -> set[str]:
    """读一份官方页面清单，返回“书目录/页面主干”的集合。"""
    if not path.is_file():
        raise SplitError(
            f"找不到 DSBI 官方{label}清单：{path}",
            hint="把 DSBI 仓库根目录的 train.txt、test.txt 复制到 data/raw/dsbi/splits/",
        )
    pages: set[str] = set()
    for number, raw in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        rel = line.replace("\\", "/")
        while rel.startswith("./"):
            rel = rel[2:]
        page = PurePosixPath(rel).with_suffix("").as_posix()
        if not page or "/" not in page:
            raise SplitError(
                f"{path} 第 {number} 行格式不对：{raw!r}",
                hint="清单每行应当像 Massage\\M+1.jpg 这样，包含书目录与页面文件名",
            )
        if page in pages:
            raise SplitError(
                f"{path} 第 {number} 行重复列出页面：{line}",
                hint="每页只写一次，删掉重复行",
            )
        pages.add(page)
    if not pages:
        raise SplitError(f"{path} 是空的", hint="检查官方清单文件是否复制完整")
    return pages
