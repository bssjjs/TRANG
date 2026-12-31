"""识别结果导出：TXT 文本、Word 文档与标注图。"""

from __future__ import annotations

import io
from typing import Any


def _token_display(token: dict[str, Any]) -> str:
    """音节优先显示人工点选的常用字，否则保留拼音；数字/标点显示占位文本。"""
    selected = str(token.get("selected_char") or "").strip()
    if selected:
        return selected
    text = str(token.get("text") or "").strip()
    pinyin = str(token.get("pinyin") or "").strip()
    if pinyin:
        return pinyin
    return text if text else "□"


def _token_pinyin(token: dict[str, Any]) -> str:
    """返回 token 的有效拼音（人工修改优先）。"""
    return str(token.get("pinyin") or "").strip()


def build_export_lines(record: dict[str, Any]) -> list[str]:
    """把一条已保存的识别记录格式化为导出文本行。"""
    result = record.get("result") or {}
    lines: list[str] = []
    lines.append(f"标题：{record.get('title') or record.get('original_filename', '')}")
    lines.append(f"原始文件：{record.get('original_filename', '')}")
    lines.append(f"识别时间：{record.get('created_at', '')}")
    lines.append(f"人工校对：{'是' if record.get('proofread') else '否'}")
    lines.append(
        "参数：置信度阈值 {conf}，NMS IoU {iou}，最大候选数 {max_det}，行距 {row}，列距 {col}".format(
            conf=record.get("conf_threshold"),
            iou=record.get("iou_threshold"),
            max_det=record.get("max_detections"),
            row=record.get("row_pitch"),
            col=record.get("col_pitch"),
        )
    )
    quality = record.get("quality") or {}
    issues = quality.get("issues") or []
    lines.append("图像质量：" + ("通过" if not issues else "；".join(str(item) for item in issues)))
    stats = result.get("stats") or {}
    lines.append(
        "统计：凸点 {dots} 个，盲符格 {cells} 个，行数 {lines}，疑似漏检槽位 {suspect} 个，离群点 {outliers} 个".format(
            dots=stats.get("dot_count", record.get("dot_count", 0)),
            cells=stats.get("cell_count", record.get("cell_count", 0)),
            lines=stats.get("line_count", record.get("line_count", 0)),
            suspect=stats.get("suspected_missing_slots", 0),
            outliers=stats.get("outliers", 0),
        )
    )
    tokens = result.get("tokens") or []
    lines.append("")
    lines.append("【全文】")
    lines.append("拼音：" + " ".join(filter(None, (_token_pinyin(t) for t in tokens))))
    lines.append("转写：" + " ".join(_token_display(t) for t in tokens))
    lines.append("")
    lines.append("【按行】")
    by_line: dict[int, list[dict[str, Any]]] = {}
    for token in tokens:
        token_line = token.get("line") or (token.get("cells") or [{}])[0].get("line") or 0
        by_line.setdefault(int(token_line), []).append(token)
    for line_no in sorted(by_line):
        line_tokens = by_line[line_no]
        marked = "（含疑似漏检）" if any(t.get("suspicious") for t in line_tokens) else ""
        lines.append(
            f"第{line_no}行{marked} 拼音: "
            + " ".join(filter(None, (_token_pinyin(t) for t in line_tokens)))
        )
        lines.append(
            f"第{line_no}行{marked} 文本: " + " ".join(_token_display(t) for t in line_tokens)
        )
    lines.append("")
    lines.append("【说明】")
    lines.append("1. 系统只输出拼音、数字、标点与符号，不自动确定汉字整句。")
    lines.append("2. 常用字由人工从候选中点选；未点选时保留拼音。")
    lines.append("3. 橙色高亮槽位为疑似漏检（低置信度候选），需人工核对。")
    return lines


def export_txt(record: dict[str, Any]) -> bytes:
    """生成 UTF-8 编码的 TXT 字节。"""
    return ("\n".join(build_export_lines(record)) + "\n").encode("utf-8")


def export_docx(record: dict[str, Any]) -> bytes:
    """生成 Word（.docx）文档字节。"""
    from docx import Document

    document = Document()
    document.add_heading(str(record.get("title") or "盲文识别结果"), level=1)
    for line in build_export_lines(record):
        if line.startswith("【"):
            document.add_heading(line.strip("【】"), level=2)
        elif line:
            document.add_paragraph(line)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()
