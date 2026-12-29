"""``odp model``：训练对比、按验证集选优并归档模型。"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import click

from odplatform.common.naming import check_name
from odplatform.model.config import load_model_config
from odplatform.model.service import build_model, compare_runs


def _load(config_path: Path | None, dataset: str | None):
    cfg = load_model_config(config_path)
    if dataset is not None:
        cfg = replace(cfg, dataset=check_name(dataset, "数据集名"))
    return cfg


@click.group(help="模型对比、选优、归档与别名管理。")
def model_group() -> None:
    """模型相关子命令。"""


@model_group.command("compare")
@click.option(
    "--config",
    "config_path",
    type=click.Path(path_type=Path),
    default=None,
    help="模型配置路径，默认 configs/models.yaml。",
)
@click.option("--dataset", default=None, help="覆盖配置中的数据集名。")
def compare_cmd(config_path: Path | None, dataset: str | None) -> None:
    """汇总全部训练运行并写出对比报告（不归档模型）。"""
    cfg = _load(config_path, dataset)
    comparison = compare_runs(cfg)
    files = comparison["files"]
    selection = comparison["selection"]
    click.echo(f"对比报告：{files['markdown']}")
    click.echo(f"对比数据：{files['json']}")
    rows = comparison["rows"]
    click.echo("验证集排名（前 5）：")
    for rank, row in enumerate(rows[:5], start=1):
        click.echo(
            f"  {rank}. {row['run_id']}  {row['config_name']}  "
            f"mAP50={row['mAP50']:.4f}  mAP50-95={row['mAP50_95']:.4f}  "
            f"P={row['precision']:.4f}  R={row['recall']:.4f}"
        )
    if selection.get("chosen_run_id"):
        click.echo(
            f"将选用：{selection['chosen_run_id']}（{selection['chosen_config_name']}），门槛通过={selection['gate_ok']}"
        )
    else:
        click.echo(f"暂无满足门槛的运行；最佳候选：{selection.get('best_candidate_run_id', '—')}")


@model_group.command("build")
@click.option(
    "--config",
    "config_path",
    type=click.Path(path_type=Path),
    default=None,
    help="模型配置路径，默认 configs/models.yaml。",
)
@click.option("--dataset", default=None, help="覆盖配置中的数据集名。")
def build_cmd(config_path: Path | None, dataset: str | None) -> None:
    """按验证集选优并归档最佳模型（权重、阈值、ONNX、模型卡、别名）。"""
    cfg = _load(config_path, dataset)
    card = build_model(cfg)
    threshold = card["threshold"]
    click.echo(f"模型归档完成：{card['model_dir']}/")
    click.echo(f"来源训练运行：{card['source_run']}（{card['source_config']}）")
    val = card["val"]["metrics"]
    click.echo(
        f"验证集：mAP50={val['mAP50']:.4f}  mAP50-95={val['mAP50_95']:.4f}  "
        f"P={val['precision']:.4f}  R={val['recall']:.4f}"
    )
    click.echo(
        f"置信度阈值：{threshold['selected']:.2f}（验证集 F1 最优；判据：{threshold['criterion']}）"
    )
    click.echo(f"模型卡：{card['model_dir']}/README.md")
    click.echo(f"模型元数据：{card['model_dir']}/model.json")
    click.echo(f"ONNX：{card['model_dir']}/model.onnx")
    if card.get("aliases"):
        aliases = "、".join(f"{alias} -> {target}" for alias, target in card["aliases"].items())
        click.echo(f"别名：{aliases}")
