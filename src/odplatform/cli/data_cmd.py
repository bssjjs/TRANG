"""odp data：管理数据集。这一阶段是配置初稿与格式转换（ADR 0013）。"""

import click

from odplatform.common.paths import get_workspace, processed_dir
from odplatform.common.run import start_run
from odplatform.data.convert.service import convert_dataset, new_dataset_config
from odplatform.data.core.config import load_dataset_config
from odplatform.data.core.manifest import read_manifest
from odplatform.data.split.service import split_dataset
from odplatform.data.validate.errors import CheckError
from odplatform.data.validate.service import check_dataset

STATUS_TEXT = {"labeled": "已标注", "no_objects": "无目标", "unlabeled": "未标注"}


def _rel(path) -> str:
    """相对工作区的路径，输出时更短、换台电脑也看得懂。"""
    return path.relative_to(get_workspace()).as_posix()


@click.group("data")
def data_group() -> None:
    """管理数据集：生成配置、读取、转换格式。"""


@data_group.command("new")
@click.argument("name", metavar="数据集")
@click.option(
    "--format",
    "fmt",
    required=True,
    metavar="格式",
    help="原始数据的格式，例如 voc、coco、yolo、labelme。",
)
@click.option(
    "--source",
    default=None,
    metavar="目录",
    help="原始数据目录，相对 data/raw/；不写时与数据集同名。",
)
def new_cmd(name: str, fmt: str, source: str | None) -> None:
    """为数据集生成一份配置初稿；已有的文件不覆盖。"""
    result = new_dataset_config(name, fmt, source=source)
    if not result.created:
        click.echo(f"配置已存在，没有改动：{_rel(result.path)}")
        return
    click.echo(f"已生成配置初稿：{_rel(result.path)}")
    if result.classes:
        click.echo(
            f"  从原始数据统计出 {len(result.classes)} 个类别：{'、'.join(result.classes)}（顺序就是编号，请确认）"
        )
    else:
        click.echo(
            f"  还没有统计出类别：把数据放进 data/raw/{source or name}/（里面怎么摆都可以），"
            "删掉这份初稿，再执行一次"
        )


@data_group.command("convert")
@click.argument("name", metavar="数据集")
@click.option(
    "--to", "target", required=True, metavar="格式", help="目标格式，例如 yolo、coco、voc。"
)
def convert_cmd(name: str, target: str) -> None:
    """把数据集读成统一表示，写出样本清单和目标格式。"""
    cfg = load_dataset_config(name)
    with start_run("data", dataset=name, command=f"odp data convert {name} --to {target}") as run:
        result = convert_dataset(cfg, target)
        run.summary.update(
            action="convert",
            target=target,
            samples=result.samples,
            statuses=result.statuses,
            classes=result.classes,
        )
    statuses = "，".join(f"{STATUS_TEXT[k]} {v}" for k, v in result.statuses.items())
    objects = sum(result.classes.values())
    classes = "，".join(f"{k} {v}" for k, v in result.classes.items()) or "无"
    click.echo(f"已转换数据集 {name}：{result.source_format} → {result.target_format}")
    click.echo(f"  样本 {result.samples} 张：{statuses}")
    click.echo(f"  目标 {objects} 个：{classes}")
    click.echo(f"  样本清单：{_rel(result.manifest)}")
    click.echo(f"  输出目录：{_rel(result.output)}/")
    for note in result.notes:
        click.echo(f"注意：{note}")


@data_group.command("split")
@click.argument("name", metavar="数据集")
def split_cmd(name: str) -> None:
    """按官方清单等固定规则划分训练/验证/测试集，并生成 YOLO 训练目录。"""
    cfg = load_dataset_config(name)
    with start_run("data", dataset=name, command=f"odp data split {name}") as run:
        result = split_dataset(cfg)
        run.summary.update(
            action="split",
            method=result.method,
            preset=result.preset,
            counts=result.counts,
            objects=result.objects,
            split=_rel(result.split_path),
            data_yaml=_rel(result.data_yaml),
            manifest_sha256=result.manifest_sha256,
        )
    click.echo(f"已划分数据集 {name}（方法：{result.method}，方案：{result.preset or '无'}）")
    for split, label in (("train", "训练"), ("val", "验证"), ("test", "测试")):
        click.echo(f"  {label}：{result.counts[split]} 张，{result.objects[split]} 个框")
    click.echo(f"  YOLO 目录：{_rel(result.yolo_dir)}/")
    click.echo(f"  划分记录：{_rel(result.split_path)}")
    click.echo(f"  训练配置：{_rel(result.data_yaml)}")
    for note in result.notes:
        click.echo(f"注意：{note}")


@data_group.command("check")
@click.argument("name", metavar="数据集")
def check_cmd(name: str) -> None:
    """检查图像、标注、类别分布、划分泄漏和 YOLO 训练目录是否一致。"""
    cfg = load_dataset_config(name)
    with start_run("data", dataset=name, command=f"odp data check {name}") as run:
        report = check_dataset(cfg, run)
        run.summary.update(
            action="check",
            samples=len(read_manifest(processed_dir(name) / "manifest.jsonl")),
            errors=len(report.errors),
            warnings=len(report.warnings),
            infos=len(report.infos),
            report=_rel(report.report_md),
            report_json=_rel(report.report_json),
            overlay_mosaic=_rel(report.mosaic) if report.mosaic is not None else None,
            overlays=len(report.overlays),
        )
        if report.errors:
            raise CheckError(
                f"数据质检发现 {len(report.errors)} 个错误（另见 {len(report.warnings)} 个警告）",
                hint=f"打开 {_rel(report.report_md)} 查看清单，修复后重新执行 odp data check {name}",
            )
    click.echo(
        f"数据质检通过：{name}（错误 0 个，警告 {len(report.warnings)} 个，说明 {len(report.infos)} 条）"
    )
    click.echo(f"  报告：{_rel(report.report_md)}")
    click.echo(f"  机器可读：{_rel(report.report_json)}")
    if report.mosaic is not None:
        click.echo(f"  抽样叠加图：{_rel(report.mosaic)}")
