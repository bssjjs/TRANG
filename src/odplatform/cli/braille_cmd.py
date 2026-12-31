"""``odp braille``：面向新流程的凸点识别命令行（质量预检、网格拟合、规则解码与标注图）。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import click

from odplatform.braille.dot_archive import archive_dot_model
from odplatform.braille.dot_eval import evaluate_dataset
from odplatform.braille.dot_runtime import get_detector, layout_model_path, model_dir
from odplatform.braille.layout_eval import evaluate_layout
from odplatform.braille.pipeline import analyze_image_quality, recognize_image, render_annotation
from odplatform.braille.preprocess import read_image, write_image
from odplatform.common.errors import OdpError
from odplatform.common.fileio import write_json
from odplatform.common.paths import get_workspace
from odplatform.common.run import start_run


@click.group("braille", help="凸点识别：读取图片，输出凸点坐标、盲符格、拼音与数字标点结果。")
def braille_group() -> None:
    """面向新选题的盲文识别命令组。"""


@braille_group.command("eval", help="在派生凸点数据集上评估 YOLO/ONNX/传统图像处理方法。")
@click.option("--dataset", default="dsbi_dots", show_default=True, help="派生凸点数据集名。")
@click.option(
    "--part",
    type=click.Choice(["val", "test"]),
    default="val",
    show_default=True,
    help="评估划分：验证集或冻结测试集。",
)
@click.option(
    "--method",
    type=click.Choice(["yolo", "yolo_onnx", "traditional"]),
    default="yolo",
    show_default=True,
    help="检测方法：PyTorch YOLO、ONNX YOLO 或传统图像处理基线。",
)
@click.option(
    "--weights",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="YOLO 权重或 ONNX 文件；默认使用已归档模型。",
)
@click.option("--conf", type=float, default=0.25, show_default=True, help="凸点确认置信度阈值。")
@click.option("--limit", type=int, default=None, help="仅评估前 N 张（调试用）。")
@click.option(
    "--output",
    "output_path",
    type=click.Path(dir_okay=False, path_type=Path),
    default=None,
    help="另存评估 JSON 的路径；默认写入本次运行目录 report.json。",
)
def eval_cmd(
    dataset: str,
    part: str,
    method: str,
    weights: Path | None,
    conf: float,
    limit: int | None,
    output_path: Path | None,
) -> None:
    """评估凸点检测与传统基线，输出凸点 P/R/F1、盲符召回率与识别准确率。"""
    if not 0 < conf <= 1:
        raise OdpError("置信度阈值必须在 (0, 1] 范围内", hint="请调整 --conf")
    resolved_weights: Path | None = None
    if method != "traditional":
        if weights is not None:
            resolved_weights = weights
        else:
            default_name = "model.onnx" if method == "yolo_onnx" else "model.pt"
            candidate = model_dir() / default_name
            if not candidate.is_file():
                raise OdpError(
                    f"找不到默认权重：{candidate}",
                    hint="请先完成模型归档，或用 --weights 指定权重文件",
                )
            resolved_weights = candidate
    command = f"odp braille eval --dataset {dataset} --part {part} --method {method} --conf {conf}"
    with start_run("eval", dataset=dataset, command=command) as run:
        if resolved_weights is not None:
            run.add_input("weights", str(resolved_weights))
        report = evaluate_dataset(
            method,
            dataset,
            part,
            weights=resolved_weights,
            confidence_threshold=conf,
            limit=limit,
        )
        metrics = report["metrics"]
        run.summary.update(
            {
                "action": "braille_eval",
                "method": method,
                "dataset": dataset,
                "part": part,
                "confidence_threshold": conf,
                "metrics": metrics,
                "variants": report.get("variants", {}),
            }
        )
        target = output_path if output_path is not None else run.path("report.json")
        write_json(target, report)
    click.echo(f"评估完成：{report['method_label']} / {dataset} / {part}（阈值 {conf:g}）")
    click.echo(
        f"  凸点：真值 {metrics['gt_dots']}，预测 {metrics['pred_dots']}，TP {metrics['tp_dots']}，"
        f"P={metrics['dot_precision']:.4f}，R={metrics['dot_recall']:.4f}，F1={metrics['dot_f1']:.4f}"
    )
    click.echo(
        f"  盲符：真值 {metrics['gt_cells']}，预测 {metrics['pred_cells']}，"
        f"召回率(定位匹配)={metrics['cell_recall']:.4f}，识别准确率={metrics['char_accuracy']:.4f}，"
        f"precision={metrics['cell_precision']:.4f}"
    )
    if report.get("variants"):
        for variant, item in report["variants"].items():
            click.echo(
                f"  变体 {variant}：凸点 R={item['dot_recall']:.4f}，盲符识别准确率={item['char_accuracy']:.4f}（{item['images']} 张）"
            )
    click.echo(f"  评估报告：{_rel(target)}")


@braille_group.command("archive", help="归档最佳凸点权重、导出 ONNX，并写入包含评估指标的模型卡。")
@click.option(
    "--run-id", default=None, help="指定训练运行编号；默认选验证集 mAP50 最高的已完成运行。"
)
@click.option(
    "--val-report",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="验证集评估 report.json 路径。",
)
@click.option(
    "--test-report",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="测试集评估 report.json 路径。",
)
@click.option(
    "--traditional-val",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="传统方法验证集评估 report.json 路径。",
)
@click.option(
    "--traditional-test",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="传统方法测试集评估 report.json 路径。",
)
@click.option(
    "--layout-val",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="双 YOLO 版面生产链路验证集评估 report.json 路径。",
)
@click.option(
    "--layout-test",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="双 YOLO 版面生产链路测试集评估 report.json 路径。",
)
@click.option("--input-size", type=int, default=1280, show_default=True, help="模型输入边长。")
@click.option("--notes", default="", help="写入模型卡的补充说明。")
def archive_cmd(
    run_id: str | None,
    val_report: Path | None,
    test_report: Path | None,
    traditional_val: Path | None,
    traditional_test: Path | None,
    layout_val: Path | None,
    layout_test: Path | None,
    input_size: int,
    notes: str,
) -> None:
    """归档凸点模型并打印关键指标与产物位置。"""
    command = f"odp braille archive --run-id {run_id or 'auto'}"
    with start_run("model", dataset="dsbi_dots", command=command) as run:
        card = archive_dot_model(
            run_id=run_id,
            val_report=val_report,
            test_report=test_report,
            traditional_val=traditional_val,
            traditional_test=traditional_test,
            layout_val=layout_val,
            layout_test=layout_test,
            input_size=input_size,
            notes=notes,
        )
        run.summary.update(
            {
                "action": "braille_archive",
                "source_run": card["source_run"],
                "model_dir": "models/dsbi_dots/braille-dots",
                "val": card["val"],
                "test": card["test"],
                "layout": card["metrics"].get("layout", {}),
                "onnx": card["onnx"],
            }
        )
    click.echo(f"模型归档完成：models/dsbi_dots/braille-dots/（来源 {card['source_run']}）")
    if card["val"]:
        val = card["val"]
        click.echo(
            f"  验证集：凸点 P={val.get('dot_precision', 0):.4f} R={val.get('dot_recall', 0):.4f} "
            f"F1={val.get('dot_f1', 0):.4f}；纯网格盲符准确率={val.get('char_accuracy', 0):.4f}"
        )
    if card["test"]:
        test = card["test"]
        click.echo(
            f"  测试集：凸点 P={test.get('dot_precision', 0):.4f} R={test.get('dot_recall', 0):.4f} "
            f"F1={test.get('dot_f1', 0):.4f}；纯网格盲符准确率={test.get('char_accuracy', 0):.4f}"
        )
    layout_metrics = card["metrics"].get("layout", {})
    for split, label in (("val", "验证集"), ("test", "测试集")):
        item = layout_metrics.get(split)
        if item:
            click.echo(
                f"  版面链路{label}：盲符格召回率={item.get('cell_recall', 0):.4f} "
                f"识别准确率={item.get('char_accuracy', 0):.4f}（{item.get('images', 0)} 张）"
            )
    if card["onnx"].get("ready"):
        click.echo(f"  ONNX：model.onnx（{card['onnx']['bytes']} 字节），推理优先使用 ONNX CPU")
    click.echo("  模型卡：models/dsbi_dots/braille-dots/model.json")


@braille_group.command(
    "eval-layout", help="在正面页面上评估生产版面识别链路（凸点模型 + 盲符格版面模型）。"
)
@click.option("--dataset", default="dsbi_dots", show_default=True, help="派生凸点数据集名。")
@click.option(
    "--part",
    type=click.Choice(["train", "val", "test"]),
    default="val",
    show_default=True,
    help="评估划分。",
)
@click.option(
    "--weights",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="单类凸点 YOLO 的 PyTorch 权重；默认使用已归档 model.pt。",
)
@click.option(
    "--cell-model",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="盲符格版面 ONNX 模型；默认使用 models/dsbi/braille-yolo/model.onnx。",
)
@click.option("--conf", type=float, default=0.25, show_default=True, help="凸点确认置信度阈值。")
@click.option("--limit", type=int, default=None, help="仅评估前 N 张正面页（调试用）。")
def eval_layout_cmd(
    dataset: str,
    part: str,
    weights: Path | None,
    cell_model: Path | None,
    conf: float,
    limit: int | None,
) -> None:
    """评估 Web 生产版面链路并输出盲符格定位、识别准确率与疑似漏点规模。"""
    if not 0 < conf <= 1:
        raise OdpError("置信度阈值必须在 (0, 1] 范围内", hint="请调整 --conf")
    dot_weights = weights if weights is not None else model_dir() / "model.pt"
    if not dot_weights.is_file():
        raise OdpError(
            f"找不到凸点权重：{dot_weights}",
            hint="请先归档模型，或用 --weights 指定权重文件",
        )
    layout_weights = cell_model if cell_model is not None else layout_model_path()
    if not layout_weights.is_file():
        raise OdpError(
            f"找不到盲符格版面模型：{layout_weights}",
            hint="请确认 models/dsbi/braille-yolo/model.onnx 存在，或用 --cell-model 指定",
        )
    command = (
        f"odp braille eval-layout --dataset {dataset} --part {part} "
        f"--weights {dot_weights} --cell-model {layout_weights} --conf {conf}"
    )
    with start_run("eval", dataset=dataset, command=command) as run:
        run.add_input("dot_weights", str(dot_weights))
        run.add_input("cell_model", str(layout_weights))
        report = evaluate_layout(
            dataset,
            part,
            dot_weights=dot_weights,
            cell_weights=layout_weights,
            confidence_threshold=conf,
            limit=limit,
        )
        metrics = report["metrics"]
        run.summary.update(
            {
                "action": "braille_eval_layout",
                "method": "layout",
                "dataset": dataset,
                "part": part,
                "confidence_threshold": conf,
                "scope": report["scope"],
                "skipped_verso": report["skipped_verso"],
                "metrics": metrics,
            }
        )
        target = run.path("report.json")
        write_json(target, report)
    click.echo(f"版面评估完成：{report['method_label']} / {dataset} / {part}（阈值 {conf:g}）")
    click.echo(
        f"  正面页 {metrics['images']} 张（跳过背面页 {report['skipped_verso']} 张）："
        f"真值格 {metrics['gt_cells']}，预测格 {metrics['pred_cells']}，匹配 {metrics['matched_cells']}，"
        f"识别正确 {metrics['correct_cells']}"
    )
    click.echo(
        f"  盲符格召回率={metrics['cell_recall']:.4f}，识别准确率={metrics['char_accuracy']:.4f}，"
        f"匹配后准确率={metrics['matched_accuracy']:.4f}，格精确率={metrics['cell_precision']:.4f}"
    )
    click.echo(
        f"  疑似漏点槽位 {metrics['suspect_slots']} 个（涉及 {metrics['suspect_cells']} 个盲符格）"
    )
    click.echo(f"  评估报告：{_rel(target)}")


@braille_group.command("recognize", help="对单张盲文图片执行凸点检测、网格拟合与常用字符规则解码。")
@click.argument("image", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option(
    "--output-dir",
    type=click.Path(file_okay=False, path_type=Path),
    default=None,
    help="另存 result.json 与 annotated.png 的目录。",
)
@click.option(
    "--conf", type=float, default=None, help="凸点确认置信度阈值，默认读取模型卡或 0.25。"
)
@click.option("--iou", type=float, default=0.3, show_default=True, help="NMS 的 IoU 阈值。")
@click.option("--max-det", type=int, default=4000, show_default=True, help="最多保留的候选凸点数。")
@click.option(
    "--row-pitch",
    type=float,
    default=0.0,
    show_default=True,
    help="行距先验（像素），0 表示自动估计。",
)
@click.option(
    "--col-pitch",
    type=float,
    default=0.0,
    show_default=True,
    help="格内列距先验（像素），0 表示自动估计。",
)
def recognize_cmd(
    image: Path,
    output_dir: Path | None,
    conf: float | None,
    iou: float,
    max_det: int,
    row_pitch: float,
    col_pitch: float,
) -> None:
    """识别单张图片并打印拼音、文本摘要与疑似漏点数量。"""
    image_bgr = read_image(image)
    detector: Any = get_detector()
    threshold = _resolve_threshold(conf)
    command = f"odp braille recognize {image}"
    with start_run("transcribe", command=command) as run:
        result = recognize_image(
            image_bgr,
            detector,
            conf_threshold=float(threshold),
            iou_threshold=float(iou),
            max_detections=int(max_det),
            row_pitch=float(row_pitch) if row_pitch > 0 else None,
            col_pitch=float(col_pitch) if col_pitch > 0 else None,
        )
        _quality, prepared_gray, _angle, _matrix = analyze_image_quality(image_bgr)
        annotated = render_annotation(image_bgr, result)
        stats = result.get("stats", {})
        run.summary.update(
            {
                "action": "braille_recognize",
                "image": str(image),
                "stats": stats,
                "dot_count": len(result.get("dots", [])),
                "pinyin": result.get("pinyin", ""),
                "text": result.get("text", ""),
            }
        )
        saved_dir: Path | None = None
        if output_dir is not None:
            saved_dir = output_dir
            saved_dir.mkdir(parents=True, exist_ok=True)
            write_json(saved_dir / "result.json", result)
            write_image(saved_dir / "preprocessed.png", prepared_gray)
            write_image(saved_dir / "annotated.png", annotated)
        else:
            write_json(run.path("result.json"), result)
            write_image(run.path("preprocessed.png"), prepared_gray)
            write_image(run.path("annotated.png"), annotated)

    click.echo(f"已识别：{image.name}")
    click.echo(
        f"  凸点 {stats.get('dot_count', 0)} 个（已定位 {len(result.get('dots', []))} 个，坐标与置信度见 result.json 的 dots），"
        f"盲符格 {stats.get('cell_count', 0)} 个，行 {stats.get('line_count', 0)} 行"
    )
    warning_count = len(result.get("quality", {}).get("issues", []))
    click.echo(
        f"  疑似漏点 {stats.get('suspected_missing_slots', 0)} 个，质量提示 {warning_count} 条"
    )
    if warning_count:
        for issue in result.get("quality", {}).get("issues", []):
            click.echo(f"  质量提示：{issue}")
    click.echo(f"  拼音：{result.get('pinyin', '')}")
    click.echo(f"  文本：{result.get('text', '')}")
    if saved_dir is not None:
        click.echo(f"  结果目录：{_rel(saved_dir)}/")
    else:
        click.echo(
            f"  运行记录：{run.ref}（runs/{run.ref}/preprocessed.png、annotated.png、result.json）"
        )


def _resolve_threshold(explicit: float | None) -> float:
    """解析凸点置信度阈值：命令行优先，其次模型卡阈值配置，最后 0.25。"""
    if explicit is not None:
        if not 0 < explicit <= 1:
            raise OdpError("置信度阈值必须在 (0, 1] 范围内", hint="请调整 --conf")
        return float(explicit)
    try:
        from odplatform.braille.dot_runtime import read_model_card

        card = read_model_card()
    except OdpError:
        return 0.25
    metrics = card.get("metrics") if isinstance(card, dict) else None
    value = None
    if isinstance(metrics, dict):
        threshold = metrics.get("threshold")
        if isinstance(threshold, dict):
            value = threshold.get("val_conf_threshold") or threshold.get("conf_threshold")
        elif isinstance(threshold, (int, float)):
            value = threshold
    if isinstance(value, (int, float)) and 0 < float(value) <= 1:
        return float(value)
    return 0.25


def _rel(path: Path) -> str:
    """相对工作区的路径（无法相对时原样返回）。"""
    try:
        return path.resolve().relative_to(get_workspace()).as_posix()
    except ValueError:
        return path.as_posix()
