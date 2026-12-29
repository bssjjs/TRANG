"""``odp infer``：使用已归档盲文模型对单张图片或图片文件夹执行推理。"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import click

from odplatform.common.naming import check_name
from odplatform.infer.service import DEFAULT_NMS_IOU, run_inference
from odplatform.model.config import load_model_config


@click.group(help="推理已归档盲文模型：输出盲符框、类别、置信度与阅读顺序，并保存标注图。")
def infer_group() -> None:
    """推理相关子命令。"""


@infer_group.command("run")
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
@click.option("--imgsz", type=int, default=None, help="覆盖推理尺寸；默认使用模型卡的训练配置。")
@click.option("--batch", type=int, default=None, help="覆盖批大小；默认使用模型卡的训练配置。")
@click.option("--device", default=None, help="覆盖设备；默认使用模型卡的训练配置。")
@click.option("--max-det", "max_det", type=int, default=None, help="每张图最多保留的检测框数。")
@click.option(
    "--conf",
    type=float,
    default=None,
    help="覆盖模型卡在验证集上选定的置信度阈值。",
)
@click.option(
    "--iou",
    type=float,
    default=DEFAULT_NMS_IOU,
    show_default=True,
    help="NMS 的 IoU 阈值。",
)
@click.option(
    "--dedupe-iou",
    "dedupe_iou",
    type=float,
    default=None,
    help="可选的类别无关重复框抑制阈值（如 0.8），默认关闭。",
)
@click.option(
    "--save-annotated/--no-save-annotated",
    default=True,
    show_default=True,
    help="是否在运行目录的 annotated/ 下保存带框标注图。",
)
def run_cmd(
    source: Path,
    config_path: Path | None,
    dataset: str | None,
    model_ref: str,
    imgsz: int | None,
    batch: int | None,
    device: str | None,
    max_det: int | None,
    conf: float | None,
    iou: float,
    dedupe_iou: float | None,
    save_annotated: bool,
) -> None:
    """对单张图片或文件夹执行推理，结果写入 runs/<数据集>/infer/<运行编号>/。"""
    cfg = load_model_config(config_path)
    if dataset is not None:
        cfg = replace(cfg, dataset=check_name(dataset, "数据集名"))
    options: dict[str, object] = {
        "model_ref": model_ref,
        "imgsz": imgsz,
        "batch": batch,
        "device": device,
        "max_det": max_det,
        "conf": conf,
        "iou": iou,
        "save_annotated": save_annotated,
    }
    if dedupe_iou is not None:
        options["dedupe_iou"] = dedupe_iou
    result = run_inference(cfg, source, **options)  # type: ignore[arg-type]
    payload = result["payload"]
    summary = payload["summary"]
    model_text = payload["model"]
    if payload.get("model_alias"):
        model_text += f"（别名 {payload['model_alias']}）"
    threshold_text = "模型卡验证集选定" if payload["threshold_source"] == "card" else "命令行覆盖"
    click.echo(f"推理完成：{result['dataset']}/infer/{result['run_id']}")
    click.echo(
        f"模型：{model_text}；置信度阈值 {payload['threshold']:.2f}（{threshold_text}）；"
        f"NMS IoU {payload['iou']:.2f}"
    )
    if payload.get("dedupe_iou") is not None:
        click.echo(
            f"后处理：重复框抑制 IoU>{payload['dedupe_iou']:.2f}，"
            f"抑制 {summary.get('dedupe_removed', 0)} 个原始预测"
        )
    click.echo(
        f"输入：{payload['source']}（{summary['images']} 张图片）；"
        f"检出盲符 {summary['detections']} 个，{summary['images_with_detections']} 张图有检出"
    )
    images = payload["images"]
    if len(images) <= 20:
        for image in images:
            click.echo(f"  {image['id']}：{image['count']} 个盲符，{image['line_count']} 行")
    else:
        click.echo("  逐图统计见 report.md")
    base = f"runs/{result['dataset']}/infer/{result['run_id']}"
    click.echo(f"结果：{base}/detections.json")
    click.echo(f"报告：{base}/report.md")
    if payload["save_annotated"]:
        click.echo(f"标注图：{base}/annotated/")
