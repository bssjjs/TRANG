"""质检报告的数据结构与 Markdown 渲染。

报告既写机器可读的 report.json，也写人看的 report.md；本文件不读数据，只负责整理与排版。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

LEVEL_TEXT = {"error": "错误", "warning": "警告", "info": "说明"}
SPLIT_TEXT = {"train": "训练集", "val": "验证集", "test": "测试集"}


@dataclass(frozen=True)
class Finding:
    """质检中的一条发现。"""

    level: str  # error / warning / info
    code: str  # 机器可读的检查项名称，例如 label.out_of_bounds
    message: str
    sample: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """转成写进 report.json 的字典。"""
        data: dict[str, Any] = {"level": self.level, "code": self.code, "message": self.message}
        if self.sample is not None:
            data["sample"] = self.sample
        return data


@dataclass(frozen=True)
class CheckReport:
    """一次数据质检的结果摘要。

    Attributes:
        dataset: 数据集名称。
        out_dir: 本次质检的运行目录。
        report_md: Markdown 报告路径。
        report_json: JSON 报告路径。
        samples_dir: 抽样叠加图所在目录。
        errors: 错误列表（数据或文件不一致，需要修复）。
        warnings: 警告列表（数据可用，但训练或评估时需要留意）。
        infos: 说明列表。
        overlays: 生成的叠加图路径。
        mosaic: 拼接预览图路径；没有可画样本时为 None。
    """

    dataset: str
    out_dir: Path
    report_md: Path
    report_json: Path
    samples_dir: Path
    errors: tuple[Finding, ...]
    warnings: tuple[Finding, ...]
    infos: tuple[Finding, ...]
    overlays: tuple[Path, ...]
    mosaic: Path | None


def render_markdown(payload: dict[str, Any]) -> str:
    """把质检报告的 JSON 内容渲染成 Markdown。"""
    summary = payload["summary"]
    lines: list[str] = [f"# 数据集质量报告：`{payload['dataset']}`", ""]
    failed = summary["errors"] > 0
    verdict = "未通过（存在错误，修复后重新质检）" if failed else "通过"
    lines.append(
        f"**结论：{verdict}** ｜ 错误 {summary['errors']} 个，警告 {summary['warnings']} 个，"
        f"说明 {summary['infos']} 条 ｜ 运行 `{payload.get('run', '')}`"
    )
    lines.append("")

    lines += ["## 数据概览", "", "| 项目 | 数值 |", "| --- | --- |"]
    statuses = summary["statuses"]
    lines += [
        f"| 样本总数 | {summary['samples']} 张 |",
        f"| 标注框总数 | {summary['objects']} 个 |",
        f"| 类别数 | {summary['classes']} 个（配置类别表） |",
        f"| 有标注 / 无目标 / 未标注 | {statuses['labeled']} / {statuses['no_objects']} / {statuses['unlabeled']} 张 |",
        f"| 负样本（no_objects） | {statuses['no_objects']} 张 |",
        f"| 小目标（短边 < {summary['boxes']['small_threshold']} 像素） | "
        f"{summary['boxes']['small']} 个（{summary['boxes']['small_ratio']:.1%}） |",
        f"| 类别不均衡倍数（最多 / 最少，非零） | {summary['imbalance_text']} |",
        "",
    ]

    lines += [
        "## 划分概览",
        "",
        "| 集合 | 样本数 | 标注框数 | 有标注 | 负样本 | 未标注 | 覆盖类别 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for split in ("train", "val", "test"):
        item = payload["splits"][split]
        lines.append(
            f"| {SPLIT_TEXT[split]} | {item['samples']} | {item['objects']} | {item['labeled']} | "
            f"{item['no_objects']} | {item['unlabeled']} | {item['classes_present']} |"
        )
    lines.append("")
    notes = payload.get("notes") or []
    if notes:
        lines += ["**划分说明：**", ""] + [f"- {note}" for note in notes] + [""]

    images = summary["image_sizes"]
    exif = summary["exif_rotated"]
    lines += ["## 图像与标注检查", ""]
    if images["count"]:
        lines.append(
            f"- 已读取图像 {images['count']} 张；宽 {images['min_width']}–{images['max_width']} 像素，"
            f"高 {images['min_height']}–{images['max_height']} 像素。"
        )
    else:
        lines.append("- 没有成功读取到图像。")
    lines.append(
        f"- EXIF 带旋转标记的图像：{exif} 张；无法读取 {summary['counts']['image.unreadable']} 张；"
        f"尺寸与样本清单不一致 {summary['counts']['image.dimensions']} 张；"
        f"过小图像 {summary['counts']['image.too_small']} 张。"
    )
    lines.append(
        f"- 标注：共 {summary['objects']} 个框；越界 {summary['counts']['label.out_of_bounds']} 个；"
        f"未知类别 {summary['counts']['label.unknown_class']} 个；重复框 {summary['counts']['label.duplicate']} 个；"
        f"标注文件缺失 {summary['counts']['label.missing']} 个；样本清单与 YOLO 标注不一致的样本 "
        f"{summary['counts']['label.inconsistent']} 张。"
    )
    duplicates = summary.get("duplicates") or {}
    duplicate_groups = duplicates.get(
        "groups", summary["counts"]["image.duplicate"] + summary["counts"]["label.conflict"]
    )
    lines.append(
        f"- 跨样本重复图像：重复组 {duplicate_groups} 组（涉及 {duplicates.get('images', 0)} 张）；"
        f"同图同标警告 {summary['counts']['image.duplicate']} 组；"
        f"同图异标冲突 {summary['counts']['label.conflict']} 组。"
    )
    lines.append(
        f"- 划分：页面级泄漏 {summary['counts']['split.page_leak']} 处；"
        f"同书/同组跨集合警告 {summary['counts']['split.book_overlap'] + summary['counts']['split.group_overlap']} 条；"
        f"YOLO 训练目录缺失或多出文件 {summary['counts']['yolo.missing_image'] + summary['counts']['yolo.missing_label'] + summary['counts']['yolo.extra_file']} 项。"
    )
    lines.append("")

    lines += [
        "## 类别分布",
        "",
        "| 类别 | 训练 | 验证 | 测试 | 合计 |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    counts = payload["class_counts"]
    for name in payload["classes"]:
        lines.append(
            f"| {name} | {counts['train'].get(name, 0)} | {counts['val'].get(name, 0)} | "
            f"{counts['test'].get(name, 0)} | {counts['overall'].get(name, 0)} |"
        )
    lines.append("")

    findings = payload["findings"]
    for level in ("error", "warning", "info"):
        group = [finding for finding in findings if finding["level"] == level]
        lines += [f"## {LEVEL_TEXT[level]}清单（{len(group)} 条）", ""]
        if not group:
            lines += ["（无）", ""]
            continue
        for finding in group:
            sample = f"〔{finding['sample']}〕 " if finding.get("sample") else ""
            lines.append(f"- `{finding['code']}` {sample}{finding['message']}")
        lines.append("")

    lines += ["## 抽样可视化", ""]
    mosaic = payload.get("mosaic")
    overlays = payload.get("overlays") or []
    if mosaic:
        lines += [f"![抽样叠加图]({mosaic})", ""]
    if overlays:
        lines += ["| 集合 | 样本 | 叠加图 |", "| --- | --- | --- |"]
        for item in overlays:
            lines.append(
                f"| {SPLIT_TEXT.get(item['split'], item['split'])} | `{item['sample']}` | `{item['file']}` |"
            )
        lines.append("")
    else:
        lines += ["没有可画的已标注样本（没有生成叠加图）。", ""]

    lines += [
        "## 说明",
        "",
        "- 小目标按原始图像中的标注框短边（`min(宽, 高)`）小于 16 像素统计；不改变训练输入尺寸。",
        "- 跨样本重复图像按图片文件内容的 SHA-256 判定；同图同标只作警告，同图异标是错误，需先确认是否应合并样本或修正标注。",
        "- 同书跨集合若来自官方页面/图片级清单，这里保留官方划分并给出警告，不擅自重划；页面级泄漏才是错误。",
        "- 类别不均衡倍数与缺失类别只作训练提示；是否增广、重采样或调整类别权重由后续训练决定。",
        "",
    ]
    return "\n".join(lines)
