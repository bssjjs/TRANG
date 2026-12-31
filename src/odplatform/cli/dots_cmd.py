"""``odp dots``：凸点数据派生、自检、模拟手机鲁棒性集与自拍入口。"""

from __future__ import annotations

from pathlib import Path

import click

from odplatform.common.paths import get_workspace
from odplatform.common.run import start_run
from odplatform.data.dots import (
    DotsDataError,
    check_dots_dataset,
    derive_dots_dataset,
    derive_mobile_dataset,
    import_selfshot,
)


def _rel(path: Path) -> str:
    """相对工作区的路径。"""
    try:
        return path.relative_to(get_workspace()).as_posix()
    except ValueError:
        return path.as_posix()


@click.group("dots", help="管理盲文凸点数据集：派生标注、自检、模拟手机测试集与自拍入口。")
def dots_group() -> None:
    """凸点数据相关子命令。"""


@dots_group.command("derive")
@click.option("--source", default="dsbi", show_default=True, help="已按页划分的 DSBI 数据集名。")
@click.option("--name", default="dsbi_dots", show_default=True, help="派生凸点数据集名。")
def derive_cmd(source: str, name: str) -> None:
    """把 DSBI 盲符格标注派生为单类凸点 YOLO 数据集。"""
    command = f"odp dots derive --source {source} --name {name}"
    with start_run("data", dataset=name, command=command) as run:
        summary = derive_dots_dataset(source, name)
        run.summary.update({"action": "derive_dots", **summary})
    click.echo(
        f"已派生凸点数据集 {name}：样本 {summary['samples']} 张，盲符格 {summary['cells']} 个，凸点 {summary['dots']} 个"
    )
    for part in ("train", "val", "test"):
        if part in summary["counts"]:
            item = summary["counts"][part]
            click.echo(f"  {part}: {item['samples']} 张 / {item['objects']} 个凸点框")
    click.echo(f"  输出目录：{_rel(get_workspace() / 'data' / 'processed' / name)}/")
    backside = summary.get("backside") or {}
    if backside:
        click.echo(
            f"  背面镜像投影检查：同页成对 {backside.get('page_pairs', 0)} 页，"
            f"平均重叠率 {backside.get('mean_overlap_ratio', 0):.2%}，"
            f"高风险样本 {len(backside.get('high_risk_samples', []))} 张"
        )


@dots_group.command("check")
@click.option("--name", default="dsbi_dots", show_default=True, help="派生凸点数据集名。")
def check_cmd(name: str) -> None:
    """检查派生凸点数据集的漏点/多点、YOLO 标签与按页划分。"""
    command = f"odp dots check --name {name}"
    with start_run("data", dataset=name, command=command) as run:
        report = check_dots_dataset(name)
        run.summary.update({"action": "check_dots", **report})
    click.echo(
        f"凸点数据集 {name}：样本 {report['samples']}，格 {report['cells']}，"
        f"期望凸点 {report['dots_expected']}，YOLO 标签 {report['yolo_labels']}；"
        f"错误 {len(report['errors'])}，警告 {len(report['warnings'])}"
    )
    for warning in report["warnings"]:
        click.echo(f"警告：{warning}")
    if report["errors"]:
        for error in report["errors"][:10]:
            click.echo(f"错误：{error}", err=True)
        raise DotsDataError(
            f"凸点数据集 {name} 自检发现 {len(report['errors'])} 个错误",
            hint="查看运行产物 summary 中的 errors，修复派生流程后重新生成",
        )
    click.echo("凸点数据集自检通过：无漏点/多点、标签一致、无按页划分泄漏")


@dots_group.command("mobile")
@click.option("--source", default="dsbi_dots", show_default=True, help="干净凸点数据集名。")
@click.option("--name", default="dsbi_dots_mobile", show_default=True, help="输出鲁棒性数据集名。")
@click.option(
    "--strength", default=1.0, show_default=True, type=float, help="手机拍摄退化强度倍率。"
)
def mobile_cmd(source: str, name: str, strength: float) -> None:
    """生成模拟手机拍摄鲁棒性测试集（透视、旋转、模糊、噪声、曝光与压缩）。"""
    if not 0.2 <= strength <= 2.0:
        raise DotsDataError("strength 应在 0.2–2.0 之间", hint="1.0 表示默认的三档手机拍摄退化强度")
    command = f"odp dots mobile --source {source} --name {name} --strength {strength}"
    with start_run("data", dataset=name, command=command) as run:
        summary = derive_mobile_dataset(source, name, strength=strength)
        run.summary.update({"action": "mobile_dots", **summary})
    click.echo(
        f"已生成模拟手机拍摄鲁棒性数据集 {name}：样本 {summary['samples']} 张，凸点框 {summary['dots']} 个"
    )
    for part, item in summary["counts"].items():
        click.echo(f"  {part}: {item['samples']} 张 / {item['objects']} 个凸点框")
    click.echo(f"  变体：{'、'.join(summary['variants'])}")
    click.echo(f"  输出目录：{_rel(get_workspace() / 'data' / 'processed' / name)}/")


@dots_group.command("selfshot")
@click.argument("directory", type=click.Path(path_type=Path))
@click.option("--name", required=True, help="自拍数据集名（保存到 data/raw/selfshot/<name>/）。")
def selfshot_cmd(directory: Path, name: str) -> None:
    """导入手机自拍未标注图片，登记到 data/raw/selfshot/<name>/。"""
    result = import_selfshot(directory, name)
    click.echo(
        f"自拍数据入口 {name}：新导入 {result['imported']} 张，跳过重复/无法解码 {result['skipped']} 张，"
        f"累计 {result['total']} 张"
    )
    click.echo(f"  保存目录：{_rel(Path(result['directory']))}/")
    click.echo("  注意：自拍图片为未标注数据，不会自动进入训练；需人工标注后再作为训练集使用。")
