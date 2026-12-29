"""odp braille：盲文图像预处理、转写、人工校对、导出与端到端流水线命令。"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import click

from odplatform.braille.artifacts import run_dir_for_ref
from odplatform.braille.export import export_transcription
from odplatform.braille.pipeline import run_pipeline
from odplatform.braille.preprocess import PreprocessParams
from odplatform.braille.proofread import apply_proofread, create_proofread
from odplatform.braille.service import preprocess_path, transcribe_run
from odplatform.common.errors import OdpError
from odplatform.common.naming import check_name
from odplatform.infer.service import DEFAULT_NMS_IOU
from odplatform.model.config import load_model_config


@click.group(
    name="braille",
    help="盲文图像预处理、规则转写、人工校对、导出与端到端流水线。",
)
def braille_group() -> None:
    """盲文能力命令组。"""


@braille_group.command("preprocess", help="批量灰度化、去噪、倾斜校正、凸点增强并输出质量报告。")
@click.option(
    "--source",
    "-s",
    required=True,
    type=click.Path(exists=True, path_type=Path),
    help="图片文件或图片目录。",
)
@click.option("--dataset", "-d", default=None, help="运行归属的数据集名（可选）。")
@click.option("--recursive", is_flag=True, help="目录输入时递归处理子目录。")
@click.option(
    "--max-side", type=int, default=0, show_default=True, help="长边上限，0 表示保持原图尺寸。"
)
@click.option(
    "--max-skew", type=float, default=8.0, show_default=True, help="允许倾斜校正的最大角度（度）。"
)
@click.option(
    "--blur-threshold",
    type=float,
    default=40.0,
    show_default=True,
    help="清晰度下限（拉普拉斯方差）。",
)
@click.option(
    "--min-contrast", type=float, default=12.0, show_default=True, help="对比度下限（灰度标准差）。"
)
@click.option("--min-side", type=int, default=320, show_default=True, help="允许的最短边像素数。")
@click.option(
    "--polarity",
    type=click.Choice(["auto", "dark", "light"]),
    default="auto",
    show_default=True,
    help="凸点极性：自动、暗点或亮点。",
)
@click.option(
    "--dot-kernel", type=int, default=15, show_default=True, help="凸点增强形态学核大小（正奇数）。"
)
@click.option(
    "--min-dot-area", type=int, default=4, show_default=True, help="二值图保留的最小连通域面积。"
)
def preprocess_cmd(
    source: Path,
    dataset: str | None,
    recursive: bool,
    max_side: int,
    max_skew: float,
    blur_threshold: float,
    min_contrast: float,
    min_side: int,
    polarity: str,
    dot_kernel: int,
    min_dot_area: int,
) -> None:
    """执行预处理运行并打印摘要。"""
    params = PreprocessParams(
        max_side=max_side,
        max_skew_deg=max_skew,
        blur_threshold=blur_threshold,
        min_contrast=min_contrast,
        min_side=min_side,
        polarity=polarity,
        dot_kernel=dot_kernel,
        min_dot_area=min_dot_area,
    )
    result = preprocess_path(source, params=params, dataset=dataset, recursive=recursive)
    summary = result.summary
    click.echo(f"预处理完成：{result.run_ref}")
    click.echo(
        f"图片 {summary['images']} 张：通过 {summary['ok']}，需关注 {summary['with_issues']}，失败 {summary['failed']}"
    )
    if summary["issue_counts"]:
        parts = "，".join(f"{key}={value}" for key, value in summary["issue_counts"].items())
        click.echo(f"问题分布：{parts}")
    click.echo(f"报告：{result.report_path}")
    click.echo(f"元数据：{result.json_path}")


@braille_group.command(
    "transcribe", help="把一次 infer 运行的检测结果按现行盲文规则转写为中文候选文本。"
)
@click.argument("infer_ref")
@click.option(
    "--phrases",
    "phrases_file",
    type=click.Path(exists=True, path_type=Path),
    default=None,
    help="偏好词句 UTF-8 文本文件，每行一条，空行和 # 注释忽略。",
)
@click.option("--phrase", "preferred", multiple=True, help="直接指定的偏好词句，可重复。")
def transcribe_cmd(infer_ref: str, phrases_file: Path | None, preferred: tuple[str, ...]) -> None:
    """执行转写运行并打印摘要与预览。"""
    if not infer_ref.strip():
        raise OdpError("推理运行引用不能为空", hint="请传入 <数据集>/infer/<运行编号>")
    result = transcribe_run(
        infer_ref,
        preferred_phrases=list(preferred),
        phrases_file=phrases_file,
    )
    summary = result.summary
    click.echo(f"转写完成：{result.run_ref}")
    click.echo(
        f"图片 {summary['images']} 张，盲符 {summary['cells']} 个："
        f"未知点位 {summary['unknown_cells']}，可疑 token {summary['suspicious_tokens']}"
    )
    for image in result.images[:3]:
        preview = image["text"].replace("\n", " / ")
        if len(preview) > 120:
            preview = preview[:120] + "…"
        click.echo(f"[{image['id']}] {preview or '（未检测到盲符）'}")
    click.echo(f"文本：{result.text_path}")
    click.echo(f"报告：{result.report_path}")


@braille_group.command(
    "pipeline",
    help="端到端执行：预处理与质量校验 → 推理 → 转写 → 校对模板 → TXT/Word/标注图导出。",
)
@click.argument("source", type=click.Path(exists=True, path_type=Path))
@click.option(
    "--config",
    "config_path",
    type=click.Path(path_type=Path),
    default=None,
    help="模型配置路径，默认 configs/models.yaml。",
)
@click.option("--dataset", default=None, help="覆盖配置中的数据集名。")
@click.option(
    "--model",
    "model_ref",
    default="production",
    show_default=True,
    help="模型别名、已归档模型名或训练 run_id。",
)
@click.option("--conf", type=float, default=None, help="覆盖模型卡的置信度阈值。")
@click.option(
    "--iou",
    type=float,
    default=DEFAULT_NMS_IOU,
    show_default=True,
    help="YOLO NMS 的 IoU 阈值。",
)
@click.option(
    "--dedupe/--no-dedupe",
    default=True,
    show_default=True,
    help="是否启用类别无关重复框抑制后处理。",
)
@click.option(
    "--dedupe-iou",
    default=0.8,
    type=float,
    show_default=True,
    help="重复框抑制的 IoU 阈值，仅 --dedupe 时生效。",
)
@click.option(
    "--phrases",
    "phrases_file",
    type=click.Path(exists=True, path_type=Path),
    default=None,
    help="偏好词句 UTF-8 文本文件，每行一条，空行和 # 注释忽略。",
)
@click.option("--phrase", "preferred", multiple=True, help="直接指定的偏好词句，可重复。")
@click.option(
    "--formats",
    default="txt,docx,images",
    show_default=True,
    help="导出格式，逗号分隔：txt、docx、images。",
)
@click.option("--title", default=None, help="导出文档标题。")
@click.option(
    "--proofread/--no-proofread",
    default=True,
    show_default=True,
    help="是否生成人工校对稿模板。",
)
def pipeline_cmd(
    source: Path,
    config_path: Path | None,
    dataset: str | None,
    model_ref: str,
    conf: float | None,
    iou: float,
    dedupe: bool,
    dedupe_iou: float,
    phrases_file: Path | None,
    preferred: tuple[str, ...],
    formats: str,
    title: str | None,
    proofread: bool,
) -> None:
    """执行端到端流水线并打印各阶段运行引用与导出产物。"""
    cfg = load_model_config(config_path)
    if dataset is not None:
        cfg = replace(cfg, dataset=check_name(dataset, "数据集名"))
    result = run_pipeline(
        cfg,
        source,
        model_ref=model_ref,
        conf=conf,
        iou=iou,
        dedupe_iou=dedupe_iou if dedupe else None,
        preferred_phrases=list(preferred),
        phrases_file=phrases_file,
        formats=formats,
        title=title,
        make_proofread=proofread,
    )
    click.echo(f"端到端流水线完成：{result.dataset}（来源 {result.source}）")
    pre = result.preprocess_summary
    click.echo(
        f"预处理：{result.preprocess_ref}（{pre['images']} 张；通过 {pre['ok']}，"
        f"需关注 {pre['with_issues']}，失败 {pre['failed']}）"
    )
    infer = result.infer_summary
    dedupe_note = (
        f"，后处理抑制 {infer['dedupe_removed']} 个原始预测" if "dedupe_removed" in infer else ""
    )
    click.echo(
        f"推理：{result.infer_ref}（{infer['images']} 张，检出 {infer['detections']} 个盲符"
        f"{dedupe_note}）"
    )
    trans = result.transcribe_summary
    click.echo(
        f"转写：{result.transcribe_ref}（{trans['cells']} 个盲符，"
        f"未知点位 {trans['unknown_cells']}，可疑 token {trans['suspicious_tokens']}）"
    )
    if result.proofread_ref is not None:
        proof = result.proofread_summary or {}
        click.echo(
            f"校对稿：{result.proofread_ref}（{proof.get('images', 0)} 张，"
            f"{proof.get('lines', 0)} 行，可疑行 {proof.get('suspicious_lines', 0)}）"
        )
    click.echo(f"导出：{result.export_ref}")
    export_dir = run_dir_for_ref(result.export_ref, allowed_stages={"export"})[3]
    for kind, relative in result.export_files.items():
        if relative:
            click.echo(f"  {kind}：{export_dir / relative}")
    click.echo(
        "提示：当前导出为自动转写稿；人工修改校对稿并 apply 后，"
        "可对 reviewed 运行再执行 odp braille export。"
    )


@braille_group.group("proofread", help="生成人工校对稿、校验并保存用户修改后的 reviewed 运行。")
def proofread_group() -> None:
    """人工校对外层命令组。"""


@proofread_group.command("init", help="从一次 transcribe 运行生成可编辑的 proofread.json 校对稿。")
@click.argument("transcribe_ref")
def proofread_init_cmd(transcribe_ref: str) -> None:
    """生成校对稿并打印运行引用与路径。"""
    result = create_proofread(transcribe_ref)
    summary = result.summary
    click.echo(f"校对稿已生成：{result.run_ref}")
    click.echo(
        f"图片 {summary['images']} 张，共 {summary['lines']} 行："
        f"自动标记可疑行 {summary['suspicious_lines']} 行"
    )
    click.echo(f"校对稿：{result.sheet_path}")
    click.echo(f"原稿：{result.original_text_path}")
    click.echo(f"说明：{result.report_path}")
    click.echo("请只修改每行 text 与每张图片的 notes，然后执行 odp braille proofread apply。")


@proofread_group.command(
    "apply", help="校验修改后的校对稿并保存为新的 reviewed 运行（不覆盖原稿）。"
)
@click.argument("proofread_ref")
@click.argument("edited", type=click.Path(exists=True, dir_okay=False, path_type=Path))
def proofread_apply_cmd(proofread_ref: str, edited: Path) -> None:
    """保存人工校对结果并打印摘要。"""
    result = apply_proofread(proofread_ref, edited)
    summary = result.summary
    click.echo(f"校对结果已保存：{result.run_ref}")
    click.echo(
        f"图片 {summary['images']} 张，共 {summary['lines']} 行；"
        f"修改 {summary['changed_images']} 张图片的 {summary['changed_lines']} 行"
    )
    click.echo(f"文本：{result.text_path}")
    click.echo(f"报告：{result.report_path}")


@braille_group.command(
    "export",
    help="把 transcribe、proofread 或 reviewed 运行导出为 TXT、Word 与标注图目录。",
)
@click.argument("ref")
@click.option(
    "--formats",
    default="txt,docx,images",
    show_default=True,
    help="导出格式，逗号分隔：txt、docx、images。",
)
@click.option("--title", default=None, help="导出文档标题。")
def export_cmd(ref: str, formats: str, title: str | None) -> None:
    """导出文档与标注图并打印产物路径。"""
    result = export_transcription(ref, formats=formats, title=title)
    summary = result.summary
    click.echo(f"导出完成：{result.run_ref}")
    click.echo(
        f"来源：{result.payload['source_ref']}（{result.payload['source_stage']}，"
        f"{'已校对' if result.payload['status'] == 'reviewed' else '未校对'}）"
    )
    click.echo(
        f"图片 {summary['images']} 张，共 {summary['lines']} 行；"
        f"修改 {summary['changed_lines']} 行，可疑行 {summary['suspicious_lines']} 行"
    )
    for kind, relative in result.files.items():
        if relative:
            click.echo(f"  {kind}：{result.run_dir / relative}")
    click.echo(f"报告：{result.report_path}")
