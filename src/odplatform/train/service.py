"""训练服务：调用 YOLO 训练、复验验证集并记录可复现的实验产物。

设计要点：
- 整个流程放在 ``start_run("train", dataset=...)`` 中，运行目录、配置快照、日志与
  ``run.json`` 摘要由基础层统一维护；
- Ultralytics 的产物写到 ``<run>/yolo/``，运行目录里再落一份 ``metrics.json``，
  记录每轮指标、最佳轮次、验证集整体与逐类指标、峰值显存和产物清单；
- 只用 ``split="val"`` 复验，不读取测试集。测试集只允许在阶段 2 选优完成后使用；
- 只把用户能处理的错误包装成 ``TrainError``（数据未划分、权重缺失、显存不足等），
  程序缺陷继续保持原异常，便于排查。
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from odplatform.common.fileio import read_csv, read_yaml, write_json, write_yaml
from odplatform.common.paths import get_workspace, processed_dir
from odplatform.common.run import Run, start_run
from odplatform.data.core.config import load_dataset_config
from odplatform.train.config import TrainConfig
from odplatform.train.errors import TrainError
from odplatform.train.tracking import TrackingSession, open_tracking

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TrainResult:
    """一次训练运行的结果摘要与关键路径。

    Attributes:
        run_ref: 运行引用，例如 ``dsbi/train/20261229-150000-abcd``。
        run_dir: 运行目录的绝对路径。
        best_weights: 最佳权重 ``<run>/yolo/weights/best.pt`` 的绝对路径。
        summary: 写入 ``run.json`` 的摘要字典（同时写进 ``metrics.json`` 的顶层部分）。
    """

    run_ref: str
    run_dir: Path
    best_weights: Path
    summary: dict[str, Any]


def run_training(cfg: TrainConfig) -> TrainResult:
    """按配置训练 YOLO 检测模型，并在验证集上复验最佳权重。

    Args:
        cfg: 已校验的训练配置。

    Returns:
        训练结果；运行目录、``metrics.json`` 与最佳权重已写入工作区。

    Raises:
        TrainError: 数据集未划分、权重不存在、训练失败或产物不完整。
        OdpError: 数据集配置等上层错误。
    """
    dataset_cfg = load_dataset_config(cfg.dataset)
    if dataset_cfg.task != "detect":
        raise TrainError(
            f"数据集 {cfg.dataset} 的任务是 {dataset_cfg.task}，本训练目前只支持检测（detect）",
            hint="请使用 detect 数据集的 YOLO 导出；其他任务需要单独的模型与训练流程",
        )

    base = processed_dir(cfg.dataset)
    data_yaml = base / "yolo" / "data.yaml"
    split_json = base / "split.json"
    if not data_yaml.is_file() or not split_json.is_file():
        raise TrainError(
            f"数据集 {cfg.dataset} 还没有划分好的 YOLO 数据",
            hint=f"请先执行 odp data split {cfg.dataset}",
        )
    if not (base / "yolo" / "images" / "train").is_dir():
        raise TrainError(
            f"数据集 {cfg.dataset} 的 YOLO 训练图片目录不存在：{base / 'yolo' / 'images' / 'train'}",
            hint=f"请重新执行 odp data split {cfg.dataset} 生成划分后的数据",
        )

    model_path = _resolve_model_path(cfg.model)
    extra_datasets = _load_extra_datasets(cfg, base / "yolo" / "data.yaml")
    effective = cfg.as_dict()
    effective["model"] = model_path.as_posix()

    with start_run("train", dataset=cfg.dataset, config=effective) as run:
        run.add_input("dataset", f"{cfg.dataset}@{_sha256(split_json)[:12]}")
        for extra_name, _extra_yaml in extra_datasets:
            extra_split = processed_dir(extra_name) / "split.json"
            run.add_input(f"extra_train.{extra_name}", f"{extra_name}@{_sha256(extra_split)[:12]}")
        run.add_input("model", f"{model_path.name}@{_sha256(model_path)[:12]}")
        logger.info(
            "开始训练 %s：模型 %s，imgsz=%s，batch=%s，epochs=%s，max_det=%s，device=%s",
            cfg.name,
            model_path.name,
            cfg.imgsz,
            cfg.batch,
            cfg.epochs,
            cfg.max_det,
            cfg.device,
        )
        try:
            tracker = open_tracking(cfg, run_ref=run.ref, run_dir=run.dir, model_path=model_path)
        except Exception as exc:  # 追踪是辅助能力，任何初始化问题都不应影响训练
            logger.warning("MLflow 实验追踪初始化失败，训练继续：%s", exc)
            tracker = TrackingSession(
                info={
                    "status": "failed",
                    "error": f"初始化追踪：{type(exc).__name__}: {exc}"[:500],
                }
            )
        try:
            summary = _train_and_validate(
                cfg,
                run=run,
                model_path=model_path,
                data_yaml=data_yaml,
                extra_datasets=extra_datasets,
                tracker=tracker,
            )
        except BaseException as exc:
            run.summary["mlflow"] = tracker.fail(exc)
            raise
        run.summary.update(summary)

    return TrainResult(
        run_ref=run.ref,
        run_dir=run.dir,
        best_weights=run.dir / "yolo" / "weights" / "best.pt",
        summary=summary,
    )


def _resolve_model_path(model: str) -> Path:
    """把配置里的权重路径解析为绝对路径并确认文件存在。"""
    path = Path(model)
    if not path.is_absolute():
        path = get_workspace() / path
    path = path.resolve()
    if not path.is_file():
        raise TrainError(
            f"找不到模型权重文件：{path}",
            hint="请检查训练配置里的 model 路径；基线权重放在 data/raw/pretrained/ 下",
        )
    return path


def _sha256(path: Path) -> str:
    """计算文件的 SHA-256，用于在运行记录里标识输入版本。"""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _class_names(names: Any, *, dataset: str, where: str) -> tuple[str, ...]:
    """读取 data.yaml 的 names，统一成按类别编号排序的元组。"""
    if isinstance(names, dict):
        try:
            ordered = [str(names[key]) for key in sorted(names, key=int)]
        except (TypeError, ValueError) as exc:
            raise TrainError(
                f"数据集 {dataset} 的 {where} 中 names 的键不是整数类别编号",
                hint="请检查 data.yaml 的 names 映射，例如 {0: b01, 1: b02, ...}",
            ) from exc
        return tuple(ordered)
    if isinstance(names, (list, tuple)):
        return tuple(str(item) for item in names)
    raise TrainError(
        f"数据集 {dataset} 的 {where} 缺少可解析的 names 类别表",
        hint="请先执行 odp data split 重新生成 YOLO 的 data.yaml",
    )


def _load_extra_datasets(cfg: TrainConfig, primary_yaml: Path) -> list[tuple[str, Path]]:
    """检查额外训练数据集并返回 ``(名称, yolo/data.yaml)`` 列表。

    额外数据集只贡献 train 划分；它们的类别表必须与主数据集完全一致，
    否则同一个类别编号在不同数据里含义不同，训练结果没有意义。
    """
    if not cfg.extra_train:
        return []
    primary = read_yaml(primary_yaml)
    if not isinstance(primary, dict):
        raise TrainError(
            f"主数据集 {cfg.dataset} 的 YOLO 配置不是键值对：{primary_yaml}",
            hint="请重新执行 odp data split " + cfg.dataset,
        )
    primary_names = _class_names(primary.get("names"), dataset=cfg.dataset, where="yolo/data.yaml")
    extras: list[tuple[str, Path]] = []
    for extra_name in cfg.extra_train:
        extra_cfg = load_dataset_config(extra_name)
        if extra_cfg.task != "detect":
            raise TrainError(
                f"额外训练数据集 {extra_name} 的任务是 {extra_cfg.task}，本训练只支持检测（detect）",
                hint="请从 extra_train 中移除该数据集，或为它提供 detect 的 YOLO 导出",
            )
        extra_base = processed_dir(extra_name)
        extra_yaml = extra_base / "yolo" / "data.yaml"
        extra_split = extra_base / "split.json"
        if not extra_yaml.is_file() or not extra_split.is_file():
            raise TrainError(
                f"额外训练数据集 {extra_name} 还没有划分好的 YOLO 数据",
                hint=f"请先执行 odp data split {extra_name}，再运行本次训练",
            )
        if not (extra_base / "yolo" / "images" / "train").is_dir():
            raise TrainError(
                f"额外训练数据集 {extra_name} 的 YOLO 训练图片目录不存在："
                f"{extra_base / 'yolo' / 'images' / 'train'}",
                hint=f"请重新执行 odp data split {extra_name} 生成划分后的数据",
            )
        extra_data = read_yaml(extra_yaml)
        extra_names = _class_names(
            extra_data.get("names") if isinstance(extra_data, dict) else None,
            dataset=extra_name,
            where="yolo/data.yaml",
        )
        if extra_names != primary_names:
            raise TrainError(
                f"额外训练数据集 {extra_name} 的类别表与主数据集 {cfg.dataset} 不一致",
                hint=(
                    f"两个数据集的 YOLO 数据必须使用完全相同的 {len(primary_names)} 个类别名与顺序；"
                    "请检查各自 configs/datasets/*.yaml 后重新执行 odp data convert 与 split"
                ),
            )
        extras.append((extra_name, extra_yaml))
    return extras


def _train_entries(data: dict[str, Any], *, dataset: str, base: Path) -> list[str]:
    """解析某个数据集 data.yaml 的 train 项为绝对路径列表。"""
    train = data.get("train")
    if isinstance(train, str):
        raw = [train]
    elif isinstance(train, list):
        raw = [str(item) for item in train]
    else:
        raise TrainError(
            f"数据集 {dataset} 的 yolo/data.yaml 缺少 train 数据路径",
            hint="请先执行 odp data split 重新生成 YOLO 的 data.yaml",
        )
    entries: list[str] = []
    for item in raw:
        path = Path(item)
        if not path.is_absolute():
            path = base / path
        path = path.resolve()
        if not path.exists():
            raise TrainError(
                f"数据集 {dataset} 的训练数据不存在：{path}",
                hint=f"请检查 data.yaml 的 train 路径，或重新执行 odp data split {dataset}",
            )
        entries.append(path.as_posix())
    return entries


def _combined_data_yaml(
    cfg: TrainConfig,
    *,
    run: Run,
    primary_yaml: Path,
    extra_datasets: list[tuple[str, Path]],
) -> Path:
    """生成把额外数据集 train 划分追加进来的派生 data.yaml（验证/测试保持主数据集）。"""
    primary = read_yaml(primary_yaml)
    if not isinstance(primary, dict):
        raise TrainError(
            f"主数据集 {cfg.dataset} 的 YOLO 配置不是键值对：{primary_yaml}",
            hint="请重新执行 odp data split " + cfg.dataset,
        )
    raw_base = primary.get("path") or primary_yaml.parent
    base = Path(str(raw_base))
    if not base.is_absolute():
        base = get_workspace() / base
    base = base.resolve()
    entries = _train_entries(primary, dataset=cfg.dataset, base=base)
    for extra_name, extra_yaml in extra_datasets:
        extra = read_yaml(extra_yaml)
        if not isinstance(extra, dict):
            raise TrainError(
                f"额外训练数据集 {extra_name} 的 YOLO 配置不是键值对：{extra_yaml}",
                hint="请重新执行 odp data split " + extra_name,
            )
        extra_raw_base = extra.get("path") or extra_yaml.parent
        extra_base = Path(str(extra_raw_base))
        if not extra_base.is_absolute():
            extra_base = get_workspace() / extra_base
        entries.extend(_train_entries(extra, dataset=extra_name, base=extra_base.resolve()))
    combined = dict(primary)
    combined["path"] = base.as_posix()
    combined["train"] = entries
    target = run.path("data.yaml")
    write_yaml(
        target,
        combined,
        header="本次训练实际使用的数据配置（由程序生成：主数据集 train + 额外数据集 train）",
    )
    return target


def _train_and_validate(
    cfg: TrainConfig,
    *,
    run: Run,
    model_path: Path,
    data_yaml: Path,
    extra_datasets: list[tuple[str, Path]],
    tracker: TrackingSession,
) -> dict[str, Any]:
    """训练、读取 results.csv、用 best.pt 在验证集复验，写 metrics.json 并返回摘要。"""
    torch = _import_torch()
    ultralytics = _import_ultralytics()
    yolo = ultralytics.YOLO

    cuda = bool(torch.cuda.is_available())
    device_name = torch.cuda.get_device_name(0) if cuda else "cpu"
    if cuda:
        torch.cuda.reset_peak_memory_stats()

    if extra_datasets:
        data_yaml = _combined_data_yaml(
            cfg, run=run, primary_yaml=data_yaml, extra_datasets=extra_datasets
        )
        logger.info("额外训练数据集：%s；派生数据配置：%s", ", ".join(cfg.extra_train), data_yaml)

    train_args: dict[str, Any] = {
        "data": str(data_yaml),
        "epochs": cfg.epochs,
        "imgsz": cfg.imgsz,
        "batch": cfg.batch,
        "patience": cfg.patience,
        "device": cfg.device,
        "workers": cfg.workers,
        "cache": cfg.cache,
        "seed": cfg.seed,
        "deterministic": True,
        "optimizer": cfg.optimizer,
        "nbs": cfg.nbs,
        "project": str(run.dir),
        "name": "yolo",
        "exist_ok": True,
        "plots": True,
        "verbose": cfg.verbose,
        "max_det": cfg.max_det,
        **cfg.augment,
    }
    if cfg.lr0 is not None:
        train_args["lr0"] = cfg.lr0
    model = yolo(str(model_path))
    logger.info(
        "Ultralytics %s，PyTorch %s，设备 %s",
        ultralytics.__version__,
        torch.__version__,
        device_name,
    )
    logger.info("训练参数：%s", train_args)
    logger.info("训练输出目录：%s", run.dir / "yolo")
    try:
        model.train(**train_args)
    except Exception as exc:
        if _is_out_of_memory(exc):
            raise TrainError(
                "训练时显存或内存不足",
                hint="请降低 batch 或 imgsz 后重试，或关闭占用显存的其他程序",
            ) from exc
        raise

    yolo_dir = run.dir / "yolo"
    best_path = yolo_dir / "weights" / "best.pt"
    if not best_path.is_file():
        raise TrainError(
            f"训练结束但没有找到最佳权重：{best_path}",
            hint="请查看运行目录的 run.log 与 yolo 目录，确认训练是否真正完成了至少一轮",
        )

    results_path = yolo_dir / "results.csv"
    rows = _read_results(results_path)
    if not rows:
        raise TrainError(
            f"训练没有产出可用的 results.csv：{results_path}",
            hint="请查看 run.log 与 yolo 目录；Ultralytics 版本变化时指标列名可能不同",
        )
    tracker.log_epochs(rows)
    last_row = max(rows, key=lambda row: _epoch(row))
    best_row = max(rows, key=_fitness)
    best_epoch = _epoch(best_row)
    best_metrics = {
        "precision": _row_metric(best_row, "metrics/precision(B)"),
        "recall": _row_metric(best_row, "metrics/recall(B)"),
        "mAP50": _row_metric(best_row, "metrics/mAP50(B)"),
        "mAP50_95": _row_metric(best_row, "metrics/mAP50-95(B)"),
        "fitness": _fitness(best_row),
    }
    epochs_completed = len(rows)
    total_time_s = _row_optional_float(last_row, "time")
    logger.info(
        "训练完成：共 %d 轮（计划 %d 轮），最佳轮次 %d，mAP50=%.4f，mAP50-95=%.4f",
        epochs_completed,
        cfg.epochs,
        best_epoch,
        best_metrics["mAP50"],
        best_metrics["mAP50_95"],
    )

    logger.info("用最佳权重在验证集上复验：%s", best_path)
    validator = yolo(str(best_path))
    val = validator.val(
        data=str(data_yaml),
        imgsz=cfg.imgsz,
        batch=cfg.batch,
        device=cfg.device,
        split="val",
        workers=cfg.workers,
        project=str(run.dir),
        name="val",
        exist_ok=True,
        plots=True,
        max_det=cfg.max_det,
        verbose=False,
    )
    val_results = {str(key): _num(value) for key, value in (val.results_dict or {}).items()}
    per_class = _per_class_metrics(val, validator)
    for row in per_class:
        logger.info(
            "类别 %s：P=%s R=%s F1=%s AP50=%s AP50-95=%s",
            row["name"],
            _fmt(row["precision"]),
            _fmt(row["recall"]),
            _fmt(row["f1"]),
            _fmt(row["ap50"]),
            _fmt(row["ap50_95"]),
        )

    vram_peak_mb: float | None = None
    if cuda:
        try:
            vram_peak_mb = round(torch.cuda.max_memory_allocated() / (1024 * 1024), 1)
        except Exception:  # 某些驱动/后端取不到峰值时不影响训练结果
            vram_peak_mb = None

    environment = {
        "device": device_name,
        "torch": str(torch.__version__),
        "cuda": str(torch.version.cuda) if cuda else None,
        "ultralytics": str(ultralytics.__version__),
        "seed": cfg.seed,
        "deterministic": True,
    }
    artifacts = _artifacts(run.dir)
    metrics: dict[str, Any] = {
        "name": cfg.name,
        "dataset": cfg.dataset,
        "extra_train": list(cfg.extra_train),
        "config": cfg.as_dict(),
        "train": {
            "epochs_requested": cfg.epochs,
            "epochs_completed": epochs_completed,
            "stopped_early": epochs_completed < cfg.epochs,
            "patience": cfg.patience,
            "best_epoch": best_epoch,
            **best_metrics,
            "total_time_s": total_time_s,
            "vram_peak_mb": vram_peak_mb,
        },
        "val": val_results,
        "per_class": per_class,
        "environment": environment,
        "artifacts": artifacts,
    }
    initial_tracking = dict(tracker.info)
    metrics["mlflow"] = initial_tracking
    write_json(run.path("metrics.json"), metrics)
    tracking_info = tracker.finish(metrics=metrics, artifacts=artifacts, run_dir=run.dir)
    if tracking_info != initial_tracking:
        metrics["mlflow"] = tracking_info
        write_json(run.path("metrics.json"), metrics)
    logger.info("指标已写入：%s", run.dir / "metrics.json")

    return {
        "config_name": cfg.name,
        "dataset": cfg.dataset,
        "extra_train": list(cfg.extra_train),
        "model": model_path.name,
        "imgsz": cfg.imgsz,
        "batch": cfg.batch,
        "epochs_requested": cfg.epochs,
        "epochs_completed": epochs_completed,
        "stopped_early": epochs_completed < cfg.epochs,
        "patience": cfg.patience,
        "best_epoch": best_epoch,
        **best_metrics,
        "total_time_s": total_time_s,
        "vram_peak_mb": vram_peak_mb,
        "val": val_results,
        "per_class": per_class,
        "environment": environment,
        "artifacts": artifacts,
        "metrics_file": "metrics.json",
        "best_weights": "yolo/weights/best.pt",
        "mlflow": tracking_info,
    }


def _import_torch():
    """延迟导入 PyTorch，避免仅解析配置时也加载大库。"""
    try:
        import torch
    except ImportError as exc:  # pragma: no cover - 依赖缺失才触发
        raise TrainError(
            "训练需要 PyTorch，但当前环境没有安装", hint="请执行 uv sync 安装依赖"
        ) from exc
    return torch


def _import_ultralytics():
    """延迟导入 Ultralytics，避免仅解析配置时也加载大库。"""
    try:
        import ultralytics
    except ImportError as exc:  # pragma: no cover - 依赖缺失才触发
        raise TrainError(
            "训练需要 Ultralytics，但当前环境没有安装", hint="请执行 uv sync 安装依赖"
        ) from exc
    return ultralytics


def _is_out_of_memory(exc: Exception) -> bool:
    """判断异常是否属于显存/内存不足。"""
    text = f"{type(exc).__name__} {exc}".lower()
    return "outofmemory" in text or "out of memory" in text or "cuda error: out of memory" in text


def _read_results(path: Path) -> list[dict[str, str]]:
    """读取 Ultralytics 的 results.csv，去掉列名两侧空白并丢弃空行。"""
    if not path.is_file():
        return []
    rows: list[dict[str, str]] = []
    for raw in read_csv(path):
        row = {
            str(key).strip(): (value.strip() if isinstance(value, str) else value)
            for key, value in raw.items()
        }
        if any(value != "" for value in row.values()):
            rows.append(row)
    return rows


def _num(value: Any) -> float:
    """把 numpy 标量/字符串/数字统一转成 Python float。"""
    try:
        return float(value.item() if hasattr(value, "item") else value)
    except (TypeError, ValueError) as exc:
        raise TrainError(
            f"无法解析指标数值：{value!r}", hint="Ultralytics 的指标格式可能变了，请检查版本"
        ) from exc


def _epoch(row: dict[str, str]) -> int:
    """results.csv 一行里的轮次（从 1 开始）。"""
    try:
        return int(float(row["epoch"]))
    except (KeyError, TypeError, ValueError) as exc:
        raise TrainError(
            "results.csv 缺少可解析的 epoch 列",
            hint="请检查 Ultralytics 版本的 results.csv 格式",
        ) from exc


def _fitness(row: dict[str, str]) -> float:
    """按 Ultralytics 的默认权重 0.1*mAP50 + 0.9*mAP50-95 计算轮次得分。"""
    return 0.1 * _row_metric(row, "metrics/mAP50(B)") + 0.9 * _row_metric(
        row, "metrics/mAP50-95(B)"
    )


def _row_metric(row: dict[str, str], key: str) -> float:
    """读取 results.csv 一行的指标，缺列或非数字时报错。"""
    if key not in row:
        raise TrainError(
            f"results.csv 缺少指标列 {key}",
            hint="当前 Ultralytics 版本的指标列名可能不同，请检查 results.csv 表头",
        )
    return _num(row[key])


def _row_optional_float(row: dict[str, str], key: str) -> float | None:
    """读取可选的数值列，缺失或为空时返回 None。"""
    value = row.get(key)
    if value is None or value == "":
        return None
    try:
        return _num(value)
    except TrainError:
        return None


def _fmt(value: float | None) -> str:
    """格式化可为空的指标，用于日志输出。"""
    return "—" if value is None else f"{value:.3f}"


def _at(sequence: Any, index: int) -> float | None:
    """安全获取序列里的数值，缺失或越界返回 None。"""
    if sequence is None:
        return None
    try:
        if index >= len(sequence):
            return None
        return _num(sequence[index])
    except (TypeError, IndexError, TrainError):
        return None


def _per_class_metrics(val: Any, validator: Any) -> list[dict[str, Any]]:
    """从 Ultralytics 验证结果里整理逐类指标。

    未在验证集出现或没有被检出的类别不会出现在 ``ap_class_index`` 里；
    完整 63 类里缺失的类别由后续评估报告单独说明，不在训练阶段伪造 0 值。
    """
    box = getattr(val, "box", None)
    if box is None:
        return []
    names = getattr(validator, "names", {}) or {}
    results: list[dict[str, Any]] = []
    indices = getattr(box, "ap_class_index", None)
    if indices is None:
        return []
    for i, class_index in enumerate(indices):
        class_id = int(class_index)
        if isinstance(names, dict):
            name = str(names.get(class_id, class_id))
        else:
            try:
                name = str(names[class_id])
            except (IndexError, TypeError):
                name = str(class_id)
        precision = _at(getattr(box, "p", None), i)
        recall = _at(getattr(box, "r", None), i)
        f1 = _at(getattr(box, "f1", None), i)
        if f1 is None and precision is not None and recall is not None and (precision + recall) > 0:
            f1 = 2 * precision * recall / (precision + recall)
        ap50: float | None = None
        ap50_95: float | None = None
        all_ap = getattr(box, "all_ap", None)
        if all_ap is not None:
            try:
                row = all_ap[i]
                ap50 = _num(row[0])
                ap50_95 = _num(sum([_num(v) for v in row]) / len(row))
            except (TypeError, IndexError, ZeroDivisionError, TrainError):
                ap50 = None
                ap50_95 = None
        results.append(
            {
                "class_id": class_id,
                "name": name,
                "precision": precision,
                "recall": recall,
                "f1": f1,
                "ap50": ap50,
                "ap50_95": ap50_95,
            }
        )
    return results


def _artifacts(run_dir: Path) -> dict[str, Any]:
    """列出本次运行的关键产物（相对运行目录的路径）。"""
    plots = sorted(
        path.relative_to(run_dir).as_posix() for path in run_dir.rglob("*.png") if path.is_file()
    )
    weights = sorted(
        path.relative_to(run_dir).as_posix() for path in run_dir.rglob("*.pt") if path.is_file()
    )
    return {
        "weights": weights,
        "plots": plots,
        "results_csv": "yolo/results.csv" if (run_dir / "yolo" / "results.csv").is_file() else None,
        "metrics_json": "metrics.json",
    }
