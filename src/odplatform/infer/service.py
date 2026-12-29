"""盲文盲符推理服务：从已归档模型出发，对单图或文件夹执行检测并保存结果。"""

from __future__ import annotations

import logging
import math
from datetime import datetime
from pathlib import Path
from typing import Any

from odplatform.common.fileio import atomic_write_text, write_json
from odplatform.common.naming import check_name
from odplatform.common.run import start_run
from odplatform.eval.predict import predict_images
from odplatform.infer.errors import InferError
from odplatform.infer.ordering import order_detections
from odplatform.infer.postprocess import suppress_duplicate_predictions
from odplatform.infer.visualize import draw_detections, read_bgr_image
from odplatform.model.config import ModelConfig
from odplatform.model.service import resolve_model_ref
from odplatform.model.store import sha256_file

logger = logging.getLogger(__name__)

# 支持直接推理的图片扩展名（小写）
IMAGE_SUFFIXES: frozenset[str] = frozenset(
    {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff"}
)
DEFAULT_NMS_IOU = 0.7


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _positive_int(value: Any, name: str) -> int:
    """校验并返回正整数；错误输入转换为 InferError。"""
    if isinstance(value, bool):
        raise InferError(f"{name} 必须是正整数，当前为 {value!r}", hint="请检查命令行参数或模型卡")
    if isinstance(value, float) and not value.is_integer():
        raise InferError(f"{name} 必须是正整数，当前为 {value!r}", hint="请检查命令行参数或模型卡")
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise InferError(
            f"{name} 必须是正整数，当前为 {value!r}", hint="请检查命令行参数或模型卡"
        ) from exc
    if number <= 0:
        raise InferError(f"{name} 必须是正整数，当前为 {value!r}", hint="请检查命令行参数或模型卡")
    return number


def _check_confidence(value: Any, name: str) -> float:
    """校验置信度阈值在 [0, 1] 内。"""
    if isinstance(value, bool):
        raise InferError(
            f"{name} 必须是 0 到 1 之间的数，当前为 {value!r}",
            hint="请使用 --conf 0.15 这样的数值",
        )
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise InferError(
            f"{name} 必须是 0 到 1 之间的数，当前为 {value!r}",
            hint="请使用 --conf 0.15 这样的数值",
        ) from exc
    if not math.isfinite(number) or not 0.0 <= number <= 1.0:
        raise InferError(
            f"{name} 必须在 [0, 1] 范围内，当前为 {value!r}",
            hint="请使用 --conf 0.15 这样的数值",
        )
    return number


def _check_iou(value: Any) -> float:
    """校验 NMS IoU 阈值在 (0, 1] 内。"""
    if isinstance(value, bool):
        raise InferError(
            f"NMS IoU 阈值必须是 (0, 1] 之间的数，当前为 {value!r}",
            hint="请使用 --iou 0.7 这样的数值",
        )
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise InferError(
            f"NMS IoU 阈值必须是 (0, 1] 之间的数，当前为 {value!r}",
            hint="请使用 --iou 0.7 这样的数值",
        ) from exc
    if not math.isfinite(number) or not 0.0 < number <= 1.0:
        raise InferError(
            f"NMS IoU 阈值必须在 (0, 1] 范围内，当前为 {value!r}",
            hint="请使用 --iou 0.7 这样的数值",
        )
    return number


def _discover_images(source: Path) -> tuple[str, list[Path], list[str]]:
    """定位输入图片：单张图片或文件夹内递归查找所有受支持图片。

    Returns:
        ``(source_kind, absolute_image_paths, relative_ids)``。
    """
    resolved = source.expanduser().resolve()
    if not resolved.exists():
        raise InferError(f"找不到待推理的图片或文件夹：{resolved}", hint="请检查路径是否填写正确")
    if resolved.is_file():
        if resolved.suffix.lower() not in IMAGE_SUFFIXES:
            raise InferError(
                f"不支持的图片格式：{resolved.suffix or '无扩展名'}（{resolved}）",
                hint="支持 " + "、".join(sorted(IMAGE_SUFFIXES)) + " 格式的图片",
            )
        return "file", [resolved], [resolved.name]
    if not resolved.is_dir():
        raise InferError(
            f"输入既不是图片也不是文件夹：{resolved}", hint="请提供单张图片或图片文件夹"
        )
    images = sorted(
        (
            path
            for path in resolved.rglob("*")
            if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES
        ),
        key=lambda path: path.relative_to(resolved).as_posix().lower(),
    )
    if not images:
        raise InferError(
            f"文件夹里没有可识别的图片：{resolved}",
            hint="请确认文件夹内有 JPG/PNG/BMP 等格式的图片",
        )
    return "folder", images, [path.relative_to(resolved).as_posix() for path in images]


def _settings(
    card: dict[str, Any],
    *,
    imgsz: int | None,
    batch: int | None,
    device: str | None,
    max_det: int | None,
) -> dict[str, Any]:
    """从模型卡继承推理参数，并应用命令行覆盖。"""
    train_config = card.get("train_config") if isinstance(card.get("train_config"), dict) else {}
    settings = {
        "imgsz": _positive_int(
            imgsz if imgsz is not None else train_config.get("imgsz", 640), "imgsz"
        ),
        "batch": _positive_int(
            batch if batch is not None else train_config.get("batch", 8), "batch"
        ),
        "max_det": _positive_int(
            max_det if max_det is not None else train_config.get("max_det", 1000), "max_det"
        ),
        "device": str(device if device is not None else train_config.get("device", "0")),
    }
    if not settings["device"].strip():
        raise InferError("device 不能为空", hint="请检查 --device 参数或模型卡的训练配置")
    return settings


def _resolve_threshold(
    card: dict[str, Any], model_name: str, override: float | None
) -> tuple[float, str]:
    """返回生效的置信度阈值与来源：``override`` 或 ``card``。"""
    if override is not None:
        return _check_confidence(override, "置信度阈值 --conf"), "override"
    threshold_info = card.get("threshold")
    selected = threshold_info.get("selected") if isinstance(threshold_info, dict) else None
    try:
        value = float(selected)
    except (TypeError, ValueError) as exc:
        raise InferError(
            f"模型 {model_name} 的归档里没有有效的置信度阈值",
            hint="请重新执行 odp model build 生成模型档案与阈值，或用 --conf 显式指定",
        ) from exc
    if isinstance(selected, bool) or not math.isfinite(value) or not 0.0 <= value <= 1.0:
        raise InferError(
            f"模型 {model_name} 的归档置信度阈值无效：{selected!r}",
            hint="请重新执行 odp model build 生成模型档案与阈值，或用 --conf 显式指定",
        )
    return value, "card"


def _render_report(payload: dict[str, Any]) -> str:
    """生成便于人工查看的推理摘要（不把上千个框逐条列出）。"""
    summary = payload["summary"]
    lines = [
        "# 盲文盲符推理报告",
        "",
        f"- 运行：{payload['dataset']}/infer/{payload['run_id']}",
        f"- 模型：{payload['model']}（来源 {payload['model_ref']}，"
        f"模型文件 SHA-256 `{payload['model_sha256']}`）",
        f"- 输入：{payload['source']}（{payload['source_kind']}，{summary['images']} 张图片）",
        f"- 置信度阈值：{payload['threshold']:.2f}"
        f"（{'命令行覆盖' if payload['threshold_source'] == 'override' else '模型卡验证集选定'}），"
        f"NMS IoU={payload['iou']:.2f}，imgsz={payload['imgsz']}，max_det={payload['max_det']}",
        f"- 检出盲符：{summary['detections']} 个（{summary['images_with_detections']} 张图有检出）",
        f"- 创建时间：{payload['created_at']}",
    ]
    if payload.get("dedupe_iou") is not None:
        lines.append(
            f"- 后处理：类别无关重复框去重（IoU>{payload['dedupe_iou']:.2f}），"
            f"抑制 {summary.get('dedupe_removed', 0)} 个原始预测"
        )
    lines.extend(
        [
            "",
            "## 逐图统计",
            "",
            "| 图片 | 宽 × 高 | 盲符数 | 文本行数 |",
            "| --- | ---: | ---: | ---: |",
        ]
    )
    for image in payload["images"]:
        lines.append(
            f"| {image['id']} | {image['width']} × {image['height']} | {image['count']} | "
            f"{image['line_count']} |"
        )
    lines.extend(
        [
            "",
            "说明：本阶段输出的是盲符（2×3 点位）检测结果与阅读顺序，尚未进行盲文到汉字的转写；"
            "逐框坐标、点位与置信度见同目录 `detections.json`，标注图见 `annotated/`。",
            "",
        ]
    )
    return "\n".join(lines)


def run_inference(
    cfg: ModelConfig,
    source: str | Path,
    *,
    model_ref: str = "production",
    imgsz: int | None = None,
    batch: int | None = None,
    device: str | None = None,
    max_det: int | None = None,
    conf: float | None = None,
    iou: float = DEFAULT_NMS_IOU,
    dedupe_iou: float | None = None,
    save_annotated: bool = True,
) -> dict[str, Any]:
    """用已归档模型对图片执行推理并保存结构化结果与标注图。

    Args:
        cfg: 模型配置（提供数据集名、默认模型与别名）。
        source: 单张图片或图片文件夹路径。
        model_ref: 模型别名、模型名或训练 run_id；最终必须定位到已归档模型。
        imgsz: 推理图像尺寸；默认继承模型卡中的训练配置。
        batch: 批大小；默认继承模型卡中的训练配置。
        device: 推理设备；默认继承模型卡中的训练配置。
        max_det: 每张图最多保留的检测框数；默认继承模型卡中的训练配置。
        conf: 置信度阈值覆盖；默认使用模型卡里在验证集上选定的阈值。
        iou: NMS 的 IoU 阈值。
        dedupe_iou: 可选的类别无关重复框抑制阈值，须在 (0, 1] 内；不传则不做该
            后处理。该后处理只合并几何上几乎重合的框，不修复错类、错位或漏检。
        save_annotated: 是否在运行目录的 ``annotated/`` 下保存带框标注图。

    Returns:
        含 ``dataset``、``run_id``、``run_dir`` 与 ``payload`` 的结果字典。

    Raises:
        InferError: 模型未归档、权重校验失败、输入图片不可用、参数非法或推理失败。
        ModelError: 模型别名 / 模型名 / run_id 都找不到。
    """
    dataset = check_name(cfg.dataset, "数据集名")
    source_path = Path(source)
    source_kind, image_paths, image_ids = _discover_images(source_path)
    iou = _check_iou(iou)
    if dedupe_iou is not None:
        if (
            isinstance(dedupe_iou, bool)
            or not isinstance(dedupe_iou, (int, float))
            or not math.isfinite(float(dedupe_iou))
            or not 0.0 < float(dedupe_iou) <= 1.0
        ):
            raise InferError(
                f"后处理去重 IoU 阈值必须在 (0, 1] 范围内，当前为 {dedupe_iou!r}",
                hint="请使用 --dedupe-iou 0.8 这样的数值",
            )
        dedupe_value: float | None = float(dedupe_iou)
    else:
        dedupe_value = None
    if not isinstance(model_ref, str) or not model_ref.strip():
        raise InferError("模型引用不能为空", hint="请使用 production、已归档模型名或训练 run_id")
    model_ref = model_ref.strip()
    resolved = resolve_model_ref(dataset, model_ref, cfg)
    if resolved["kind"] != "model":
        raise InferError(
            f"训练运行 {model_ref} 尚未归档为最终模型，不能用于推理",
            hint="请先执行 odp model build --config configs/models.yaml，再使用 production 或模型名推理",
        )
    model_name = str(resolved["name"])
    archive_dir = Path(resolved["dir"])
    card: dict[str, Any] = resolved["card"]
    classes = card.get("classes")
    if not isinstance(classes, (list, tuple)) or len(classes) != 63:
        raise InferError(
            f"模型 {model_name} 的类别表不是 63 类，无法作为盲文盲符模型推理",
            hint="请重新执行 odp model build 生成包含 63 类类别表的模型档案",
        )
    classes = tuple(str(item) for item in classes)
    num_classes = card.get("num_classes")
    if num_classes is not None and num_classes != 63:
        raise InferError(
            f"模型 {model_name} 的 num_classes={num_classes} 与 63 类盲文盲符不一致",
            hint="请重新执行 odp model build 生成正确的模型档案",
        )
    weights_path = archive_dir / "model.pt"
    if not weights_path.is_file() or weights_path.stat().st_size == 0:
        raise InferError(
            f"模型档案 {model_name} 缺少有效权重文件：{weights_path}",
            hint="请重新执行 odp model build 生成模型档案",
        )
    actual_sha = sha256_file(weights_path)
    files_info = card.get("files") if isinstance(card.get("files"), dict) else {}
    recorded_sha = (
        files_info.get("model.pt", {}).get("sha256")
        if isinstance(files_info.get("model.pt"), dict)
        else None
    )
    if recorded_sha is None:
        logger.warning("模型卡 %s 未记录 model.pt 的 SHA-256，跳过完整性校验", model_name)
    elif str(recorded_sha) != actual_sha:
        raise InferError(
            f"模型档案 {model_name} 的权重文件校验失败：model.pt 与模型卡记录的 SHA-256 不一致",
            hint="模型权重可能被替换或损坏，请重新执行 odp model build 或换用其他模型",
        )
    threshold, threshold_source = _resolve_threshold(card, model_name, conf)
    settings = _settings(card, imgsz=imgsz, batch=batch, device=device, max_det=max_det)
    effective = {
        "model": model_name,
        "model_ref": model_ref,
        "model_alias": resolved.get("alias"),
        "model_sha256": actual_sha,
        "dataset": dataset,
        "source": str(source_path),
        "source_kind": source_kind,
        "threshold": threshold,
        "threshold_source": threshold_source,
        "iou": iou,
        "save_annotated": bool(save_annotated),
        **settings,
    }
    if dedupe_value is not None:
        effective["dedupe_iou"] = dedupe_value
    with start_run("infer", dataset=dataset, config=effective) as run:
        run.add_input("model", f"{dataset}/{model_name}@{actual_sha[:12]}")
        run.add_input("source", str(source_path))
        try:
            prediction_list = predict_images(
                weights_path,
                image_paths,
                imgsz=settings["imgsz"],
                batch=settings["batch"],
                conf=threshold,
                max_det=settings["max_det"],
                device=settings["device"],
                iou=iou,
            )
        except InferError:
            raise
        except Exception as exc:
            raise InferError(
                f"模型推理失败：{exc}",
                hint="请确认模型权重可用、图片可读，并检查显卡显存是否足够",
            ) from exc
        if len(prediction_list) != len(image_paths):
            raise InferError(
                f"推理返回了 {len(prediction_list)} 张图的结果，但输入有 {len(image_paths)} 张",
                hint="请检查输入图片是否可读，或改用 --no-save-annotated 重试",
            )
        records: list[dict[str, Any]] = []
        total_dedupe_removed = 0
        for image_id, image_path, raw_predictions in zip(
            image_ids, image_paths, prediction_list, strict=True
        ):
            dedupe_removed = 0
            if dedupe_value is not None:
                raw_predictions, dedupe_removed = suppress_duplicate_predictions(
                    raw_predictions, dedupe_value
                )
                total_dedupe_removed += dedupe_removed
            ordered = order_detections(raw_predictions, classes)
            image_array = read_bgr_image(image_path)
            height, width = image_array.shape[:2]
            record: dict[str, Any] = {
                "id": image_id,
                "path": str(image_path),
                "width": int(width),
                "height": int(height),
                "count": len(ordered),
                "line_count": max((item["line"] for item in ordered), default=0),
                "detections": ordered,
            }
            if dedupe_value is not None:
                record["dedupe_removed"] = dedupe_removed
            if save_annotated:
                annotated_relative = Path(image_id).with_suffix(".jpg")
                annotated_path = run.path("annotated", *annotated_relative.parts)
                draw_detections(image_path, ordered, annotated_path)
                record["annotated"] = annotated_path.relative_to(run.dir).as_posix()
            records.append(record)
        total_detections = sum(record["count"] for record in records)
        summary = {
            "images": len(records),
            "detections": total_detections,
            "images_with_detections": sum(1 for record in records if record["count"] > 0),
            "threshold": threshold,
            "model": model_name,
            "classes": len(classes),
        }
        if dedupe_value is not None:
            summary["dedupe_iou"] = dedupe_value
            summary["dedupe_removed"] = total_dedupe_removed
        payload: dict[str, Any] = {
            "schema": "odp.infer.v1",
            "run_id": run.run_id,
            "dataset": dataset,
            "model": model_name,
            "model_ref": model_ref,
            "model_alias": resolved.get("alias"),
            "model_sha256": actual_sha,
            "source": str(source_path),
            "source_kind": source_kind,
            "threshold": threshold,
            "threshold_source": threshold_source,
            "iou": iou,
            "imgsz": settings["imgsz"],
            "batch": settings["batch"],
            "device": settings["device"],
            "max_det": settings["max_det"],
            "save_annotated": bool(save_annotated),
            "created_at": _now(),
            "images": records,
            "summary": summary,
        }
        if dedupe_value is not None:
            payload["dedupe_iou"] = dedupe_value
            payload["dedupe_removed"] = total_dedupe_removed
        write_json(run.path("detections.json"), payload)
        atomic_write_text(run.path("report.md"), _render_report(payload))
        run.summary.update(
            {
                "model": model_name,
                "model_ref": model_ref,
                "threshold": threshold,
                "images": len(records),
                "detections": total_detections,
                "images_with_detections": summary["images_with_detections"],
                "save_annotated": bool(save_annotated),
            }
        )
        if dedupe_value is not None:
            run.summary["dedupe_removed"] = total_dedupe_removed
    return {"dataset": dataset, "run_id": run.run_id, "run_dir": run.dir, "payload": payload}
