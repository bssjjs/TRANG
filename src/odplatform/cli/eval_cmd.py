"""``odp eval``：对最终模型在测试集上做一次评估并输出误差分析。"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import click

from odplatform.common.naming import check_name
from odplatform.eval.service import evaluate_test
from odplatform.model.config import load_model_config


@click.group(help="评估已归档模型：测试集只评估一次，输出 mAP、阈值化指标与误差分析。")
def eval_group() -> None:
    """评估相关子命令。"""


@eval_group.command("run")
@click.option(
    "--config",
    "config_path",
    type=click.Path(path_type=Path),
    default=None,
    help="模型配置路径，默认 configs/models.yaml。",
)
@click.option("--dataset", default=None, help="覆盖配置中的数据集名。")
@click.option("--model", "model_ref", required=True, help="模型别名、模型名或训练 run_id。")
@click.option(
    "--part",
    type=click.Choice(["test"]),
    default="test",
    show_default=True,
    help="只允许 test：测试集只对最终模型评估一次。",
)
@click.option(
    "--iou", "iou_threshold", type=float, default=0.5, show_default=True, help="匹配 IoU 阈值。"
)
@click.option("--imgsz", type=int, default=None, help="覆盖推理尺寸；默认使用训练配置。")
@click.option("--batch", type=int, default=None, help="覆盖批大小；默认使用训练配置。")
@click.option("--device", default=None, help="覆盖设备；默认使用训练配置。")
@click.option("--max-det", "max_det", type=int, default=None, help="每张图最多保留的预测框数。")
def run_cmd(
    config_path: Path | None,
    dataset: str | None,
    model_ref: str,
    part: str,
    iou_threshold: float,
    imgsz: int | None,
    batch: int | None,
    device: str | None,
    max_det: int | None,
) -> None:
    """在 test 划分上评估一次；若使用归档模型，则把报告回写到模型卡。"""
    del part  # 仅支持 test，保留参数用于显式表明意图
    cfg = load_model_config(config_path)
    if dataset is not None:
        cfg = replace(cfg, dataset=check_name(dataset, "数据集名"))
    result = evaluate_test(
        cfg,
        model_ref,
        iou_threshold=iou_threshold,
        imgsz=imgsz,
        batch=batch,
        device=device,
        max_det=max_det,
    )
    report = result["report"]
    overall = report["overall"]
    model = result["model"]
    click.echo(f"测试评估完成：{result['dataset']}/eval/{result['run_id']}")
    click.echo(
        f"模型：{model['name']}"
        + (f"（别名 {model['alias']}）" if model.get("alias") else "")
        + f"；来源训练运行 {model['source_run']}"
    )
    click.echo(
        f"测试集：{overall['images']} 张图片，{overall['gt']} 个标注框，阈值 {report['threshold']:.2f}"
    )
    click.echo(
        f"阈值化指标：P={overall['precision']:.4f}  R={overall['recall']:.4f}  "
        f"F1={overall['f1']:.4f}  定位召回={overall['localization_recall']:.4f}"
    )
    if "mAP50" in overall:
        click.echo(
            f"mAP（Ultralytics 验证器）：mAP50={overall.get('mAP50', 0):.4f}  "
            f"mAP50-95={overall.get('mAP50_95', 0):.4f}"
        )
    click.echo(
        f"误差：TP={overall['tp']}  FP={overall['fp']}  FN={overall['fn']}；"
        f"错误样例 {len(report['errors']['misclassifications'])} 个误识 / "
        f"{len(report['errors']['false_positives'])} 个误检已记录"
    )
    click.echo(f"完整报告：runs/{result['dataset']}/eval/{result['run_id']}/report.md")
    if model.get("archive"):
        click.echo(f"模型卡已更新：{model['archive']}/README.md")
