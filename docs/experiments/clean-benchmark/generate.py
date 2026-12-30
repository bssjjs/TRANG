# ruff: noqa: T201 - 独立实验脚本，按用途直接向终端输出生成进度

"""生成自建干净合成盲文基准（4 页、48 行中文）：中文→现行盲文点位→压印点阵图。

这是毕业设计自建的**合成干净基准**，用来在可控制、有真值的条件下检查
“检测→盲符解码→拼音→中文”的完整链路；它不是真实拍照准确率。
字符到点位按 ``odplatform.braille.tables`` 的声母/韵母/声调/标点表编码，
拼音取 pypinyin 带调拼音；页面按 DSBI 实拍页的版心几何（1724 宽、盲符格
51×87 px、格内 23×45 px、2 列×3 行凸点）用牛皮纸底纹和浮雕明暗合成。

用法（在仓库根目录）：
    uv run python docs/experiments/clean-benchmark/generate.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
from pypinyin import Style, lazy_pinyin

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "src"))

from odplatform.braille.tables import FINALS, INITIALS, TONE_MARKS  # noqa: E402

HERE = Path(__file__).resolve().parent
IMAGES = HERE / "images"

PAGE_WIDTH = 1724
ROW_PITCH = 87
COL_PITCH = 51
BOX_W = 23
BOX_H = 45
MARGIN_LEFT = 122
MARGIN_TOP = 69
ROWS_PER_PAGE = 12

PAGES: dict[str, list[str]] = {
    "bench_01_spring.png": [
        "春天来了，",
        "花园里的花儿开了。",
        "我们一起去公园。",
        "快乐地放风筝。",
        "小鸟在树上唱歌。",
        "今天的天气晴朗。",
        "同学们认真听讲。",
        "我爱读书学习。",
        "爸爸妈妈辛苦了。",
        "老师耐心地讲课。",
        "大家一起做游戏。",
        "校园生活真美好。",
    ],
    "bench_02_growth.png": [
        "科技改变生活。",
        "知识改变命运。",
        "读书使人明智。",
        "学习让人进步。",
        "每天坚持锻炼。",
        "身体更加健康。",
        "保护环境很重要。",
        "节约用水用电。",
        "诚实守信做人。",
        "团结友爱互助。",
        "珍惜每一份资源。",
        "劳动创造幸福。",
    ],
    "bench_03_poem1.png": [
        "春眠不觉晓，",
        "处处闻啼鸟。",
        "夜来风雨声，",
        "花落知多少。",
        "白日依山尽，",
        "黄河入海流。",
        "欲穷千里目，",
        "更上一层楼。",
        "床前明月光，",
        "疑是地上霜。",
        "举头望明月，",
        "低头思故乡。",
    ],
    "bench_04_poem2.png": [
        "锄禾日当午，",
        "汗滴禾下土。",
        "谁知盘中餐，",
        "粒粒皆辛苦。",
        "春种一粒粟，",
        "秋收万颗子。",
        "四海无闲田，",
        "农夫犹饿死。",
        "少壮不努力，",
        "老大徒伤悲。",
        "读书破万卷，",
        "下笔如有神。",
    ],
}

_INITIAL_BY_NAME = {name: pattern for pattern, name in INITIALS.items()}
_FINAL_BY_NAME = {name: pattern for pattern, name in FINALS.items()}
_TONE_BY_VALUE = {value: pattern for pattern, value in TONE_MARKS.items()}
_INITIAL_NAMES = (
    "zh",
    "ch",
    "sh",
    "b",
    "p",
    "m",
    "f",
    "d",
    "t",
    "n",
    "l",
    "g",
    "k",
    "h",
    "j",
    "q",
    "x",
    "r",
    "z",
    "c",
    "s",
)
_PUNCT: dict[str, list[tuple[int, ...]]] = {
    "，": [(5,)],
    "。": [(5,), (2, 3)],
    "、": [(4,)],
    "；": [(5, 6)],
    "？": [(5,), (3,)],
    "！": [(5, 6), (2,)],
}


def encode_syllable(pinyin: str) -> list[tuple[int, ...]]:
    """把一个带调拼音编码为盲符点位序列（声母 + 韵母 + 可选声调）。"""
    text = pinyin.lower().replace("v", "ü")
    tone: int | None = None
    if text and text[-1].isdigit():
        value = int(text[-1])
        text = text[:-1]
        tone = value if 1 <= value <= 4 else None
    initial_name: str | None = None
    final_name: str
    body = text
    if body.startswith("y"):
        rem = body[1:]
        if rem.startswith("u"):
            final_name = "ü" + rem[1:]
        elif rem.startswith("i"):
            final_name = rem
        elif rem == "ou":
            final_name = "iu"
        elif rem == "ong":
            final_name = "iong"
        else:
            final_name = "i" + rem
    elif body.startswith("w"):
        rem = body[1:]
        final_name = {
            "u": "u",
            "a": "ua",
            "o": "uo",
            "ai": "uai",
            "ei": "ui",
            "an": "uan",
            "en": "uen",
            "ang": "uang",
            "eng": "ong",
        }[rem]
    else:
        for name in _INITIAL_NAMES:
            if body.startswith(name):
                initial_name = name
                final_name = body[len(name) :]
                break
        else:
            final_name = body
        if initial_name is not None:
            if initial_name in {"j", "q", "x"} and final_name.startswith("u"):
                final_name = "ü" + final_name[1:]
            if final_name == "un":
                final_name = "uen"
            if final_name in {"e", "o"}:
                final_name = "e/o"
    cells: list[tuple[int, ...]] = []
    if initial_name is not None:
        lookup = {"j": "g", "q": "k", "x": "h"}.get(initial_name, initial_name)
        cells.append(_INITIAL_BY_NAME[lookup])
    if final_name in {"e", "o"}:
        final_name = "e/o"
    if final_name not in _FINAL_BY_NAME:
        raise ValueError(f"未知韵母 {final_name!r}（拼音 {pinyin!r}）")
    cells.append(_FINAL_BY_NAME[final_name])
    if tone is not None:
        cells.append(_TONE_BY_VALUE[tone])
    return cells


def encode_line(text: str) -> list[tuple[int, ...]]:
    """把一行中文（含中文标点）编码为逐格点位序列。"""
    cells: list[tuple[int, ...]] = []
    for ch in text:
        if ch in _PUNCT:
            cells.extend(_PUNCT[ch])
        elif "\u4e00" <= ch <= "\u9fff":
            pinyin = lazy_pinyin(ch, style=Style.TONE3, neutral_tone_with_five=True)[0]
            cells.extend(encode_syllable(pinyin))
        elif ch.strip():
            raise ValueError(f"不支持的字符 {ch!r}")
    return cells


def _add_dot(height: np.ndarray, cx: float, cy: float) -> None:
    """在高度/明暗场上叠加一颗凸点（左上高光、右下阴影）。"""
    radius = 13
    x0 = max(0, round(cx) - radius)
    x1 = min(height.shape[1], round(cx) + radius + 1)
    y0 = max(0, round(cy) - radius)
    y1 = min(height.shape[0], round(cy) + radius + 1)
    yy, xx = np.mgrid[y0:y1, x0:x1].astype(np.float32)
    highlight = np.exp(-(((xx - (cx - 1.8)) ** 2 + (yy - (cy - 2.1)) ** 2) / (2 * 2.4**2)))
    shadow = np.exp(-(((xx - (cx + 1.9)) ** 2 + (yy - (cy + 2.2)) ** 2) / (2 * 2.3**2)))
    height[y0:y1, x0:x1] += 78.0 * highlight - 64.0 * shadow


def render_page(lines: list[str], *, seed: int) -> np.ndarray:
    """渲染一页合成盲文，返回 H×W×3 的 uint8 RGB 图像。"""
    rng = np.random.default_rng(seed)
    rows = max(ROWS_PER_PAGE, len(lines))
    page_height = MARGIN_TOP + rows * ROW_PITCH + 74
    base = np.array([183.0, 136.0, 101.0], dtype=np.float32)
    lum = np.zeros((page_height, PAGE_WIDTH), dtype=np.float32)
    yy, xx = np.mgrid[0:page_height, 0:PAGE_WIDTH].astype(np.float32)
    # 轻微不均匀照明与纸张斑驳（低频场）
    lum += 4.0 * np.sin(xx / 410.0 + 0.3) + 3.0 * np.cos(yy / 330.0 + 0.5)
    coarse = rng.normal(0.0, 1.0, (page_height // 24 + 2, PAGE_WIDTH // 24 + 2)).astype(np.float32)
    coarse = cv2.GaussianBlur(coarse, (0, 0), 2.2)
    coarse = cv2.resize(coarse, (PAGE_WIDTH, page_height), interpolation=cv2.INTER_CUBIC)
    lum += coarse * 2.6

    dots = np.zeros((page_height, PAGE_WIDTH), dtype=np.float32)
    dot_cols = (5.5, 17.5)
    dot_rows = (6.5, 22.5, 38.5)
    for row_index, text in enumerate(lines):
        cells = encode_line(text)
        if len(cells) > 28:
            raise ValueError(f"行过宽（{len(cells)} 格）：{text}")
        top = MARGIN_TOP + row_index * ROW_PITCH
        for col_index, pattern in enumerate(cells):
            left = MARGIN_LEFT + col_index * COL_PITCH
            for dot in pattern:
                # 现行盲文点位：1/2/3 为左列自上而下，4/5/6 为右列自上而下。
                col = (dot - 1) // 3
                row = (dot - 1) % 3
                _add_dot(dots, left + dot_cols[col], top + dot_rows[row])

    grain = rng.normal(0.0, 1.4, (page_height, PAGE_WIDTH)).astype(np.float32)
    lum += dots + grain
    image = base[None, None, :] + lum[:, :, None] * np.array([1.0, 1.0, 1.0], dtype=np.float32)
    return np.clip(image, 0, 255).astype(np.uint8)


def main() -> None:
    """生成全部合成页与 ground_truth.json。"""
    IMAGES.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, object] = {
        "nature": "synthetic_clean_benchmark",
        "note": "合成干净基准，仅用于检查有真值的端到端转写链路，不代表真实拍照或外部场景准确率。",
        "pages": [],
    }
    for index, (filename, lines) in enumerate(PAGES.items(), start=1):
        image = render_page(lines, seed=20261230 + index)
        Image.fromarray(image).save(IMAGES / filename, optimize=True)
        manifest["pages"].append({"file": filename, "lines": lines})  # type: ignore[union-attr]
        print(f"generated {filename}: {len(lines)} lines, {len(''.join(lines))} chars")
    (HERE / "ground_truth.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
