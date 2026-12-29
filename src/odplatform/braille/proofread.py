"""人工校对服务：从转写结果生成可编辑的校对稿，并把修改后的文本保存为新的运行。

校对稿是 JSON 文件，只应修改每张图片 ``lines[].text`` 与 ``notes`` 字段；图片 id、
行号和结构字段用于核对，不能增删。保存修改时在原运行之外新建 reviewed 运行，
不覆盖原始转写结果。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from odplatform.braille.artifacts import load_run_artifact
from odplatform.braille.errors import BrailleInputError
from odplatform.common.errors import FileFormatError
from odplatform.common.fileio import atomic_write_text, read_json, write_json
from odplatform.common.run import start_run

PROOFREAD_SCHEMA = "odp.braille.proofread.v1"
REVIEWED_SCHEMA = "odp.braille.reviewed.v1"
PROOFREAD_INSTRUCTIONS = (
    "只修改每张图片 lines 数组里各行的 text 字段，可在每张图片的 notes 字段写批改备注；"
    "不要修改 id、line、suspicious、original 等结构字段，也不要增删图片或行。"
)


@dataclass
class ProofreadRunResult:
    """一次校对模板生成运行的结果摘要。"""

    run_ref: str
    run_dir: Path
    sheet_path: Path
    original_text_path: Path
    report_path: Path
    summary: dict[str, Any]
    images: list[dict[str, Any]]


@dataclass
class ReviewedRunResult:
    """一次保存人工校对结果运行的结果摘要。"""

    run_ref: str
    run_dir: Path
    json_path: Path
    text_path: Path
    report_path: Path
    summary: dict[str, Any]
    images: list[dict[str, Any]]


def _extract_source_lines(raw_image: dict[str, Any], image_id: str) -> list[dict[str, Any]]:
    """从转写结果的图片记录中提取原始行，生成模板行的基线字段。"""
    raw_lines = raw_image.get("lines")
    lines: list[dict[str, Any]] = []
    if isinstance(raw_lines, list):
        seen: set[int] = set()
        for index, raw_line in enumerate(raw_lines, start=1):
            if not isinstance(raw_line, dict):
                raise BrailleInputError(
                    f"图片 {image_id} 的第 {index} 行不是对象",
                    hint="请重新运行 odp braille transcribe 生成合法的 transcribe.json",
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
                    f"图片 {image_id} 的行记录缺少合法的 line/text 字段",
                    hint="请重新运行 odp braille transcribe 生成合法的 transcribe.json",
                )
            seen.add(line_no)
            lines.append(
                {
                    "line": line_no,
                    "text": text,
                    "original": text,
                    "suspicious": bool(raw_line.get("suspicious_tokens"))
                    or bool(raw_line.get("suspicious")),
                }
            )
    elif isinstance(raw_image.get("text"), str) and raw_image["text"]:
        lines.append(
            {
                "line": 1,
                "text": raw_image["text"],
                "original": raw_image["text"],
                "suspicious": False,
            }
        )
    return lines


def _validate_source_images(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """校验转写 payload 的图片记录，返回带基线行的规范化列表。"""
    images: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for index, raw_image in enumerate(payload.get("images", []), start=1):
        if not isinstance(raw_image, dict):
            raise BrailleInputError(
                f"转写结果第 {index} 张图片不是对象",
                hint="请重新运行 odp braille transcribe 生成合法的 transcribe.json",
            )
        image_id = raw_image.get("id")
        if not isinstance(image_id, str) or not image_id.strip() or image_id in seen_ids:
            raise BrailleInputError(
                f"转写结果第 {index} 张图片的 id 缺失或重复",
                hint="请重新运行 odp braille transcribe 生成合法的 transcribe.json",
            )
        seen_ids.add(image_id)
        lines = _extract_source_lines(raw_image, image_id)
        suspicious_tokens = raw_image.get("suspicious_tokens")
        suspicious_lines = sum(1 for line in lines if line["suspicious"])
        images.append(
            {
                "id": image_id,
                "path": raw_image.get("path"),
                "annotated": raw_image.get("annotated"),
                "width": raw_image.get("width"),
                "height": raw_image.get("height"),
                "cell_count": raw_image.get("cell_count"),
                "line_count": len(lines),
                "unknown_cells": raw_image.get("unknown_cells"),
                "suspicious_tokens": suspicious_tokens,
                "suspicious_lines": suspicious_lines,
                "original_text": raw_image.get("text")
                if isinstance(raw_image.get("text"), str)
                else "\n".join(line["text"] for line in lines),
                "suspicious": raw_image.get("suspicious")
                if isinstance(raw_image.get("suspicious"), list)
                else [],
                "lines": lines,
            }
        )
    return images


def _plain_text(images: list[dict[str, Any]], header: list[str]) -> str:
    """把图片的最终文本按统一格式拼成纯文本。"""
    lines = list(header)
    for image in images:
        lines.extend(
            [
                f"===== {image['id']} =====",
                image["text"] if image.get("text") else "（无文本）",
                "",
            ]
        )
    return "\n".join(lines)


def _sheet_markdown(payload: dict[str, Any], sheet_name: str) -> str:
    """生成校对模板的使用说明报告。"""
    summary = payload["summary"]
    lines = [
        "# 盲文人工校对稿使用说明",
        "",
        f"- 转写运行：`{payload['transcribe_ref']}`",
        f"- 核对图片：{summary['images']} 张，共 {summary['lines']} 行；"
        f"自动标记可疑行 {summary['suspicious_lines']} 行",
        f"- 校对稿：`{sheet_name}`（UTF-8 JSON）",
        "",
        "## 怎么改",
        "",
        f"{PROOFREAD_INSTRUCTIONS}",
        "",
        "1. 用文本编辑器打开校对稿，对照 `annotated/` 下的标注图或原图逐行核对 `text`。",
        "2. 在 `notes` 可填写批改备注（如“同音字误判”“漏字”）。",
        "3. 保存后运行：`odp braille proofread apply <校对稿运行引用> <修改后的 JSON 路径>`。",
        "4. 保存只新增一条 reviewed 运行，不覆盖原始锁定结果；之后可用 `odp braille export` 导出。",
        "",
        "## 逐图统计",
        "",
        "| 图片 | 行数 | 可疑行 | 备注 |",
        "| --- | ---: | ---: | --- |",
    ]
    for image in payload["images"]:
        lines.append(
            f"| {image['id']} | {image['line_count']} | {image['suspicious_lines']} | 待填写 |"
        )
    lines.extend(
        [
            "",
            "> 说明：自动转写仅基于现有盲文规则与本地词库，不保证同音字、缩写和标点正确；",
            "> 校对稿中 `suspicious` 为自动标记的可疑行，供优先复核，不代表唯一错误位置。",
            "",
        ]
    )
    return "\n".join(lines)


def create_proofread(transcribe_ref: str) -> ProofreadRunResult:
    """为一次转写运行生成可编辑的校对稿模板（proofread 运行）。

    Args:
        transcribe_ref: 转写运行引用，形如 ``dsbi/transcribe/<运行编号>``。

    Returns:
        校对稿运行结果，含校对稿路径与统计。

    Raises:
        BrailleInputError: 转写运行不存在、阶段不对或结果格式不合法。
    """
    artifact = load_run_artifact(transcribe_ref, allowed_stages={"transcribe"})
    payload = artifact.payload
    source_images = _validate_source_images(payload)
    lines = [
        {
            "line": item["line"],
            "text": item["text"],
            "original": item["text"],
            "suspicious": item["suspicious"],
        }
        for image in source_images
        for item in image["lines"]
    ]
    summary = {
        "images": len(source_images),
        "lines": len(lines),
        "suspicious_lines": sum(1 for line in lines if line["suspicious"]),
        "changed_lines": 0,
    }
    with start_run(
        "proofread",
        dataset=artifact.dataset,
        config={"transcribe_ref": artifact.ref},
        command="odp braille proofread init",
    ) as run:
        run.add_input("transcribe", artifact.ref)
        images: list[dict[str, Any]] = []
        for source in source_images:
            images.append(
                {
                    "id": source["id"],
                    "path": source["path"],
                    "annotated": source["annotated"],
                    "width": source["width"],
                    "height": source["height"],
                    "cell_count": source["cell_count"],
                    "line_count": source["line_count"],
                    "unknown_cells": source["unknown_cells"],
                    "suspicious_tokens": source["suspicious_tokens"],
                    "suspicious_lines": source["suspicious_lines"],
                    "original_text": source["original_text"],
                    "notes": "",
                    "suspicious": source["suspicious"],
                    "lines": [
                        {
                            "line": line["line"],
                            "text": line["text"],
                            "original": line["original"],
                            "suspicious": line["suspicious"],
                        }
                        for line in source["lines"]
                    ],
                }
            )
        payload_out: dict[str, Any] = {
            "schema": PROOFREAD_SCHEMA,
            "transcribe_ref": artifact.ref,
            "infer_ref": payload.get("infer_ref"),
            "model": payload.get("model"),
            "model_ref": payload.get("model_ref"),
            "threshold": payload.get("threshold"),
            "preferred_phrases": payload.get("preferred_phrases", []),
            "instructions": PROOFREAD_INSTRUCTIONS,
            "summary": summary,
            "images": images,
        }
        sheet_path = run.path("proofread.json")
        write_json(sheet_path, payload_out)
        original_images = [
            {
                "id": image["id"],
                "text": image["original_text"],
            }
            for image in images
        ]
        original_text_path = run.path("original.txt")
        atomic_write_text(
            original_text_path,
            _plain_text(
                original_images,
                [
                    "# 盲文自动转写原稿（未校对；请以校对稿为准）",
                    f"# 转写运行：{artifact.ref}",
                    "",
                ],
            ),
        )
        report_path = run.path("report.md")
        atomic_write_text(report_path, _sheet_markdown(payload_out, sheet_path.name))
        run.summary.update(summary)
        return ProofreadRunResult(
            run_ref=run.ref,
            run_dir=run.dir,
            sheet_path=sheet_path,
            original_text_path=original_text_path,
            report_path=report_path,
            summary=summary,
            images=images,
        )


def _read_edited_sheet(path: Path) -> dict[str, Any]:
    """读取用户修改后的校对稿 JSON，并把常见格式错误转换为 BrailleInputError。"""
    target = Path(path)
    if not target.is_file():
        raise BrailleInputError(
            f"找不到修改后的校对稿：{target}",
            hint="请确认保存路径，先运行 odp braille proofread init 获取原始校对稿",
        )
    try:
        edited = read_json(target)
    except FileFormatError as exc:
        raise BrailleInputError(
            f"校对稿不是合法的 JSON：{target}",
            hint="请检查是否多写/漏写逗号、引号或括号；可用 JSON 校验工具定位后重试",
        ) from exc
    if not isinstance(edited, dict):
        raise BrailleInputError(
            f"校对稿顶层应为 JSON 对象：{target}",
            hint="请保持导出模板的结构，不要删除外层大括号",
        )
    return edited


def _validate_edited_images(
    baseline: list[dict[str, Any]], edited: dict[str, Any]
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """按 id 与行号核对修改稿，返回按基线顺序排列的 (基线图片, 修改后图片) 对。"""
    edited_images = edited.get("images")
    if not isinstance(edited_images, list):
        raise BrailleInputError(
            "校对稿缺少 images 列表",
            hint="请保留模板中的 images 数组，只在对应行上修改 text/notes",
        )
    baseline_ids = [image["id"] for image in baseline]
    edited_map: dict[str, dict[str, Any]] = {}
    for index, item in enumerate(edited_images, start=1):
        if not isinstance(item, dict):
            raise BrailleInputError(
                f"校对稿第 {index} 个图片记录不是对象",
                hint="请保持模板结构，只修改每行的 text 与 notes",
            )
        image_id = item.get("id")
        if not isinstance(image_id, str) or not image_id:
            raise BrailleInputError(
                f"校对稿第 {index} 个图片记录缺少 id",
                hint="请保持模板中的 id 不变，不要增删图片",
            )
        if image_id in edited_map:
            raise BrailleInputError(
                f"校对稿中图片 id 重复：{image_id}",
                hint="请保持模板中的图片记录一一对应，不要复制图片记录",
            )
        edited_map[image_id] = item
    missing = [image_id for image_id in baseline_ids if image_id not in edited_map]
    unknown = [image_id for image_id in edited_map if image_id not in set(baseline_ids)]
    if missing or unknown:
        details: list[str] = []
        if missing:
            details.append("缺少图片：" + "、".join(missing))
        if unknown:
            details.append("多出图片：" + "、".join(unknown))
        raise BrailleInputError(
            "校对稿的图片与原始模板不一致：" + "；".join(details),
            hint="请不要增删图片或修改 id，只修改对应行的 text 与 notes",
        )
    pairs: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for base_image in baseline:
        image_id = base_image["id"]
        edited_image = edited_map[image_id]
        base_lines = {line["line"]: line for line in base_image["lines"]}
        raw_lines = edited_image.get("lines")
        if not isinstance(raw_lines, list):
            raise BrailleInputError(
                f"校对稿中图片 {image_id} 缺少 lines 数组",
                hint="请保持模板结构，不要删除 lines 或增删行",
            )
        image_notes = edited_image.get("notes")
        if image_notes is not None and not isinstance(image_notes, str):
            raise BrailleInputError(
                f"校对稿中图片 {image_id} 的 notes 不是字符串",
                hint="请把该图片的 notes 写成用双引号包围的字符串，或删除该字段",
            )
        edited_lines: dict[int, dict[str, Any]] = {}
        for index, raw_line in enumerate(raw_lines, start=1):
            if not isinstance(raw_line, dict):
                raise BrailleInputError(
                    f"校对稿中图片 {image_id} 的第 {index} 行不是对象",
                    hint="请保持模板的行结构，只修改 text 与 notes",
                )
            line_no = raw_line.get("line")
            if isinstance(line_no, bool) or not isinstance(line_no, int):
                raise BrailleInputError(
                    f"校对稿中图片 {image_id} 的第 {index} 行缺少整数 line",
                    hint="请保持模板的行号不变，不要增删行",
                )
            if line_no in edited_lines:
                raise BrailleInputError(
                    f"校对稿中图片 {image_id} 的行号重复：{line_no}",
                    hint="请保持模板中的行号一一对应，不要复制行记录",
                )
            text = raw_line.get("text")
            if not isinstance(text, str):
                raise BrailleInputError(
                    f"校对稿中图片 {image_id} 第 {line_no} 行的 text 不是字符串",
                    hint="请把该行的 text 写成用双引号包围的字符串",
                )
            if "\n" in text or "\r" in text:
                raise BrailleInputError(
                    f"校对稿中图片 {image_id} 第 {line_no} 行的 text 含有换行符",
                    hint="请按行修改，不要把多行合并到同一行的 text 中，也不要插入换行符",
                )
            edited_lines[line_no] = raw_line
        missing_lines = sorted(set(base_lines) - set(edited_lines))
        extra_lines = sorted(set(edited_lines) - set(base_lines))
        if missing_lines or extra_lines:
            details = []
            if missing_lines:
                details.append("缺少行：" + "、".join(str(n) for n in missing_lines))
            if extra_lines:
                details.append("多出行：" + "、".join(str(n) for n in extra_lines))
            raise BrailleInputError(
                f"图片 {image_id} 的行号与原始模板不一致：" + "；".join(details),
                hint="不要增删行或修改 line 编号；暂不支持在 JSON 中增删行",
            )
        pairs.append((base_image, edited_image))
    return pairs


def _reviewed_markdown(payload: dict[str, Any]) -> str:
    """生成人工校对结果报告。"""
    summary = payload["summary"]
    lines = [
        "# 盲文人工校对结果报告",
        "",
        f"- 校对稿运行：`{payload['proofread_ref']}`",
        f"- 转写运行：`{payload.get('transcribe_ref') or '未知'}`",
        f"- 图片：{summary['images']} 张；行：{summary['lines']} 行",
        f"- 修改：{summary['changed_images']} 张图片，共 {summary['changed_lines']} 行",
        "",
        "## 逐图统计",
        "",
        "| 图片 | 行数 | 修改行数 | 备注 |",
        "| --- | ---: | ---: | --- |",
    ]
    for image in payload["images"]:
        notes = str(image.get("notes") or "").replace("\n", " ")
        lines.append(
            f"| {image['id']} | {len(image['lines'])} | {image.get('changed_lines', 0)} | {notes or '无'} |"
        )
    changed = [
        (image["id"], line)
        for image in payload["images"]
        for line in image["lines"]
        if line.get("changed")
    ]
    lines.extend(["", "## 修改明细", ""])
    if changed:
        for image_id, line in changed:
            lines.append(
                f"- {image_id} 第 {line['line']} 行：`{line['original']}` → `{line['text']}`"
            )
    else:
        lines.append("- 本次保存没有修改任何行的 text。")
    lines.extend(
        [
            "",
            "## 产物",
            "",
            "- `reviewed.json`：修改后的逐行文本、原始文本、修改标记与备注。",
            "- `corrected.txt`：修改后的纯文本。",
            "- `report.md`：本报告。",
            "",
            "> 说明：原转写运行与校对稿均未被修改；本运行是新的 reviewed 结果。",
            "",
        ]
    )
    return "\n".join(lines)


def apply_proofread(proofread_ref: str, edited_path: Path) -> ReviewedRunResult:
    """校验并保存人工修改后的校对稿，生成新的 reviewed 运行。

    Args:
        proofread_ref: 校对稿运行引用，形如 ``dsbi/proofread/<运行编号>``。
        edited_path: 修改后的校对稿 JSON 文件路径。

    Returns:
        保存后的校对结果摘要。

    Raises:
        BrailleInputError: 校对稿运行不存在、文件不可读、JSON 结构/行号/类型不合法。
    """
    artifact = load_run_artifact(proofread_ref, allowed_stages={"proofread"})
    payload = artifact.payload
    baseline = _validate_source_images(payload)
    edited = _read_edited_sheet(Path(edited_path))
    pairs = _validate_edited_images(baseline, edited)

    images: list[dict[str, Any]] = []
    changed_lines = 0
    changed_images = 0
    total_lines = 0
    for base_image, edited_image in pairs:
        edited_lines = {item["line"]: item for item in edited_image["lines"]}
        notes = edited_image.get("notes")
        if notes is None:
            notes = ""
        lines_out: list[dict[str, Any]] = []
        image_changed = 0
        for base_line in base_image["lines"]:
            new_line = edited_lines[base_line["line"]]
            new_text = new_line["text"]
            changed = new_text != base_line["text"]
            if changed:
                image_changed += 1
            lines_out.append(
                {
                    "line": base_line["line"],
                    "text": new_text,
                    "original": base_line["text"],
                    "changed": changed,
                    "suspicious": bool(base_line.get("suspicious")),
                }
            )
        images.append(
            {
                "id": base_image["id"],
                "path": base_image["path"],
                "annotated": base_image["annotated"],
                "width": base_image["width"],
                "height": base_image["height"],
                "cell_count": base_image["cell_count"],
                "line_count": len(lines_out),
                "unknown_cells": base_image["unknown_cells"],
                "suspicious_tokens": base_image["suspicious_tokens"],
                "text": "\n".join(line["text"] for line in lines_out),
                "notes": notes,
                "changed_lines": image_changed,
                "suspicious_lines": base_image["suspicious_lines"],
                "lines": lines_out,
            }
        )
        total_lines += len(lines_out)
        changed_lines += image_changed
        changed_images += 1 if image_changed else 0
    summary = {
        "images": len(images),
        "lines": total_lines,
        "changed_lines": changed_lines,
        "changed_images": changed_images,
    }
    with start_run(
        "reviewed",
        dataset=artifact.dataset,
        config={
            "proofread_ref": artifact.ref,
            "edited_file": str(Path(edited_path)),
            "changed_lines": changed_lines,
        },
        command="odp braille proofread apply",
    ) as run:
        run.add_input("proofread", artifact.ref)
        if isinstance(payload.get("transcribe_ref"), str):
            run.add_input("transcribe", payload["transcribe_ref"])
        if isinstance(payload.get("infer_ref"), str):
            run.add_input("infer", payload["infer_ref"])
        payload_out: dict[str, Any] = {
            "schema": REVIEWED_SCHEMA,
            "proofread_ref": artifact.ref,
            "transcribe_ref": payload.get("transcribe_ref"),
            "infer_ref": payload.get("infer_ref"),
            "model": payload.get("model"),
            "model_ref": payload.get("model_ref"),
            "threshold": payload.get("threshold"),
            "preferred_phrases": payload.get("preferred_phrases", []),
            "summary": summary,
            "images": images,
        }
        json_path = run.path("reviewed.json")
        write_json(json_path, payload_out)
        text_path = run.path("corrected.txt")
        atomic_write_text(
            text_path,
            _plain_text(
                images,
                [
                    "# 盲文转写结果（人工校对稿）",
                    f"# 校对结果运行：{run.ref}",
                    f"# 校对稿运行：{artifact.ref}",
                    "",
                ],
            ),
        )
        report_path = run.path("report.md")
        atomic_write_text(report_path, _reviewed_markdown(payload_out))
        run.summary.update(summary)
        return ReviewedRunResult(
            run_ref=run.ref,
            run_dir=run.dir,
            json_path=json_path,
            text_path=text_path,
            report_path=report_path,
            summary=summary,
            images=images,
        )
