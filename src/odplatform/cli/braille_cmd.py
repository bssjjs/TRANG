"""odp braille：盲文图像预处理、质量校验与规则转写命令。"""

from __future__ import annotations

from pathlib import Path

import click

from odplatform.braille.preprocess import PreprocessParams
from odplatform.braille.service import preprocess_path, transcribe_run
from odplatform.common.errors import OdpError


@click.group(name="braille", help="盲文图像预处理、质量校验与规则转写。")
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
