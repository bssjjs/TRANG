"""测试集最终评估服务：对已归档模型只评估一次，并回写模型卡。"""

from __future__ import annotations

import logging
import math
from datetime import datetime
from pathlib import Path
from typing import Any

from odplatform.common.fileio import atomic_write_text, write_json, write_jsonl
from odplatform.common.naming import check_name
from odplatform.common.run import start_run
from odplatform.eval.errors import EvalError
from odplatform.eval.predict import (
    SplitData,
    ap_by_class,
    ground_truth,
    load_split_data,
    predict_images,
    train_summary,
    val_overview,
)
from odplatform.eval.report import analyze_predictions, render_markdown
from odplatform.model.config import ModelConfig
from odplatform.model.service import resolve_model_ref, update_model_with_eval
from odplatform.model.store import sha256_file

logger = logging.getLogger(__name__)

# 推理阶段 NMS 的 IoU 阈值；与模型在验证集上选阈值时的匹配 IoU 不是同一个概念
DEFAULT_NMS_IOU = 0.7


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _positive_int(value: Any, name: str) -> int:
    """校验并返回正整数；错误输入转换为 EvalError。"""
    if isinstance(value, bool):
        raise EvalError(f"{name} 必须是正整数，当前为 {value!r}", hint="请检查命令行参数或训练配置")
    if isinstance(value, float) and not value.is_integer():
        raise EvalError(f"{name} 必须是正整数，当前为 {value!r}", hint="请检查命令行参数或训练配置")
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise EvalError(
            f"{name} 必须是正整数，当前为 {value!r}", hint="请检查命令行参数或训练配置"
        ) from exc
    if number <= 0:
        raise EvalError(f"{name} 必须是正整数，当前为 {value!r}", hint="请检查命令行参数或训练配置")
    return number


def _check_iou(value: Any) -> float:
    """校验匹配 IoU 阈值在 (0, 1] 内。"""
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise EvalError(
            f"匹配 IoU 阈值必须是 0 到 1 之间的数，当前为 {value!r}",
            hint="请使用 --iou 0.5 这样的数值",
        ) from exc
    if not math.isfinite(number) or not 0 < number <= 1:
        raise EvalError(
            f"匹配 IoU 阈值必须在 (0, 1] 范围内，当前为 {value!r}",
            hint="请使用 --iou 0.5 这样的数值",
        )
    return number


def _settings(
    card: dict[str, Any],
    *,
    imgsz: int | None,
    batch: int | None,
    device: str | None,
    max_det: int | None,
) -> dict[str, Any]:
    """从训练配置继承推理参数，并应用命令行覆盖。"""
    train_config = card.get("train_config") if isinstance(card.get("train_config"), dict) else {}
    settings = {
        "imgsz": _positive_int(
            imgsz if imgsz is not None else train_config.get("imgsz", 640), "imgsz"
        ),
        "batch": _positive_int(
            batch if batch is not None else train_config.get("batch", 16), "batch"
        ),
        "max_det": _positive_int(
            max_det if max_det is not None else train_config.get("max_det", 1000), "max_det"
        ),
        "device": str(device if device is not None else train_config.get("device", "0")),
    }
    if not settings["device"].strip():
        raise EvalError("device 不能为空", hint="请检查 --device 参数或训练配置")
    return settings


def _selected_threshold(card: dict[str, Any], model_name: str) -> float:
    """读取模型归档里在验证集上选定的置信度阈值。"""
    threshold_info = card.get("threshold")
    selected = threshold_info.get("selected") if isinstance(threshold_info, dict) else None
    try:
        value = float(selected)
    except (TypeError, ValueError) as exc:
        raise EvalError(
            f"模型 {model_name} 的归档里没有有效的置信度阈值",
            hint="请重新执行 odp model build 生成模型档案与阈值",
        ) from exc
    if not math.isfinite(value) or not 0 <= value <= 1:
        raise EvalError(
            f"模型 {model_name} 的归档置信度阈值无效：{selected!r}",
            hint="请重新执行 odp model build 生成模型档案与阈值",
        )
    return value


def _validate_on_test(
    weights_path: Path,
    split: SplitData,
    *,
    imgsz: int,
    batch: int,
    max_det: int,
    device: str,
    project: Path,
) -> tuple[dict[str, float], dict[int, dict[str, float]]]:
    """用 Ultralytics 在 test 划分上计算 mAP 与逐类 AP（低置信度、仅评估）。"""
    try:
        from ultralytics import YOLO
    except ImportError as exc:  # pragma: no cover - 依赖缺失才触发
        raise EvalError(
            "测试评估需要 Ultralytics，但当前环境没有安装", hint="请执行 uv sync 安装依赖"
        ) from exc
    model = YOLO(str(weights_path))
    try:
        val = model.val(
            data=str(split.data_yaml),
            split="test",
            imgsz=imgsz,
            batch=batch,
            conf=0.001,
            iou=DEFAULT_NMS_IOU,
            max_det=max_det,
            device=device,
            workers=0,
            project=str(project),
            name="test",
            exist_ok=True,
            plots=False,
            save_json=False,
            verbose=False,
        )
    except Exception as exc:
        raise EvalError(
            f"Ultralytics 在测试集上计算 mAP 失败：{exc}",
            hint="请确认模型权重、data.yaml 与 test 划分完整，并检查显存是否足够",
        ) from exc
    overview = val_overview(val)
    map_metrics = {key: overview[key] for key in ("mAP50", "mAP50_95") if key in overview}
    if "mAP50" not in map_metrics or "mAP50_95" not in map_metrics:
        raise EvalError(
            "无法从 Ultralytics 验证结果中读取 mAP50 / mAP50-95",
            hint="请确认测试集标注和类别表正确，且 Ultralytics 版本受支持",
        )
    return map_metrics, ap_by_class(val)


def evaluate_test(
    cfg: ModelConfig,
    model_ref: str,
    *,
    iou_threshold: float = 0.5,
    imgsz: int | None = None,
    batch: int | None = None,
    device: str | None = None,
    max_det: int | None = None,
) -> dict[str, Any]:
    """对已归档的最终模型执行一次测试集评估，并把报告回写到模型卡。

    Args:
        cfg: 模型配置（提供数据集名与别名表）。
        model_ref: 模型别名、模型名或训练 run_id；最终必须定位到已归档模型。
        iou_threshold: 类别感知 / 位置匹配使用的 IoU 阈值。
        imgsz: 推理图像尺寸；默认继承训练配置。
        batch: 推理批大小；默认继承训练配置。
        device: 推理设备；默认继承训练配置。
        max_det: 每张图最多保留的预测框数；默认继承训练配置。

    Returns:
        含 ``dataset``、``run_id``、``report``、``model`` 等字段的结果字典。

    Raises:
        EvalError: 模型未归档、已评估过、类别不一致或推理参数非法。
    """
    dataset = check_name(cfg.dataset, "数据集名")
    iou_threshold = _check_iou(iou_threshold)
    resolved = resolve_model_ref(dataset, model_ref, cfg)
    if resolved["kind"] != "model":
        raise EvalError(
            f"训练运行 {model_ref} 尚未归档为最终模型，不能直接在测试集上评估",
            hint="请先执行 odp model build --config configs/models.yaml，再对归档模型执行测试评估",
        )
    model_name = str(resolved["name"])
    archive_dir = Path(resolved["dir"])
    card: dict[str, Any] = resolved["card"]
    existing_test = card.get("test")
    if existing_test:
        existing_run = existing_test.get("run_id", "—") if isinstance(existing_test, dict) else "—"
        raise EvalError(
            f"模型 {model_name} 已经完成过测试集评估（评估运行 {existing_run}），测试集只评估一次",
            hint=(
                "测试集只用于最终模型的一次独立评估，不能用它反复调参；"
                "如需评估新模型，请重新训练并执行 odp model build 生成新的归档"
            ),
        )
    weights = archive_dir / "model.pt"
    if not weights.is_file() or weights.stat().st_size == 0:
        raise EvalError(
            f"模型档案 {model_name} 缺少有效权重文件：{weights}",
            hint="请重新执行 odp model build 生成模型档案",
        )
    threshold = _selected_threshold(card, model_name)
    settings = _settings(card, imgsz=imgsz, batch=batch, device=device, max_det=max_det)
    split = load_split_data(dataset, "test")
    if tuple(card.get("classes") or ()) != tuple(split.classes):
        raise EvalError(
            f"模型 {model_name} 的类别表与测试集不一致",
            hint="请确认模型基于当前数据划分与类别表构建；不一致时请重新执行数据划分与 model build",
        )
    train_books, train_counts = train_summary(dataset)
    manifest_sha = sha256_file(split.manifest_path)
    effective = {
        "model": model_name,
        "model_ref": model_ref,
        "dataset": dataset,
        "part": "test",
        "threshold": threshold,
        "iou_threshold": iou_threshold,
        "nms_iou": DEFAULT_NMS_IOU,
        **settings,
    }
    with start_run("eval", dataset=dataset, config=effective) as run:
        run.add_input("model", f"{dataset}/{model_name}@{sha256_file(weights)[:12]}")
        run.add_input("dataset", f"{dataset}@test@{manifest_sha[:12]}")
        prediction_list = predict_images(
            weights,
            split.image_paths,
            imgsz=settings["imgsz"],
            batch=settings["batch"],
            conf=threshold,
            max_det=settings["max_det"],
            device=settings["device"],
            iou=DEFAULT_NMS_IOU,
        )
        predictions = dict(zip(split.ids, prediction_list, strict=True))
        map_metrics, per_class_ap = _validate_on_test(
            weights,
            split,
            imgsz=settings["imgsz"],
            batch=settings["batch"],
            max_det=settings["max_det"],
            device=settings["device"],
            project=run.path("yolo_val"),
        )
        report = analyze_predictions(
            gt_by_image=ground_truth(split),
            pred_by_image=predictions,
            image_ids=split.ids,
            classes=split.classes,
            threshold=threshold,
            iou_threshold=iou_threshold,
            train_books=train_books,
            train_counts=train_counts,
            map_metrics=map_metrics,
            ap_by_class=per_class_ap,
        )
        overall = report["overall"]
        evaluated_at = _now()
        report.update(
            {
                "model": model_name,
                "dataset": dataset,
                "split": "test",
                "train_run": str(card.get("source_run", "")),
                "eval_run": run.run_id,
                "threshold": threshold,
                "iou_threshold": iou_threshold,
                "nms_iou": DEFAULT_NMS_IOU,
                "images": overall["images"],
                "gt_objects": overall["gt"],
                "evaluated_at": evaluated_at,
            }
        )
        markdown = render_markdown(report)
        write_json(run.path("report.json"), report)
        atomic_write_text(run.path("report.md"), markdown)
        write_jsonl(
            run.path("predictions.jsonl"),
            [
                {
                    "image": image_id,
                    "predictions": [
                        {
                            "cls": split.classes[int(item["cls"])],
                            "class_id": int(item["cls"]),
                            "conf": round(float(item["conf"]), 6),
                            "box": [round(float(value), 2) for value in item["box"]],
                        }
                        for item in predictions.get(image_id, [])
                    ],
                }
                for image_id in split.ids
            ],
        )
        test_record = {
            "run_id": run.run_id,
            "part": "test",
            "evaluated_at": evaluated_at,
            "threshold": threshold,
            "iou_threshold": iou_threshold,
            "nms_iou": DEFAULT_NMS_IOU,
            "metrics": map_metrics,
            "overall": {
                key: overall[key]
                for key in (
                    "images",
                    "gt",
                    "pred",
                    "tp",
                    "fp",
                    "fn",
                    "precision",
                    "recall",
                    "f1",
                    "localization_recall",
                )
            },
            "predictions": "predictions.jsonl",
        }
        updated_card = update_model_with_eval(
            dataset,
            model_name,
            test_record=test_record,
            report_markdown=markdown,
            report_json=report,
        )
        run.summary.update(
            {
                "model": model_name,
                "dataset": dataset,
                "threshold": threshold,
                "mAP50": map_metrics["mAP50"],
                "mAP50_95": map_metrics["mAP50_95"],
                "precision": overall["precision"],
                "recall": overall["recall"],
                "f1": overall["f1"],
                "localization_recall": overall["localization_recall"],
                "report": f"runs/{dataset}/eval/{run.run_id}/report.md",
            }
        )
    logger.info("测试集评估完成：%s 模型 %s，评估运行 %s", dataset, model_name, run.run_id)
    return {
        "dataset": dataset,
        "run_id": run.run_id,
        "run_dir": run.dir,
        "report": report,
        "report_md": run.dir / "report.md",
        "report_json": run.dir / "report.json",
        "predictions": run.dir / "predictions.jsonl",
        "model": {
            "name": model_name,
            "alias": resolved.get("alias"),
            "source_run": card.get("source_run"),
            "archive": f"models/{dataset}/{model_name}",
            "test": updated_card.get("test"),
        },
    }
