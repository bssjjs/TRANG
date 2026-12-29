"""质检抽样可视化：把标注框画回样本图，并拼成一张预览图。

只用于人工抽查，不进训练；输出用原子写入，避免半张图留在运行目录里。
"""

from __future__ import annotations

import io
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from odplatform.common.fileio import atomic_write_bytes
from odplatform.data.core.model import Sample

SPLITS = ("train", "val", "test")
PALETTE = (
    (230, 57, 70),
    (29, 53, 87),
    (42, 157, 143),
    (233, 196, 106),
    (244, 162, 97),
    (114, 9, 183),
    (0, 150, 199),
    (88, 129, 87),
    (188, 71, 73),
    (70, 130, 180),
    (203, 108, 230),
    (255, 143, 163),
)


def _font(size: int) -> ImageFont.ImageFont:
    """取一个指定字号的默认字体；老版本 Pillow 不支持 size 参数时退回默认字号。"""
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _save_jpeg(path: Path, image: Image.Image) -> None:
    """把图片以 JPEG 原子写入 path。"""
    buffer = io.BytesIO()
    image.convert("RGB").save(buffer, format="JPEG", quality=90)
    atomic_write_bytes(path, buffer.getvalue())


def _color(cls: str) -> tuple[int, int, int]:
    """按类别名稳定地取一个颜色；bNN 按编号取，其他名字按字符和取。"""
    if cls.startswith("b") and cls[1:].isdigit():
        return PALETTE[int(cls[1:]) % len(PALETTE)]
    return PALETTE[sum(ord(char) for char in cls) % len(PALETTE)]


def _pick_samples(
    samples: list[Sample], assignments: dict[str, str], per_split: int
) -> list[tuple[str, Sample]]:
    """每个集合挑：按 ID 第一张有框的、框最多的、框最小的，兼顾普通与极端样本。"""
    picks: list[tuple[str, Sample]] = []
    for split in SPLITS:
        labeled = sorted(
            (
                sample
                for sample in samples
                if assignments.get(sample.id) == split
                and sample.status == "labeled"
                and sample.objects
            ),
            key=lambda sample: sample.id,
        )
        if not labeled:
            continue
        chosen: list[Sample] = [labeled[0]]
        most = min(labeled, key=lambda sample: (-len(sample.objects), sample.id))
        if all(sample.id != most.id for sample in chosen):
            chosen.append(most)
        smallest = min(
            labeled,
            key=lambda sample: (
                min(
                    min(obj.box.x2 - obj.box.x1, obj.box.y2 - obj.box.y1) for obj in sample.objects
                ),
                sample.id,
            ),
        )
        if all(sample.id != smallest.id for sample in chosen):
            chosen.append(smallest)
        picks += [(split, sample) for sample in chosen[:per_split]]
    return picks


def _draw_overlay(sample: Sample, source: Path) -> Image.Image:
    """按显示方向打开图片，把样本清单里的框和类别名画上去。"""
    with Image.open(source) as opened:
        opened.load()
        image = ImageOps.exif_transpose(opened).convert("RGB")
    draw = ImageDraw.Draw(image)
    width, height = image.size
    scale = max(width, height)
    line_width = max(2, round(scale / 700))
    font = _font(max(11, min(22, round(scale / 100))))
    for obj in sample.objects:
        x1, y1, x2, y2 = obj.box.x1, obj.box.y1, obj.box.x2, obj.box.y2
        color = _color(obj.cls)
        draw.rectangle((x1, y1, x2, y2), outline=color, width=line_width)
        left, top, right, bottom = draw.textbbox((0, 0), obj.cls, font=font)
        text_w, text_h = right - left, bottom - top
        text_x = min(max(0.0, x1), max(0.0, width - text_w - 4))
        text_y = y1 - text_h - 6
        if text_y < 0:
            text_y = min(height - text_h - 4, y2 + 2)
        draw.rectangle(
            (text_x - 2, text_y - 1, text_x + text_w + 2, text_y + text_h + 1), fill=color
        )
        draw.text((text_x, text_y), obj.cls, fill=(255, 255, 255), font=font)
    return image


def _caption(text: str, limit: int, font: ImageFont.ImageFont, draw: ImageDraw.ImageDraw) -> str:
    """把长样本名截断到能放进缩略图标题栏的长度。"""
    if draw.textlength(text, font=font) <= limit:
        return text
    while text and draw.textlength(text + "…", font=font) > limit:
        text = text[:-1]
    return text + "…"


def render_overlays(
    samples: list[Sample],
    assignments: dict[str, str],
    *,
    source_root: Path,
    samples_dir: Path,
    mosaic_path: Path,
    per_split: int = 2,
) -> tuple[list[dict[str, str]], Path | None]:
    """抽样画框图并拼预览图。

    Args:
        samples: 样本清单。
        assignments: 样本 ID → 集合。
        source_root: 划分后的图像根目录（yolo/images，下面按 <集合>/<样本身份> 存放）。
        samples_dir: 单张叠加图的输出目录。
        mosaic_path: 拼接预览图路径。
        per_split: 每个集合最多选几张。

    Returns:
        （叠加图信息列表，拼接图路径或 None）。信息列表每项含 split、sample、file（相对运行目录）。
    """
    samples_dir.mkdir(parents=True, exist_ok=True)
    info: list[dict[str, str]] = []
    for index, (split, sample) in enumerate(
        _pick_samples(samples, assignments, per_split), start=1
    ):
        source = source_root / split / sample.id
        if not source.is_file():
            continue
        try:
            image = _draw_overlay(sample, source)
        except Exception:  # 坏图已由质检主流程报告；这里跳过，不影响报告生成
            continue
        filename = f"overlay_{index:02d}_{split}.jpg"
        try:
            _save_jpeg(samples_dir / filename, image)
        except OSError:
            continue
        info.append({"split": split, "sample": sample.id, "file": f"samples/{filename}"})

    if not info:
        return [], None
    columns = 2
    tile_w, tile_h, caption_h = 640, 440, 30
    rows = math.ceil(len(info) / columns)
    mosaic = Image.new("RGB", (columns * tile_w, rows * (tile_h + caption_h)), color=(22, 24, 28))
    caption_font = _font(16)
    draw = ImageDraw.Draw(mosaic)
    for index, item in enumerate(info):
        row, column = divmod(index, columns)
        x0, y0 = column * tile_w, row * (tile_h + caption_h)
        with Image.open(samples_dir / Path(item["file"]).name) as opened:
            thumb = opened.convert("RGB")
        thumb.thumbnail((tile_w - 16, tile_h - 12), Image.Resampling.LANCZOS)
        mosaic.paste(
            thumb,
            (
                x0 + (tile_w - thumb.width) // 2,
                y0 + (tile_h - thumb.height) // 2,
            ),
        )
        caption = _caption(f"[{item['split']}] {item['sample']}", tile_w - 20, caption_font, draw)
        draw.text((x0 + 10, y0 + tile_h + 5), caption, fill=(232, 234, 237), font=caption_font)
    mosaic_path.parent.mkdir(parents=True, exist_ok=True)
    _save_jpeg(mosaic_path, mosaic)
    return info, mosaic_path
