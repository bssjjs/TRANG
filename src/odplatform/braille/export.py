"""转写结果导出：把自动转写、校对模板或人工校对稿导出为 TXT、Word 与标注图目录。

导出只读取既有运行并新建 export 运行，不修改来源运行。Word 文档用 python-docx
在内存中生成后原子写入；标注图从来源记录的 infer 运行中硬链接或复制。
"""

from __future__ import annotations

import io
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from odplatform.braille.artifacts import RunArtifact, load_run_artifact, parse_run_ref
from odplatform.braille.errors import BrailleInputError
from odplatform.common.fileio import atomic_write_bytes, atomic_write_text, link_or_copy, write_json
from odplatform.common.paths import area_dir
from odplatform.common.run import start_run

EXPORT_SCHEMA = "odp.braille.export.v1"
DEFAULT_EXPORT_FORMATS: tuple[str, ...] = ("txt", "docx", "images")
_FORMAT_ALIASES: dict[str, str] = {"word": "docx", "doc": "docx", "image": "images", "txt": "txt"}
_ALLOWED_FORMATS = frozenset({"txt", "docx", "images"})


@dataclass
class ExportRunResult:
    """一次导出运行的结果摘要。"""

    run_ref: str
    run_dir: Path
    json_path: Path
    report_path: Path
    files: dict[str, str | None]
    summary: dict[str, Any]
    payload: dict[str, Any]


def parse_export_formats(formats: str | Sequence[str] | None) -> tuple[str, ...]:
    """解析导出格式，支持逗号分隔字符串或序列，并去重保序。

    Args:
        formats: 例如 ``"txt,docx,images"`` 或 ``("txt", "docx")``；为空时使用全部格式。

    Returns:
        规范化后的格式元组，元素取值为 ``txt``、``docx``、``images``。

    Raises:
        BrailleInputError: 格式为空或包含不支持的名称。
    """
    raw_items: list[str]
    if formats is None:
        raw_items = list(DEFAULT_EXPORT_FORMATS)
    elif isinstance(formats, str):
        raw_items = formats.split(",")
    else:
        raw_items = []
        for item in formats:
            raw_items.extend(str(item).split(","))
    normalized: list[str] = []
    for raw in raw_items:
        name = raw.strip().lower()
        if not name:
            continue
        name = _FORMAT_ALIASES.get(name, name)
        if name not in _ALLOWED_FORMATS:
            raise BrailleInputError(
                f"不支持的导出格式：{raw.strip()!r}",
                hint="可选格式为 txt、docx、images，例如 --formats txt,docx,images",
            )
        if name not in normalized:
            normalized.append(name)
    if not normalized:
        raise BrailleInputError(
            "导出格式不能为空",
            hint="请使用 txt、docx、images 中的至少一种，例如 --formats txt,docx",
        )
    return tuple(normalized)


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _extract_lines(raw_image: dict[str, Any], image_id: str) -> list[dict[str, Any]]:
    """从转写/校对/校对结果中提取行，统一成 line/text/suspicious/changed 结构。"""
    raw_lines = raw_image.get("lines")
    lines: list[dict[str, Any]] = []
    if raw_lines is None:
        text = raw_image.get("text")
        if isinstance(text, str) and text:
            return [{"line": 1, "text": text, "suspicious": False, "changed": False}]
        return []
    if not isinstance(raw_lines, list):
        raise BrailleInputError(
            f"图片 {image_id} 的 lines 不是列表",
            hint="请重新运行对应阶段生成合法产物",
        )
    seen: set[int] = set()
    for index, raw_line in enumerate(raw_lines, start=1):
        if not isinstance(raw_line, dict):
            raise BrailleInputError(
                f"图片 {image_id} 的第 {index} 行不是对象",
                hint="请重新运行对应阶段生成合法产物",
            )
        line_no = raw_line.get("line")
        text = raw_line.get("text")
        if (
            isinstance(line_no, bool)
            or not isinstance(line_no, int)
            or line_no < 1
            or line_no in seen
            or not isinstance(text, str)
        ):
            raise BrailleInputError(
                f"图片 {image_id} 的第 {index} 行缺少合法的 line/text 字段",
                hint="请重新运行对应阶段生成合法产物",
            )
        seen.add(line_no)
        has_suspicious = bool(raw_line.get("suspicious_tokens")) or bool(raw_line.get("suspicious"))
        lines.append(
            {
                "line": line_no,
                "text": text,
                "suspicious": has_suspicious,
                "changed": bool(raw_line.get("changed")),
            }
        )
    return lines


def _build_document(
    artifact: RunArtifact,
    title: str | None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """把来源运行规范化成导出文档结构，返回 (document, changes)。"""
    payload = artifact.payload
    status = "reviewed" if artifact.stage == "reviewed" else "unreviewed"
    doc_title = title.strip() if isinstance(title, str) else ""
    if not doc_title:
        doc_title = "盲文图像转写结果"
    images: list[dict[str, Any]] = []
    changes: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for index, raw_image in enumerate(payload.get("images", []), start=1):
        if not isinstance(raw_image, dict):
            raise BrailleInputError(
                f"来源运行第 {index} 张图片记录不是对象",
                hint="请重新运行对应阶段生成合法产物",
            )
        image_id = raw_image.get("id")
        if not isinstance(image_id, str) or not image_id.strip() or image_id in seen_ids:
            raise BrailleInputError(
                f"来源运行第 {index} 张图片的 id 缺失或重复",
                hint="请重新运行对应阶段生成合法产物",
            )
        seen_ids.add(image_id)
        lines = _extract_lines(raw_image, image_id)
        notes = raw_image.get("notes")
        if notes is None:
            notes = ""
        if not isinstance(notes, str):
            raise BrailleInputError(
                f"图片 {image_id} 的 notes 不是字符串",
                hint="请重新运行对应阶段生成合法产物",
            )
        raw_lines = raw_image.get("lines")
        original_text_by_line: dict[int, str] = {}
        if isinstance(raw_lines, list):
            for raw_line in raw_lines:
                if isinstance(raw_line, dict) and isinstance(raw_line.get("line"), int):
                    original_text_by_line[raw_line["line"]] = str(raw_line.get("original") or "")
        for line in lines:
            if line["changed"]:
                changes.append(
                    {
                        "image": image_id,
                        "line": line["line"],
                        "original": original_text_by_line.get(line["line"], ""),
                        "text": line["text"],
                    }
                )
        suspicious_lines = sum(1 for line in lines if line["suspicious"])
        changed_lines = sum(1 for line in lines if line["changed"])
        images.append(
            {
                "id": image_id,
                "text": "\n".join(line["text"] for line in lines),
                "notes": notes,
                "line_count": len(lines),
                "suspicious_lines": suspicious_lines,
                "changed_lines": changed_lines,
                "lines": lines,
                "annotated": raw_image.get("annotated"),
            }
        )
    document = {
        "title": doc_title,
        "status": status,
        "source_ref": artifact.ref,
        "source_stage": artifact.stage,
        "infer_ref": payload.get("infer_ref"),
        "model": payload.get("model"),
        "model_ref": payload.get("model_ref"),
        "threshold": payload.get("threshold"),
        "images": images,
        "changes": changes,
    }
    return document, changes


def _annotated_sources(document: dict[str, Any]) -> list[tuple[str, Path]]:
    """解析并校验所有标注图来源路径，返回 (图片 id, 源文件路径) 列表。"""
    infer_ref = document.get("infer_ref")
    if not isinstance(infer_ref, str) or not infer_ref.strip():
        raise BrailleInputError(
            "来源运行没有记录推理引用，无法导出标注图",
            hint="请重新运行转写流程，或改用 --formats txt,docx 只导出文档",
        )
    dataset_raw, stage, run_id = parse_run_ref(infer_ref)
    if stage != "infer":
        raise BrailleInputError(
            f"来源运行记录的推理引用阶段不正确：{infer_ref!r}",
            hint="推理引用应为 <数据集>/infer/<运行编号>；请重新运行转写流程",
        )
    infer_dir = area_dir("runs") / dataset_raw / stage / run_id
    if not infer_dir.is_dir():
        raise BrailleInputError(
            f"找不到推理运行目录：{infer_dir}",
            hint="推理产物可能已被清理；请重新运行推理/转写，或只用 --formats txt,docx 导出",
        )
    infer_root = infer_dir.resolve()
    sources: list[tuple[str, Path]] = []
    missing: list[str] = []
    invalid: list[str] = []
    for image in document["images"]:
        image_id = image["id"]
        annotated = image.get("annotated")
        if not isinstance(annotated, str) or not annotated.strip():
            missing.append(image_id)
            continue
        relative = Path(annotated.replace("\\", "/"))
        if relative.is_absolute() or any(part in {"..", ""} for part in relative.parts):
            invalid.append(image_id)
            continue
        source = (infer_dir / relative).resolve()
        try:
            inside = source.is_relative_to(infer_root)
        except AttributeError:  # pragma: no cover - Python 3.12+ 始终提供
            inside = False
        if not inside:
            invalid.append(image_id)
            continue
        if not source.is_file():
            missing.append(image_id)
            continue
        sources.append((image_id, source))
    if invalid or missing:
        parts: list[str] = []
        if missing:
            parts.append(
                "缺失标注图：" + "、".join(missing[:5]) + ("…" if len(missing) > 5 else "")
            )
        if invalid:
            parts.append("标注图路径非法：" + "、".join(invalid[:5]))
        raise BrailleInputError(
            "标注图导出失败：" + "；".join(parts),
            hint="推理时需保存 annotated 图；请重新运行带标注图的推理，或改用 --formats txt,docx 只导出文档",
        )
    return sources


def _build_docx_bytes(document: dict[str, Any]) -> bytes:
    """在内存中生成 Word 文档字节。"""
    from docx import Document
    from docx.oxml.ns import qn
    from docx.shared import Pt

    doc = Document()
    normal = doc.styles["Normal"]
    normal.font.name = "Times New Roman"
    normal.font.size = Pt(11)
    rpr = normal.element.get_or_add_rPr()
    rfonts = rpr.rFonts
    if rfonts is None:
        from docx.oxml import OxmlElement

        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), "宋体")

    doc.add_heading(document["title"], level=0)
    doc.add_paragraph(f"来源运行：{document['source_ref']}")
    if document["status"] == "reviewed":
        doc.add_paragraph("稿件状态：人工校对稿（已校对）")
    elif document["source_stage"] == "proofread":
        doc.add_paragraph("稿件状态：自动转写稿（校对模板尚未修改，未校对）")
    else:
        doc.add_paragraph("稿件状态：自动转写稿（未校对）")
    if document.get("model"):
        doc.add_paragraph(f"模型：{document['model']}")
    if document["status"] != "reviewed":
        doc.add_paragraph(
            "提示：本稿尚未人工校对。自动转写可能含同音字、省写缩写与标点误判，"
            "请结合原图逐行核对后再使用。"
        )

    for image in document["images"]:
        doc.add_heading(image["id"], level=2)
        if image["notes"].strip():
            doc.add_paragraph(f"备注：{image['notes']}")
        if image["lines"]:
            for line in image["lines"]:
                doc.add_paragraph(line["text"])
        else:
            doc.add_paragraph("（无文本）")
    if document["changes"]:
        doc.add_heading("修改记录", level=2)
        for change in document["changes"]:
            doc.add_paragraph(
                f"{change['image']} 第 {change['line']} 行："
                f"“{change['original']}” → “{change['text']}”",
                style="List Bullet",
            )
    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


def _render_export_text(document: dict[str, Any]) -> str:
    """生成 TXT 导出内容。"""
    if document["status"] == "reviewed":
        status_text = "人工校对稿（已校对）"
    elif document["source_stage"] == "proofread":
        status_text = "自动转写稿（校对模板尚未修改，未校对）"
    else:
        status_text = "自动转写稿（未校对）"
    header = [
        f"# {document['title']}",
        f"# 稿件状态：{status_text}",
        f"# 来源运行：{document['source_ref']}",
    ]
    if document["status"] != "reviewed":
        header.append("# 注意：自动转写结果尚未人工校对，可疑处请对照原图核对。")
    header.append("")
    lines = header
    for image in document["images"]:
        if image["notes"].strip():
            lines.append(f"# 备注（{image['id']}）：{image['notes']}")
        lines.extend(
            [
                f"===== {image['id']} =====",
                image["text"] if image["text"] else "（无文本）",
                "",
            ]
        )
    return "\n".join(lines)


def _export_markdown(payload: dict[str, Any]) -> str:
    """生成导出报告。"""
    summary = payload["summary"]
    files = payload["files"]
    lines = [
        f"# {payload['title']}",
        "",
        f"- 来源运行：`{payload['source_ref']}`（{payload['source_stage']}）",
        f"- 稿件状态：{'人工校对稿（已校对）' if payload['status'] == 'reviewed' else '未校对'}",
        f"- 图片：{summary['images']} 张；行：{summary['lines']} 行；修改：{summary['changed_lines']} 行；"
        f"可疑行：{summary['suspicious_lines']} 行",
        f"- 导出格式：{'、'.join(payload['formats'])}",
        "",
        "## 产物",
        "",
    ]
    if files.get("txt"):
        lines.append(f"- TXT：`{files['txt']}`")
    if files.get("docx"):
        lines.append(f"- Word：`{files['docx']}`")
    if files.get("images"):
        lines.append(f"- 标注图目录：`{files['images']}`（{summary['annotated_images']} 张）")
    lines.extend(
        [
            "",
            "## 逐图统计",
            "",
            "| 图片 | 行数 | 修改行 | 可疑行 | 备注 |",
            "| --- | ---: | ---: | ---: | --- |",
        ]
    )
    for image in payload["images"]:
        notes = image["notes"].replace("\n", " ")
        lines.append(
            f"| {image['id']} | {image['line_count']} | {image['changed_lines']} | "
            f"{image['suspicious_lines']} | {notes or '无'} |"
        )
    if payload.get("changes"):
        lines.extend(["", "## 修改记录", ""])
        for change in payload["changes"]:
            lines.append(
                f"- {change['image']} 第 {change['line']} 行："
                f"`{change['original']}` → `{change['text']}`"
            )
    lines.extend(
        [
            "",
            "> 说明：自动转写由规则与本地词库生成，未声称汉字准确率；人工校对稿仅代表用户确认的文本。",
            "",
        ]
    )
    return "\n".join(lines)


def export_transcription(
    ref: str,
    *,
    formats: str | Sequence[str] | None = None,
    title: str | None = None,
) -> ExportRunResult:
    """把一次转写、校对模板或人工校对运行导出为 TXT / Word / 标注图。

    Args:
        ref: 运行引用，支持 ``transcribe``、``proofread``、``reviewed`` 阶段。
        formats: 导出格式，逗号分隔字符串或序列；默认 ``txt,docx,images``。
        title: 自定义文档标题；不传时使用“盲文图像转写结果”。

    Returns:
        导出运行结果，含文件相对路径与统计。

    Raises:
        BrailleInputError: 来源运行不合法、格式或标题非法、标注图缺失/路径非法。
    """
    normalized_formats = parse_export_formats(formats)
    artifact = load_run_artifact(ref, allowed_stages={"transcribe", "proofread", "reviewed"})
    if title is not None and not isinstance(title, str):
        raise BrailleInputError(
            f"文档标题必须是字符串：{title!r}",
            hint='请传入 --title "盲文作业批改" 这样的文本',
        )
    if isinstance(title, str) and len(title) > 120:
        raise BrailleInputError(
            "文档标题过长（最多 120 个字符）",
            hint="请缩短 --title 后再导出",
        )
    document, changes = _build_document(artifact, title)
    annotated_sources: list[tuple[str, Path]] = []
    if "images" in normalized_formats:
        annotated_sources = _annotated_sources(document)
    with start_run(
        "export",
        dataset=artifact.dataset,
        config={
            "source_ref": artifact.ref,
            "formats": list(normalized_formats),
            "title": document["title"],
        },
        command="odp braille export",
    ) as run:
        run.add_input("source", artifact.ref)
        if isinstance(document.get("infer_ref"), str):
            run.add_input("infer", document["infer_ref"])
        files: dict[str, str | None] = {"txt": None, "docx": None, "images": None}
        if "txt" in normalized_formats:
            text_rel = "transcription.txt"
            atomic_write_text(run.path(text_rel), _render_export_text(document))
            files["txt"] = text_rel
        if "docx" in normalized_formats:
            docx_rel = "transcription.docx"
            atomic_write_bytes(run.path(docx_rel), _build_docx_bytes(document))
            files["docx"] = docx_rel
        annotated_count = 0
        if "images" in normalized_formats:
            used_targets: set[str] = set()
            for index, (image_id, source) in enumerate(annotated_sources, start=1):
                raw_relative = Path(image_id.replace("\\", "/"))
                if raw_relative.is_absolute() or any(
                    part in {"..", ""} for part in raw_relative.parts
                ):
                    raw_relative = Path(f"page_{index}.jpg")
                if raw_relative.suffix == "":
                    raw_relative = raw_relative.with_suffix(".jpg")
                target_rel = raw_relative.as_posix()
                if target_rel in used_targets:
                    target_rel = raw_relative.with_name(
                        f"{raw_relative.stem}_{index}{raw_relative.suffix}"
                    ).as_posix()
                used_targets.add(target_rel)
                link_or_copy(source, run.path("annotated", *Path(target_rel).parts))
                annotated_count += 1
            files["images"] = "annotated/"
        summary = {
            "images": len(document["images"]),
            "lines": sum(image["line_count"] for image in document["images"]),
            "changed_lines": sum(image["changed_lines"] for image in document["images"]),
            "suspicious_lines": sum(image["suspicious_lines"] for image in document["images"]),
            "annotated_images": annotated_count,
        }
        payload: dict[str, Any] = {
            "schema": EXPORT_SCHEMA,
            "source_ref": artifact.ref,
            "source_stage": artifact.stage,
            "status": document["status"],
            "title": document["title"],
            "formats": list(normalized_formats),
            "infer_ref": document.get("infer_ref"),
            "model": document.get("model"),
            "model_ref": document.get("model_ref"),
            "threshold": document.get("threshold"),
            "created_at": _now(),
            "files": files,
            "summary": summary,
            "images": [
                {
                    "id": image["id"],
                    "text": image["text"],
                    "notes": image["notes"],
                    "line_count": image["line_count"],
                    "changed_lines": image["changed_lines"],
                    "suspicious_lines": image["suspicious_lines"],
                }
                for image in document["images"]
            ],
            "changes": changes,
        }
        json_path = run.path("export.json")
        write_json(json_path, payload)
        report_path = run.path("report.md")
        atomic_write_text(report_path, _export_markdown(payload))
        run.summary.update(
            {
                **summary,
                "source_ref": artifact.ref,
                "source_stage": artifact.stage,
                "status": document["status"],
            }
        )
        return ExportRunResult(
            run_ref=run.ref,
            run_dir=run.dir,
            json_path=json_path,
            report_path=report_path,
            files=files,
            summary=summary,
            payload=payload,
        )
