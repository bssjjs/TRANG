"""盲文预处理与转写运行服务：把单张图片/整目录或推理结果保存成一次可追溯的运行。

命令行只解析参数；真正的批量处理、质量统计、解码与中文候选、文件落盘都在这里完成。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from odplatform.braille.chinese import convert_to_chinese, render_text
from odplatform.braille.decode import UNKNOWN_TEXT, decode_detections
from odplatform.braille.errors import BrailleInputError
from odplatform.braille.preprocess import (
    PreprocessParams,
    preprocess_image,
    read_image,
    write_image,
)
from odplatform.common.fileio import atomic_write_text, link_or_copy, read_json, write_json
from odplatform.common.paths import NO_DATASET, area_dir
from odplatform.common.run import start_run

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff"}
PREPROCESS_SCHEMA = "odp.braille.preprocess.v1"
TRANSCRIBE_SCHEMA = "odp.braille.transcribe.v1"

_ISSUE_CATEGORIES: tuple[tuple[str, str], ...] = (
    ("分辨率", "resolution"),
    ("图像偏模糊", "blur"),
    ("对比度", "contrast"),
    ("图像过暗", "too_dark"),
    ("图像过亮", "too_bright"),
    ("倾斜角", "skew"),
)


@dataclass
class PreprocessRunResult:
    """一次预处理运行的结果摘要。"""

    run_ref: str
    run_dir: Path
    report_path: Path
    json_path: Path
    summary: dict[str, Any]
    images: list[dict[str, Any]]


@dataclass
class TranscribeRunResult:
    """一次转写运行的结果摘要。"""

    run_ref: str
    run_dir: Path
    report_path: Path
    text_path: Path
    json_path: Path
    summary: dict[str, Any]
    images: list[dict[str, Any]]


def _issue_category(issue: str) -> str:
    """把一条问题描述归一化成汇总用的类别名。"""
    for prefix, category in _ISSUE_CATEGORIES:
        if issue.startswith(prefix):
            return category
    return "other"


def _decorate_word_gaps(detections: list[Any]) -> list[Any]:
    """根据检测框的水平间距给每格补充 ``gap_before``，供解码器区分词内与词间。

    检测结果通常按阅读顺序给出；这里不改变顺序，只在同一行内比较当前框左边界
    与上一框右边界。间距超过格宽中位数的 1.5 倍时视为明显词间空白。
    """
    widths: list[float] = []
    for item in detections:
        if not isinstance(item, dict):
            continue
        box = item.get("box")
        if isinstance(box, (list, tuple)) and len(box) == 4:
            try:
                widths.append(float(box[2]) - float(box[0]))
            except (TypeError, ValueError):
                continue
    median = sorted(widths)[len(widths) // 2] if widths else 0.0
    decorated: list[Any] = []
    previous_x2: dict[int, float] = {}
    for item in detections:
        if not isinstance(item, dict):
            decorated.append(item)
            continue
        copy = dict(item)
        box = item.get("box")
        line = item.get("line", 1)
        if (
            "gap_before" not in copy
            and isinstance(box, (list, tuple))
            and len(box) == 4
            and isinstance(line, int)
            and not isinstance(line, bool)
        ):
            try:
                x1, x2 = float(box[0]), float(box[2])
            except (TypeError, ValueError):
                decorated.append(copy)
                continue
            previous = previous_x2.get(line)
            if previous is not None and median > 0:
                copy["gap_before"] = (x1 - previous) > median * 1.5
            previous_x2[line] = x2
        decorated.append(copy)
    return decorated


def _collect_images(source: Path, *, recursive: bool) -> list[tuple[str, Path]]:
    """收集待处理的图片，返回 (展示用相对路径, 实际路径) 列表。"""
    target = Path(source)
    if not target.exists():
        raise BrailleInputError(
            f"找不到图片或目录：{target}",
            hint="请检查路径是否正确；目录批量处理可把 --source 指向文件夹",
        )
    if target.is_file():
        if target.suffix.lower() not in IMAGE_SUFFIXES:
            raise BrailleInputError(
                f"不支持的图片格式：{target.suffix or '无扩展名'}",
                hint="请提供 JPG / JPEG / PNG / BMP / WEBP / TIFF 图片",
            )
        return [(target.name, target)]
    if not target.is_dir():
        raise BrailleInputError(
            f"输入路径既不是文件也不是目录：{target}",
            hint="请重新指定图片文件或图片目录",
        )
    found: list[tuple[str, Path]] = []
    iterator = target.rglob("*") if recursive else target.iterdir()
    for item in iterator:
        if item.is_file() and item.suffix.lower() in IMAGE_SUFFIXES:
            found.append((item.relative_to(target).as_posix(), item))
    found.sort(key=lambda pair: pair[0])
    if not found:
        raise BrailleInputError(
            f"目录中没有可处理的图片：{target}",
            hint="目录里需要 JPG / JPEG / PNG / BMP / WEBP / TIFF 文件；子目录图片请加 --recursive",
        )
    return found


def _preprocess_markdown(
    *,
    source: str,
    params: PreprocessParams,
    images: list[dict[str, Any]],
    summary: dict[str, Any],
) -> str:
    """生成预处理运行的可读报告。"""
    lines = [
        "# 盲文图像预处理与质量校验报告",
        "",
        f"- 输入：`{source}`",
        f"- 图片总数：{summary['images']}",
        f"- 质量校验通过：{summary['ok']}",
        f"- 存在需关注的问题：{summary['with_issues']}",
        f"- 处理失败：{summary['failed']}",
        "",
        "## 参数",
        "",
        "| 参数 | 取值 |",
        "| --- | --- |",
    ]
    for key, value in params.to_dict().items():
        lines.append(f"| {key} | {value} |")
    lines.extend(
        [
            "",
            "## 处理流程与指标说明",
            "",
            "1. 读取图片并转为灰度（兼容中文路径）。",
            "2. 在 ±max_skew_deg 内用行投影方差估计倾斜角；超过允许角度时只报告问题，不强行旋转。",
            "3. 质量指标：拉普拉斯方差衡量清晰度、灰度标准差衡量对比度、平均灰度衡量亮度。",
            "4. 高斯去噪 → CLAHE 对比度增强 → 黑帽（暗点）/顶帽（亮点）凸点增强 → Otsu 二值化 → 按最小连通域面积清理噪点。",
            "",
            "> 质量校验是客观指标提示，阈值可在命令行调整；它不能替代人工确认图片是否确实包含完整盲文。",
            "",
            "## 逐图结果",
            "",
            "| 图片 | 尺寸 | 清晰度 | 对比度 | 倾斜估计(°) | 实际校正(°) | 凸点连通域 | 状态 | 问题 |",
            "| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | --- |",
        ]
    )
    for item in images:
        if item.get("status") == "failed":
            lines.append(
                f"| {item.get('id', '?')} | - | - | - | - | - | - | 失败 | {item.get('error', '')} |"
            )
            continue
        quality = item["quality"]
        state = "通过" if quality["ok"] else "需关注"
        problems = "；".join(quality["issues"]) or "无"
        lines.append(
            f"| {item['id']} | {item['width']}×{item['height']} | {quality['blur_score']:.1f} | "
            f"{quality['contrast']:.1f} | {quality['skew_angle_deg']:.2f} | "
            f"{item['applied_skew_deg']:.2f} | {item['blob_count']} | {state} | {problems} |"
        )
    lines.extend(
        [
            "",
            "## 产物",
            "",
            "- `before/`：原始图片副本（按输入相对路径保存）。",
            "- `after/`：每张图片的灰度校正图（`*_gray.png`）、凸点增强图（`*_enhanced.png`）和二值点图（`*_binary.png`）。",
            "- `preprocess.json`：完整参数、质量指标与产物路径，供后续处理和演示追溯。",
            "",
        ]
    )
    return "\n".join(lines)


def preprocess_path(
    source: Path,
    *,
    params: PreprocessParams | None = None,
    dataset: str | None = None,
    recursive: bool = False,
) -> PreprocessRunResult:
    """对单张图片或目录中的图片执行预处理并保存到一次运行目录。

    Args:
        source: 图片文件或目录路径。
        params: 预处理参数；不传时使用默认参数。
        dataset: 运行归属的数据集名；不传或空字符串表示不归属数据集。
        recursive: 目录输入是否递归处理子目录。

    Returns:
        预处理运行的结果摘要（含运行引用、报告路径、逐图元数据）。

    Raises:
        BrailleInputError: 输入路径不存在、格式不支持或其中没有图片。
    """
    if params is None:
        params = PreprocessParams()
    source_path = Path(source)
    entries = _collect_images(source_path, recursive=recursive)
    dataset_name = dataset or None
    with start_run(
        "preprocess",
        dataset=dataset_name,
        config={"source": str(source_path), "recursive": recursive, "params": params.to_dict()},
        command="odp braille preprocess",
    ) as run:
        run.add_input("source", str(source_path))
        images: list[dict[str, Any]] = []
        failures: list[dict[str, str]] = []
        for relative, path in entries:
            before = run.path("before", relative)
            before.parent.mkdir(parents=True, exist_ok=True)
            link_or_copy(path, before)
            try:
                image = read_image(path)
                result = preprocess_image(image, params=params)
            except BrailleInputError as exc:
                failures.append({"id": relative, "error": exc.message})
                images.append({"id": relative, "status": "failed", "error": exc.message})
                continue
            stem = Path(relative).with_suffix("")
            outputs: dict[str, str] = {}
            for suffix, array in (
                ("gray", result.grayscale),
                ("enhanced", result.enhanced),
                ("binary", result.binary),
            ):
                out_path = run.path("after", f"{stem.as_posix()}_{suffix}.png")
                out_path.parent.mkdir(parents=True, exist_ok=True)
                write_image(out_path, array)
                outputs[suffix] = out_path.relative_to(run.dir).as_posix()
            quality = result.quality.to_dict()
            images.append(
                {
                    "id": relative,
                    "source": str(path),
                    "status": "ok",
                    "width": result.width,
                    "height": result.height,
                    "quality": quality,
                    "applied_skew_deg": result.applied_skew_deg,
                    "blob_count": result.blob_count,
                    "outputs": {"before": before.relative_to(run.dir).as_posix(), **outputs},
                }
            )
        issue_counts: dict[str, int] = {}
        for item in images:
            if item.get("status") != "ok":
                continue
            for issue in item["quality"]["issues"]:
                category = _issue_category(issue)
                issue_counts[category] = issue_counts.get(category, 0) + 1
        ok_count = sum(1 for item in images if item.get("status") == "ok" and item["quality"]["ok"])
        with_issues = sum(
            1 for item in images if item.get("status") == "ok" and not item["quality"]["ok"]
        )
        summary = {
            "images": len(images),
            "ok": ok_count,
            "with_issues": with_issues,
            "failed": len(failures),
            "issue_counts": issue_counts,
        }
        payload = {
            "schema": PREPROCESS_SCHEMA,
            "source": str(source_path),
            "params": params.to_dict(),
            "images": images,
            "summary": summary,
        }
        json_path = run.path("preprocess.json")
        write_json(json_path, payload)
        report_path = run.path("report.md")
        atomic_write_text(
            report_path,
            _preprocess_markdown(
                source=str(source_path), params=params, images=images, summary=summary
            ),
        )
        run.summary.update(summary)
        if failures and len(failures) == len(images):
            raise BrailleInputError(
                f"全部 {len(images)} 张图片均处理失败，例如：{failures[0]['error']}",
                hint="请检查图片是否损坏或格式是否正确",
            )
        return PreprocessRunResult(
            run_ref=run.ref,
            run_dir=run.dir,
            report_path=report_path,
            json_path=json_path,
            summary=summary,
            images=images,
        )


def load_preferred_phrases(path: Path) -> list[str]:
    """读取偏好词句文件：UTF-8 文本，每行一个词句，空行与 # 开头注释忽略。"""
    target = Path(path)
    if not target.is_file():
        raise BrailleInputError(
            f"找不到词句文件：{target}",
            hint="请提供 UTF-8 文本文件，每行一个教材词句或常用短语",
        )
    try:
        raw = target.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise BrailleInputError(
            f"词句文件不是 UTF-8 编码：{target}",
            hint="请把文件另存为 UTF-8 后重试",
        ) from exc
    phrases: list[str] = []
    for line in raw.splitlines():
        text = line.strip()
        if text and not text.startswith("#"):
            phrases.append(text)
    return phrases


def _resolve_infer_run(ref: str) -> tuple[str | None, str, Path, dict[str, Any]]:
    """根据运行引用读取推理结果 detections.json，并返回 (数据集名, 规范化引用, 运行目录, 内容)。"""
    text = str(ref).replace("\\", "/").strip().strip("/")
    parts = text.split("/")
    if len(parts) != 3 or any(part in {"", ".", ".."} for part in parts):
        raise BrailleInputError(
            f"推理运行引用格式不正确：{ref!r}",
            hint="请使用 <数据集>/infer/<运行编号> 的形式，例如 dsbi/infer/20261229-182202-cb29",
        )
    dataset_raw, stage, run_id = parts
    if stage != "infer":
        raise BrailleInputError(
            f"只能转写 infer 阶段的结果，当前引用阶段为 {stage!r}",
            hint="请先用 odp infer run 生成检测结果，再传入其运行引用",
        )
    run_folder = area_dir("runs") / dataset_raw / stage / run_id
    detections_path = run_folder / "detections.json"
    if not detections_path.is_file():
        raise BrailleInputError(
            f"找不到推理结果：{detections_path}",
            hint="请确认运行编号正确，且该次推理已成功保存 detections.json",
        )
    payload = read_json(detections_path)
    if not isinstance(payload, dict) or not isinstance(payload.get("images"), list):
        raise BrailleInputError(
            f"推理结果格式不正确：{detections_path}",
            hint="detections.json 需要包含 images 列表，请重新运行推理",
        )
    dataset_name = None if dataset_raw == NO_DATASET else dataset_raw
    return dataset_name, f"{dataset_raw}/{stage}/{run_id}", run_folder, payload


def _transcribe_markdown(
    *,
    infer_ref: str,
    phrases: list[str],
    images: list[dict[str, Any]],
    summary: dict[str, Any],
) -> str:
    """生成转写运行的可读报告。"""
    lines = [
        "# 盲文转写报告（现行盲文规则 → 拼音 → 中文候选）",
        "",
        f"- 推理结果：`{infer_ref}`",
        f"- 图片数：{summary['images']}",
        f"- 盲符数：{summary['cells']}",
        f"- 未能识别的点位模式：{summary['unknown_cells']}",
        f"- 可疑 token：{summary['suspicious_tokens']}",
        f"- 偏好词句数：{len(phrases)}",
        "",
        "## 方法与限制",
        "",
        "- 规则表按现行盲文声母/韵母表、声调、数字符号、常见简写与零声母拼写实现；g/k/h 在 i/ü 前变读 j/q/x，e/o 按声母区分。",
        "- 规则表按现行盲文声母/韵母/声调、数字、拉丁字母与常用标点实现；`(5,)+(2,3)` 句号、`(5,6)` 分号、`(5,)` 逗号、`(4,)` 顿号、`(5,3)` 问号、`(5,6,2)` 叹号、圆括号与书名号等已确认；省略号与成对引号按规范重复规则解析。",
        "- `(3,6)` 暂作静默标记兼容，自动转写跳过、不输出冒号；破折号与方头括号等初步映射会标为可疑；未收录的 `(4,6)` 等点位模式不猜测，输出 `〔?〕` 并标为可疑。",
        "- 中文候选用本地 jieba 词频与 pypinyin 声调构建词级索引，按原图行逐行做 Viterbi 选词选字；遇到“是一/诗”“的晚/短”等同音或省写切分时，会在整句候选里比较声调与词频。",
        "- 教材词句通过 preferred_phrases 参与整句评分并提高对应写法权重；未知拼音或词频过低的候选会标为可疑，仍需人工校对。",
        "- 本报告不声称汉字准确率；仅凭 DSBI 图像与现行盲文规则无法消除同音字歧义和标点缺失。",
        "",
        "## 逐图文本与统计",
        "",
    ]
    for item in images:
        lines.extend(
            [
                f"### {item['id']}",
                "",
                f"- 盲符数：{item['cell_count']}；行数：{item['line_count']}；可疑 token：{item['suspicious_tokens']}；未知点位：{item['unknown_cells']}",
                "",
                "```text",
                item["text"] if item["text"] else "（无检测到盲符）",
                "```",
                "",
            ]
        )
        suspicious = item.get("suspicious") or []
        if suspicious:
            lines.append("可疑位置：")
            for spot in suspicious:
                reason = "；".join(spot["reasons"]) or "需要复核"
                lines.append(
                    f"- 第 {spot['line']} 行，`{spot['text'] or spot['labels']}`（{spot['kind']}）：{reason}"
                )
            lines.append("")
    lines.extend(
        [
            "## 产物",
            "",
            "- `transcribe.json`：逐行 token（含点位标签、拼音、声调、候选字、可疑原因）与统计。",
            "- `transcription.txt`：按原图行序排列的纯文本转写结果。",
            "- `report.md`：本报告。",
            "",
        ]
    )
    return "\n".join(lines)


def transcribe_run(
    infer_ref: str,
    *,
    preferred_phrases: list[str] | None = None,
    phrases_file: Path | None = None,
) -> TranscribeRunResult:
    """把一次推理运行的 detections.json 解码并转写为中文候选文本，保存成一次 transcribe 运行。

    Args:
        infer_ref: 推理运行引用，例如 ``dsbi/infer/20261229-182202-cb29``。
        preferred_phrases: 可选的偏好词句列表（教材词句/常用短语）。
        phrases_file: 可选的偏好词句 UTF-8 文本文件（每行一条，空行与 # 注释忽略）。

    Returns:
        转写运行结果摘要。

    Raises:
        BrailleInputError: 运行引用非法、结果缺失或格式错误。
    """
    dataset_name, normalized_ref, _infer_folder, payload = _resolve_infer_run(infer_ref)
    phrases: list[str] = [str(item) for item in (preferred_phrases or []) if str(item).strip()]
    if phrases_file is not None:
        phrases.extend(load_preferred_phrases(Path(phrases_file)))
    with start_run(
        "transcribe",
        dataset=dataset_name,
        config={"infer_ref": normalized_ref, "preferred_phrases": phrases},
        command="odp braille transcribe",
    ) as run:
        run.add_input("infer", normalized_ref)
        images: list[dict[str, Any]] = []
        totals = {"cells": 0, "unknown_cells": 0, "suspicious_tokens": 0, "line_count": 0}
        for index, raw_image in enumerate(payload["images"], start=1):
            if not isinstance(raw_image, dict):
                raise BrailleInputError(
                    f"推理结果第 {index} 张图片不是对象",
                    hint="请重新运行推理生成合法的 detections.json",
                )
            detections = raw_image.get("detections", [])
            if not isinstance(detections, list):
                raise BrailleInputError(
                    f"推理结果第 {index} 张图片的 detections 不是列表",
                    hint="请重新运行推理生成合法的 detections.json",
                )
            decoded = decode_detections(_decorate_word_gaps(detections))
            convert_to_chinese(decoded, preferred_phrases=phrases)
            text = render_text(decoded)
            line_payload: list[dict[str, Any]] = []
            for line in decoded.lines:
                line_text = "".join(token.text or UNKNOWN_TEXT for token in line.tokens)
                line_payload.append(
                    {
                        "line": line.line,
                        "text": line_text,
                        "tokens": [token.to_dict() for token in line.tokens],
                        "suspicious_tokens": sum(1 for token in line.tokens if token.suspicious),
                        "unknown_cells": sum(1 for token in line.tokens if token.kind == "unknown"),
                    }
                )
            suspicious = [
                {
                    "line": token.line,
                    "kind": token.kind,
                    "text": token.text,
                    "pinyin": token.pinyin,
                    "labels": list(token.labels),
                    "reasons": list(token.reasons),
                }
                for token in decoded.tokens
                if token.suspicious
            ]
            image_id = str(raw_image.get("id") or f"image_{index}")
            item = {
                "id": image_id,
                "path": raw_image.get("path"),
                "annotated": raw_image.get("annotated"),
                "width": raw_image.get("width"),
                "height": raw_image.get("height"),
                "cell_count": decoded.cells,
                "line_count": len(decoded.lines),
                "unknown_cells": decoded.unknown_cells,
                "suspicious_tokens": decoded.suspicious_tokens,
                "text": text,
                "lines": line_payload,
                "suspicious": suspicious,
            }
            images.append(item)
            totals["cells"] += decoded.cells
            totals["unknown_cells"] += decoded.unknown_cells
            totals["suspicious_tokens"] += decoded.suspicious_tokens
            totals["line_count"] += len(decoded.lines)
        summary = {"images": len(images), **totals}
        payload_out = {
            "schema": TRANSCRIBE_SCHEMA,
            "infer_ref": normalized_ref,
            "model": payload.get("model"),
            "model_ref": payload.get("model_ref"),
            "threshold": payload.get("threshold"),
            "preferred_phrases": phrases,
            "summary": summary,
            "images": images,
        }
        json_path = run.path("transcribe.json")
        write_json(json_path, payload_out)
        text_lines = [
            "# 盲文转写结果（现行盲文 → 拼音 → 中文候选；可疑处需人工校对）",
            f"# 推理运行：{normalized_ref}",
            "",
        ]
        for image in images:
            text_lines.extend(
                [
                    f"===== {image['id']} =====",
                    image["text"] if image["text"] else "（未检测到盲符）",
                    "",
                ]
            )
        text_path = run.path("transcription.txt")
        atomic_write_text(text_path, "\n".join(text_lines))
        report_path = run.path("report.md")
        atomic_write_text(
            report_path,
            _transcribe_markdown(
                infer_ref=normalized_ref, phrases=phrases, images=images, summary=summary
            ),
        )
        run.summary.update(summary)
        return TranscribeRunResult(
            run_ref=run.ref,
            run_dir=run.dir,
            report_path=report_path,
            text_path=text_path,
            json_path=json_path,
            summary=summary,
            images=images,
        )
