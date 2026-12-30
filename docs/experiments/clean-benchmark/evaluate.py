# ruff: noqa: T201 - 独立实验脚本，按用途直接向终端输出统计表

"""评估自建干净合成基准：端到端 CER 与盲符级定位/分类诊断。

端到端 CER 读取 ``odp braille pipeline`` 导出的 ``transcription.txt``，
与 ``ground_truth.json`` 逐页比较。归一化只去掉空白和标点，保留汉字、
数字和字母；转写中的未知占位 ``〔?〕`` 记作一个字符（视为一处替换错误）。
给出 ``--detections`` 时，再用生成器的几何真值框评估推理输出的定位召回、
框重复/误检情况，以及命中框的盲符类别准确率。

用法（在仓库根目录）：
    uv run python docs/experiments/clean-benchmark/evaluate.py \
        --export runs/dsbi/export/<run>/transcription.txt \
        --detections runs/dsbi/infer/<run>/detections.json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[2] / "src"))

import generate  # noqa: E402

from odplatform.braille.chinese import convert_to_chinese, render_text  # noqa: E402
from odplatform.braille.decode import decode_detections  # noqa: E402
from odplatform.braille.service import _decorate_word_gaps  # noqa: E402
from odplatform.braille.tables import label_from_pattern  # noqa: E402

_PLACEHOLDER = "〔?〕"
_UNKNOWN = "□"


def normalize(text: str) -> str:
    """去掉空白与标点，把未知占位折叠为一个字符，保留汉字、数字和字母。"""
    text = text.replace(_PLACEHOLDER, _UNKNOWN)
    kept = []
    for ch in text:
        if ch == _UNKNOWN:
            kept.append(ch)
        elif ch.isalnum():
            kept.append(unicodedata.normalize("NFKC", ch))
    return "".join(kept)


def levenshtein(reference: str, hypothesis: str) -> int:
    """返回两个字符串的最小编辑距离（插入/删除/替换各计 1）。"""
    if len(reference) < len(hypothesis):
        reference, hypothesis = hypothesis, reference
    previous = list(range(len(hypothesis) + 1))
    for i, rch in enumerate(reference, start=1):
        current = [i] + [0] * len(hypothesis)
        for j, hch in enumerate(hypothesis, start=1):
            cost = 0 if rch == hch else 1
            current[j] = min(
                previous[j] + 1,
                current[j - 1] + 1,
                previous[j - 1] + cost,
            )
        previous = current
    return previous[-1]


def parse_export(export_path: Path) -> dict[str, str]:
    """解析导出 txt 中 ``===== 文件名 =====`` 分节，返回 {文件名: 文本}。"""
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for line in export_path.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^=====\s*(.+?)\s*=====$", line.strip())
        if match:
            current = match.group(1).strip()
            sections[current] = []
        elif current is not None:
            sections[current].append(line)
    return {name: "\n".join(lines).strip() for name, lines in sections.items()}


def _box_iou(first: list[float], second: list[float]) -> float:
    x1 = max(first[0], second[0])
    y1 = max(first[1], second[1])
    x2 = min(first[2], second[2])
    y2 = min(first[3], second[3])
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    area_a = (first[2] - first[0]) * (first[3] - first[1])
    area_b = (second[2] - second[0]) * (second[3] - second[1])
    union = area_a + area_b - inter
    return inter / union if union > 0 else 0.0


def evaluate_cells(detections_path: Path) -> list[dict[str, float | str]]:
    """按几何真值框诊断推理输出：定位召回、误检比例、命中框类别准确率。"""
    payload = json.loads(detections_path.read_text(encoding="utf-8"))
    rows: list[dict[str, float | str]] = []
    for image in payload.get("images", []):
        name = image["id"]
        lines = generate.PAGES.get(name)
        if lines is None:
            continue
        ground_truth: list[tuple[str, list[float]]] = []
        for row_index, text in enumerate(lines):
            top = generate.MARGIN_TOP + row_index * generate.ROW_PITCH
            for col_index, pattern in enumerate(generate.encode_line(text)):
                left = generate.MARGIN_LEFT + col_index * generate.COL_PITCH
                box = [left, top, left + generate.BOX_W, top + generate.BOX_H]
                ground_truth.append((label_from_pattern(pattern), box))
        predictions = image.get("detections", [])
        matched = 0
        label_correct = 0
        ious: list[float] = []
        used: set[int] = set()
        for prediction in predictions:
            best_index = max(
                range(len(ground_truth)),
                key=lambda i: _box_iou(prediction["box"], ground_truth[i][1]),
            )
            overlap = _box_iou(prediction["box"], ground_truth[best_index][1])
            if overlap >= 0.5 and best_index not in used:
                used.add(best_index)
                matched += 1
                ious.append(overlap)
                if prediction["label"] == ground_truth[best_index][0]:
                    label_correct += 1
        rows.append(
            {
                "file": name,
                "gt_cells": len(ground_truth),
                "pred_cells": len(predictions),
                "matched": matched,
                "precision": round(matched / len(predictions), 4) if predictions else 0.0,
                "recall": round(matched / len(ground_truth), 4) if ground_truth else 0.0,
                "label_acc": round(label_correct / matched, 4) if matched else 0.0,
                "mean_iou": round(sum(ious) / len(ious), 4) if ious else 0.0,
            }
        )
    return rows


def evaluate_oracle(manifest: dict[str, object]) -> list[dict[str, float | str]]:
    """把生成器真值点位直接送入解码与中文转换，衡量语言模型的同音字误差上限。"""
    rows: list[dict[str, float | str]] = []
    for page in manifest["pages"]:  # type: ignore[union-attr]
        name = page["file"]
        lines = page["lines"]
        detections: list[dict[str, object]] = []
        for row_index, text in enumerate(lines):
            top = generate.MARGIN_TOP + row_index * generate.ROW_PITCH
            for col_index, pattern in enumerate(generate.encode_line(text)):
                left = generate.MARGIN_LEFT + col_index * generate.COL_PITCH
                detections.append(
                    {
                        "label": label_from_pattern(pattern),
                        "line": row_index + 1,
                        "position_in_line": col_index + 1,
                        "order": col_index + 1,
                        "box": [left, top, left + generate.BOX_W, top + generate.BOX_H],
                    }
                )
        decoded = decode_detections(_decorate_word_gaps(detections))
        convert_to_chinese(decoded)
        reference = normalize("".join(lines))
        hypothesis = normalize(render_text(decoded))
        edits = levenshtein(reference, hypothesis)
        rows.append(
            {
                "file": name,
                "reference": reference,
                "hypothesis": hypothesis,
                "reference_chars": len(reference),
                "hypothesis_chars": len(hypothesis),
                "edits": edits,
                "cer": edits / len(reference) if reference else 0.0,
            }
        )
    return rows


def main() -> None:
    """命令行入口：输出逐页 CER 和可选的盲符级诊断表。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--export", required=True, type=Path, help="pipeline 导出的 transcription.txt"
    )
    parser.add_argument("--ground-truth", default=HERE / "ground_truth.json", type=Path)
    parser.add_argument("--detections", type=Path, help="可选：infer 运行目录下的 detections.json")
    parser.add_argument("--ids", action="store_true", help="额外打印每页归一化后的参考/转写文本")
    parser.add_argument(
        "--oracle",
        action="store_true",
        help="额外计算完美检测（真值点位直接解码+中文转换）的 CER，分离感知误差与同音字误差",
    )
    args = parser.parse_args()

    manifest = json.loads(args.ground_truth.read_text(encoding="utf-8"))
    exported = parse_export(args.export)
    print("## 端到端中文转写 CER")
    print()
    print("| 页面 | 参考字数 | 转写字数 | 编辑距离 | CER |")
    print("| --- | ---: | ---: | ---: | ---: |")
    total_ref = 0
    total_hyp = 0
    total_edits = 0
    for page in manifest["pages"]:
        name = page["file"]
        reference = normalize("".join(page["lines"]))
        hypothesis = normalize(exported.get(name, ""))
        edits = levenshtein(reference, hypothesis)
        total_ref += len(reference)
        total_hyp += len(hypothesis)
        total_edits += edits
        cer = edits / len(reference) if reference else 0.0
        print(f"| {name} | {len(reference)} | {len(hypothesis)} | {edits} | {cer:.2%} |")
        if args.ids:
            print(f"\n- 参考：{reference}\n- 转写：{hypothesis}")
    micro = total_edits / total_ref if total_ref else 0.0
    print(
        f"| **合计（微平均）** | **{total_ref}** | **{total_hyp}** | **{total_edits}** | **{micro:.2%}** |"
    )
    print()

    if args.detections:
        cell_rows = evaluate_cells(args.detections)
        print("## 盲符级诊断（对照生成器几何真值框）")
        print()
        print(
            "| 页面 | 真值盲符 | 预测盲符 | IoU≥0.5命中 | 预测精度 | 定位召回 | 命中框类别准确率 | 平均 IoU |"
        )
        print("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
        for row in cell_rows:
            print(
                f"| {row['file']} | {row['gt_cells']} | {row['pred_cells']} | {row['matched']} | "
                f"{row['precision']:.1%} | {row['recall']:.1%} | {row['label_acc']:.1%} | {row['mean_iou']:.3f} |"
            )
        gt_total = sum(int(row["gt_cells"]) for row in cell_rows)
        pred_total = sum(int(row["pred_cells"]) for row in cell_rows)
        matched_total = sum(int(row["matched"]) for row in cell_rows)
        weighted_label = (
            sum(float(row["label_acc"]) * int(row["matched"]) for row in cell_rows) / matched_total
            if matched_total
            else 0.0
        )
        print(
            f"| **合计** | **{gt_total}** | **{pred_total}** | **{matched_total}** | "
            f"**{matched_total / pred_total:.1%}** | **{matched_total / gt_total:.1%}** | "
            f"**{weighted_label:.1%}** | |"
        )
        print()

    if args.oracle:
        oracle_rows = evaluate_oracle(manifest)
        print("## 完美检测上限（生成器真值点位 → 解码 → 中文转换，不经过 YOLO）")
        print()
        print("| 页面 | 参考字数 | 转写字数 | 编辑距离 | CER |")
        print("| --- | ---: | ---: | ---: | ---: |")
        oracle_ref = 0
        oracle_hyp = 0
        oracle_edits = 0
        for row in oracle_rows:
            oracle_ref += int(row["reference_chars"])
            oracle_hyp += int(row["hypothesis_chars"])
            oracle_edits += int(row["edits"])
            print(
                f"| {row['file']} | {row['reference_chars']} | {row['hypothesis_chars']} | "
                f"{row['edits']} | {float(row['cer']):.2%} |"
            )
        print(
            f"| **合计（微平均）** | **{oracle_ref}** | **{oracle_hyp}** | **{oracle_edits}** | "
            f"**{oracle_edits / oracle_ref if oracle_ref else 0.0:.2%}** |"
        )


if __name__ == "__main__":
    main()
