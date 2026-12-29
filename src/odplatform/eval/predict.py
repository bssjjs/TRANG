"""评估所需的模型调用与数据定位：读取划分、取标注、批量预测、阈值选择。"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from odplatform.common.fileio import read_json, read_jsonl, read_yaml
from odplatform.common.naming import check_name
from odplatform.common.paths import processed_dir
from odplatform.eval.analysis import choose_threshold, threshold_sweep
from odplatform.eval.errors import EvalError

# 置信度阈值候选：覆盖从高召回到高精确率的常用范围；最终取验证集 F1 最高的一档
DEFAULT_THRESHOLDS: tuple[float, ...] = (
    0.01,
    0.05,
    0.10,
    0.15,
    0.20,
    0.25,
    0.30,
    0.35,
    0.40,
    0.45,
    0.50,
    0.55,
    0.60,
    0.65,
    0.70,
    0.75,
    0.80,
    0.85,
    0.90,
)


@dataclass(frozen=True)
class SplitData:
    """一个已划分数据集的某个子集：图片路径、标注索引与类别表。"""

    dataset: str
    part: str
    ids: tuple[str, ...]
    image_paths: tuple[Path, ...]
    classes: tuple[str, ...]
    manifest: dict[str, dict[str, Any]]
    data_yaml: Path
    split_path: Path
    manifest_path: Path


def sha256_file(path: Path) -> str:
    """计算文件 SHA-256。"""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _class_names(names: Any, *, dataset: str, where: str) -> tuple[str, ...]:
    """把 data.yaml 的 names 统一为按类别号排序的类别名元组。"""
    if isinstance(names, dict):
        try:
            ordered = [str(names[key]) for key in sorted(names, key=int)]
        except (TypeError, ValueError) as exc:
            raise EvalError(
                f"数据集 {dataset} 的 {where} 中 names 的键不是整数类别编号",
                hint="请检查 data.yaml 的 names 映射，例如 {0: b01, 1: b02, ...}",
            ) from exc
        return tuple(ordered)
    if isinstance(names, (list, tuple)):
        return tuple(str(item) for item in names)
    raise EvalError(
        f"数据集 {dataset} 的 {where} 缺少可解析的 names 类别表",
        hint="请先执行 odp data split 重新生成 YOLO 的 data.yaml",
    )


def load_split_data(dataset: str, part: str) -> SplitData:
    """读取某个数据集某个划分的图片路径、清单和类别表。

    Args:
        dataset: 数据集名，对应 ``configs/datasets/<dataset>.yaml``。
        part: 划分名，``train``、``val`` 或 ``test``。

    Raises:
        EvalError: 数据尚未转换/划分，或清单、图片、标注不完整。
    """
    dataset = check_name(dataset, "数据集名")
    if part not in {"train", "val", "test"}:
        raise EvalError(
            f"不支持的划分：{part}",
            hint="只支持 train、val、test；测试集评估请使用 --part test",
        )
    base = processed_dir(dataset)
    yolo_dir = base / "yolo"
    data_yaml = yolo_dir / "data.yaml"
    split_path = base / "split.json"
    manifest_path = base / "manifest.jsonl"
    if not data_yaml.is_file() or not split_path.is_file() or not manifest_path.is_file():
        raise EvalError(
            f"数据集 {dataset} 还没有划分好的数据",
            hint=f"请先执行 odp data convert {dataset} 与 odp data split {dataset}",
        )
    data = read_yaml(data_yaml)
    classes = _class_names(
        data.get("names") if isinstance(data, dict) else None,
        dataset=dataset,
        where="yolo/data.yaml",
    )
    split = read_json(split_path)
    assignments = split.get("assignments") if isinstance(split, dict) else None
    if not isinstance(assignments, dict) or not isinstance(assignments.get(part), list):
        raise EvalError(
            f"数据集 {dataset} 的 split.json 里没有 {part} 划分",
            hint=f"请重新执行 odp data split {dataset}",
        )
    ids = tuple(str(item) for item in assignments[part])
    if not ids:
        raise EvalError(
            f"数据集 {dataset} 的 {part} 划分为空，无法评估",
            hint="请检查数据划分；评估需要该划分至少包含一张图片",
        )
    images_dir = yolo_dir / "images" / part
    image_paths = tuple(images_dir / sample_id for sample_id in ids)
    missing = [path for path in image_paths if not path.is_file()]
    if missing:
        raise EvalError(
            f"数据集 {dataset} 的 {part} 划分有 {len(missing)} 张图片不存在，例如：{missing[0]}",
            hint=f"请重新执行 odp data split {dataset}，不要手工移动划分后的图片",
        )
    manifest = {str(entry["id"]): entry for entry in read_jsonl(manifest_path)}
    absent = [sample_id for sample_id in ids if sample_id not in manifest]
    if absent:
        raise EvalError(
            f"数据集 {dataset} 的 split.json 有 {len(absent)} 个样本不在 manifest.jsonl 中，例如：{absent[0]}",
            hint="样本清单与划分不一致，请重新执行 odp data split",
        )
    return SplitData(
        dataset=dataset,
        part=part,
        ids=ids,
        image_paths=image_paths,
        classes=classes,
        manifest=manifest,
        data_yaml=data_yaml,
        split_path=split_path,
        manifest_path=manifest_path,
    )


def ground_truth(split: SplitData) -> dict[str, list[dict[str, Any]]]:
    """把 manifest 里的标注转换成按图片 id 分组的 ``cls``/``box`` 列表。"""
    class_index = {name: index for index, name in enumerate(split.classes)}
    result: dict[str, list[dict[str, Any]]] = {}
    for sample_id in split.ids:
        entry = split.manifest[sample_id]
        objects: list[dict[str, Any]] = []
        for obj in entry.get("objects", []):
            name = str(obj.get("cls", ""))
            if name not in class_index:
                raise EvalError(
                    f"样本 {sample_id} 的标注类别 {name!r} 不在类别表里",
                    hint="请重新执行数据转换与划分，确认类别表一致",
                )
            box = obj.get("box")
            if not isinstance(box, (list, tuple)) or len(box) != 4:
                raise EvalError(
                    f"样本 {sample_id} 的标注框不是 4 个数字：{box!r}",
                    hint="请检查 manifest.jsonl，或重新执行数据转换",
                )
            try:
                values = [float(value) for value in box]
            except (TypeError, ValueError) as exc:
                raise EvalError(
                    f"样本 {sample_id} 的标注框坐标不是数字：{box!r}",
                    hint="请检查 manifest.jsonl，或重新执行数据转换",
                ) from exc
            if (
                not all(math.isfinite(value) for value in values)
                or values[2] <= values[0]
                or values[3] <= values[1]
            ):
                raise EvalError(
                    f"样本 {sample_id} 的标注框坐标无效：{box!r}",
                    hint="标注框应满足 x1<x2 且 y1<y2；请重新执行数据转换",
                )
            objects.append(
                {
                    "cls": class_index[name],
                    "box": tuple(values),
                }
            )
        result[sample_id] = objects
    return result


def train_summary(dataset: str) -> tuple[set[str], dict[int, int]]:
    """返回训练集出现过的来源分组（书）集合与每个类别的标注数。"""
    try:
        train = load_split_data(dataset, "train")
    except EvalError:
        return set(), {}
    books = {sample_id.split("/", 1)[0] for sample_id in train.ids if "/" in sample_id}
    counts: dict[int, int] = {}
    gt = ground_truth(train)
    for sample_id in train.ids:
        for obj in gt[sample_id]:
            counts[obj["cls"]] = counts.get(obj["cls"], 0) + 1
    return books, counts


def _import_ultralytics():
    """延迟导入 Ultralytics，避免只做数据检查时也加载大库。"""
    try:
        from ultralytics import YOLO
    except ImportError as exc:  # pragma: no cover - 依赖缺失才触发
        raise EvalError(
            "评估需要 Ultralytics，但当前环境没有安装", hint="请执行 uv sync 安装依赖"
        ) from exc
    return YOLO


def predict_images(
    weights_path: Path | str,
    image_paths: tuple[Path, ...] | list[Path],
    *,
    imgsz: int,
    batch: int,
    conf: float,
    max_det: int,
    device: str = "0",
    iou: float = 0.7,
) -> list[list[dict[str, Any]]]:
    """对图片列表逐张预测，返回与输入顺序一致的预测列表。

    每个预测含 ``cls``（整数类别号）、``conf``（置信度）、``box``（xyxy）。
    预测顺序与传入列表严格对应；调用方用输入下标映射图片 id，避免处理 Windows 中文路径。
    """
    if not image_paths:
        return []
    YOLO = _import_ultralytics()
    model = YOLO(str(weights_path))
    paths = [str(path) for path in image_paths]
    results = model.predict(
        source=paths,
        imgsz=imgsz,
        batch=batch,
        conf=conf,
        iou=iou,
        device=device,
        max_det=max_det,
        stream=True,
        verbose=False,
        save=False,
        augment=False,
    )
    output: list[list[dict[str, Any]]] = []
    for result in results:
        boxes = getattr(result, "boxes", None)
        if boxes is None or len(boxes) == 0:
            output.append([])
            continue
        xyxy = boxes.xyxy.detach().cpu().numpy().tolist()
        confidences = boxes.conf.detach().cpu().numpy().tolist()
        class_ids = boxes.cls.detach().cpu().numpy().astype(int).tolist()
        output.append(
            [
                {
                    "cls": int(class_id),
                    "conf": float(confidence),
                    "box": tuple(float(value) for value in box),
                }
                for box, confidence, class_id in zip(xyxy, confidences, class_ids, strict=True)
            ]
        )
    if len(output) != len(paths):
        raise EvalError(
            f"预测返回了 {len(output)} 张图的结果，但输入有 {len(paths)} 张",
            hint="请检查图片来源是否可读；可先用 odp data check 确认图片完整",
        )
    return output


def select_confidence_threshold(
    weights_path: Path | str,
    split: SplitData,
    *,
    imgsz: int,
    batch: int,
    max_det: int,
    device: str = "0",
    iou_threshold: float = 0.5,
    thresholds: tuple[float, ...] = DEFAULT_THRESHOLDS,
) -> dict[str, Any]:
    """只在验证集上扫描置信度阈值并选 F1 最高的一档。

    Returns:
        含 ``selected``、``criterion``、``iou``、``selected_metrics`` 与 ``candidates`` 的字典，
        可直接写入模型的 ``threshold.json`` 与 ``model.json``。
    """
    if split.part != "val":
        raise EvalError(
            f"置信度阈值只能在验证集上选择，当前传入的是 {split.part} 划分",
            hint="请使用验证集（val）做阈值选择，测试集只用于最终一次评估",
        )
    prediction_map = predict_images(
        weights_path,
        split.image_paths,
        imgsz=imgsz,
        batch=batch,
        conf=0.001,
        max_det=max_det,
        device=device,
    )
    predictions = dict(zip(split.ids, prediction_map, strict=True))
    gt = ground_truth(split)
    rows = threshold_sweep(gt, predictions, split.ids, thresholds, iou_threshold)
    best = choose_threshold(rows)
    fallback = False
    if float(best["f1"]) <= 0:
        fallback = True
        best = next((row for row in rows if abs(row["threshold"] - 0.25) < 1e-9), rows[0])
    return {
        "criterion": "F1（micro，类别感知匹配，IoU=0.5）",
        "iou": iou_threshold,
        "selected": float(best["threshold"]),
        "selected_metrics": {
            "precision": best["precision"],
            "recall": best["recall"],
            "f1": best["f1"],
            "localization_recall": best["localization_recall"],
            "tp": best["tp"],
            "fp": best["fp"],
            "fn": best["fn"],
        },
        "fallback": fallback,
        "candidates": rows,
    }


def val_overview(val: Any) -> dict[str, float]:
    """从 Ultralytics 的验证结果里取整体指标（mAP 与验证器口径 P/R）。"""
    results = getattr(val, "results_dict", None) or {}

    def _pick(*keys: str) -> float | None:
        for key in keys:
            if key in results:
                try:
                    value = results[key]
                    return float(value.item() if hasattr(value, "item") else value)
                except (TypeError, ValueError):
                    return None
        return None

    labels = {
        "precision": ("metrics/precision(B)", "precision"),
        "recall": ("metrics/recall(B)", "recall"),
        "mAP50": ("metrics/mAP50(B)", "mAP50"),
        "mAP50_95": ("metrics/mAP50-95(B)", "mAP50_95"),
        "fitness": ("fitness",),
    }
    overview: dict[str, float] = {}
    for name, keys in labels.items():
        value = _pick(*keys)
        if value is not None:
            overview[name] = value
    return overview


def ap_by_class(val: Any) -> dict[int, dict[str, float]]:
    """从 Ultralytics 验证结果里取每个类别的 AP50 与 AP50-95。"""
    box = getattr(val, "box", None)
    if box is None:
        return {}
    indices = getattr(box, "ap_class_index", None)
    all_ap = getattr(box, "all_ap", None)
    if indices is None or all_ap is None:
        return {}
    result: dict[int, dict[str, float]] = {}
    try:
        for position, class_index in enumerate(indices):
            row = all_ap[position]
            values = [float(item.item() if hasattr(item, "item") else item) for item in row]
            if not values:
                continue
            result[int(class_index)] = {
                "ap50": values[0],
                "ap50_95": sum(values) / len(values),
            }
    except (TypeError, IndexError, ValueError):
        return result
    return result
