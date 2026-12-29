"""``odp train``：读取训练配置，运行 YOLO 训练与验证，输出关键结果。"""

from __future__ import annotations

import click

from odplatform.train.config import load_train_config
from odplatform.train.service import run_training


@click.group(help="训练 YOLO 模型并记录实验产物。")
def train_group() -> None:
    """训练相关子命令。"""


@train_group.command("run")
@click.argument("name")
def run_cmd(name: str) -> None:
    """按 configs/train/<NAME>.yaml 训练，并在验证集上复验最佳权重。"""
    cfg = load_train_config(name)
    result = run_training(cfg)
    summary = result.summary
    click.echo(f"训练完成：{result.run_ref}")
    click.echo(
        f"最佳轮次：{summary['best_epoch']} / {summary['epochs_completed']}（计划 {summary['epochs_requested']} 轮）"
    )
    click.echo(
        f"最佳轮验证指标：P={summary['precision']:.3f} "
        f"R={summary['recall']:.3f} mAP50={summary['mAP50']:.3f} "
        f"mAP50-95={summary['mAP50_95']:.3f}"
    )
    if summary.get("vram_peak_mb") is not None:
        click.echo(f"显存峰值：{summary['vram_peak_mb']:.1f} MB")
    click.echo(f"最佳权重：{result.best_weights}")
    click.echo(f"指标与产物清单：{result.run_dir / 'metrics.json'}")
    click.echo(f"完整日志：{result.run_dir / 'run.log'}")
    tracking = summary.get("mlflow") or {}
    if tracking.get("status") == "tracked":
        click.echo(
            f"MLflow 实验：{tracking.get('experiment')} / {tracking.get('run_name')} "
            f"({tracking.get('run_id')})"
        )
        click.echo(f"MLflow 追踪地址：{tracking.get('tracking_uri')}")
    elif tracking.get("status") == "failed":
        click.echo(f"MLflow 追踪未成功（训练结果不受影响）：{tracking.get('error', '未知错误')}")
