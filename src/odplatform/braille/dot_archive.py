"""凸点模型归档：归档最佳权重、导出 ONNX，并生成供 Web 与论文引用的模型卡。"""

from __future__ import annotations

import hashlib
import shutil
import tempfile
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from typing import Any

from odplatform.braille import dot_runtime
from odplatform.braille.errors import BrailleInputError
from odplatform.common.fileio import (
    link_or_copy,
    read_bytes,
    read_csv,
    read_json,
    read_yaml,
    replace_dir,
    write_json,
)
from odplatform.common.paths import runs_dir

MODEL_ARTIFACTS = (
    "results.csv",
    "results.png",
    "BoxPR_curve.png",
    "BoxF1_curve.png",
    "confusion_matrix.png",
    "confusion_matrix_normalized.png",
)


def _now() -> str:
    """当前本地时间（ISO 8601，精确到秒）。"""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _sha256(path: Path) -> str:
    """计算文件 SHA-256 十六进制摘要。"""
    return hashlib.sha256(read_bytes(path)).hexdigest()


def _extract_metrics(report: Any) -> dict[str, Any]:
    """从评估报告中取出指标字典；已是扁平字典时原样浅拷贝返回。"""
    if not isinstance(report, dict):
        return {}
    metrics = report.get("metrics")
    if isinstance(metrics, dict):
        return dict(metrics)
    return dict(report)


def _variant_metrics(report: Any) -> dict[str, Any]:
    """从评估报告中取出分变体指标（没有时返回空字典）。"""
    if isinstance(report, dict) and isinstance(report.get("variants"), dict):
        return dict(report["variants"])
    return {}


def _fitness(row: dict[str, str]) -> float:
    """按 Ultralytics 的默认权重（mAP50 占 0.1、mAP50-95 占 0.9）计算选模得分。"""
    try:
        map50 = float(row.get("metrics/mAP50(B)", 0.0) or 0.0)
        map50_95 = float(row.get("metrics/mAP50-95(B)", 0.0) or 0.0)
    except ValueError:
        return 0.0
    return 0.1 * map50 + 0.9 * map50_95


def _best_results_row(run_path: Path) -> dict[str, str] | None:
    """从 YOLO 的 results.csv 中取出选模得分最高的一轮；没有该文件时返回 None。"""
    path = run_path / "yolo" / "results.csv"
    if not path.is_file():
        return None
    try:
        rows = read_csv(path)
    except (OSError, ValueError):
        return None
    if not rows:
        return None
    return max(rows, key=_fitness)


def _load_optional_report(path: str | Path | None) -> Any:
    """读取路径指向的评估 JSON；路径为空时返回 None。"""
    if path is None:
        return None
    target = Path(path)
    if not target.is_absolute():
        from odplatform.common.paths import get_workspace

        target = get_workspace() / target
    if not target.is_file():
        raise BrailleInputError(
            f"找不到评估报告：{target}", hint="请先运行 odp braille eval 生成报告"
        )
    return read_json(target)


def find_training_run(dataset: str, run_id: str | None = None) -> Path:
    """找到已完成的训练运行目录；未指定 run_id 时按验证集 mAP50 选最优。"""
    root = runs_dir() / dataset / "train"
    if not root.is_dir():
        raise BrailleInputError(
            f"找不到训练目录：{root}", hint="请先运行 odp train run 完成凸点模型训练"
        )
    if run_id:
        candidate = root / run_id
        if not (candidate / "yolo" / "weights" / "best.pt").is_file():
            raise BrailleInputError(
                f"训练运行 {run_id} 缺少 yolo/weights/best.pt",
                hint="请确认 run_id 正确且训练已经产生权重",
            )
        return candidate
    candidates: list[tuple[float, float, Path]] = []
    for folder in sorted(path for path in root.iterdir() if path.is_dir()):
        if not (folder / "yolo" / "weights" / "best.pt").is_file():
            continue
        run_meta: dict[str, Any] = {}
        metrics: dict[str, Any] = {}
        with suppress(Exception):
            run_meta = read_json(folder / "run.json")
        with suppress(Exception):
            metrics = read_json(folder / "metrics.json")
        if run_meta.get("status") not in {None, "completed", "succeeded"}:
            continue
        summary = metrics if metrics else run_meta.get("summary", {})
        val = summary.get("val") if isinstance(summary, dict) else None
        map50 = 0.0
        if isinstance(val, dict):
            map50 = float(val.get("mAP50", val.get("metrics/mAP50(B)", 0.0)) or 0.0)
        if map50 == 0.0 and isinstance(summary, dict):
            map50 = float(summary.get("mAP50", 0.0) or 0.0)
        if map50 == 0.0:
            best_row = _best_results_row(folder)
            if best_row is not None:
                with suppress(ValueError):
                    map50 = float(best_row.get("metrics/mAP50(B)", 0.0) or 0.0)
        candidates.append(
            (map50, (folder / "yolo" / "weights" / "best.pt").stat().st_mtime, folder)
        )
    if not candidates:
        raise BrailleInputError(
            f"数据集 {dataset} 没有已完成的训练运行",
            hint="请等待训练结束或检查 runs/<dataset>/train 下的运行状态",
        )
    candidates.sort(key=lambda item: (item[0], item[1]))
    return candidates[-1][2]


def _export_onnx(weights: Path, *, input_size: int, opset: int = 17) -> Path:
    """把 PyTorch 权重导出为同目录同名的 ONNX 文件并返回路径。"""
    try:
        from ultralytics import YOLO
    except ImportError as exc:  # pragma: no cover - 依赖缺失才触发
        raise BrailleInputError(
            "导出 ONNX 需要 Ultralytics，但当前环境没有安装", hint="请执行 uv sync 安装依赖"
        ) from exc
    exported = YOLO(str(weights)).export(
        format="onnx",
        imgsz=int(input_size),
        opset=int(opset),
        simplify=False,
        dynamic=False,
        device="cpu",
        verbose=False,
    )
    path = Path(exported) if exported else weights.with_suffix(".onnx")
    if not path.is_file() or path.stat().st_size == 0:
        raise BrailleInputError(
            f"ONNX 导出没有产生有效文件：{path}", hint="请检查 Ultralytics 导出日志与磁盘空间"
        )
    return path


def archive_dot_model(
    *,
    dataset: str = dot_runtime.MODEL_DATASET,
    model: str = dot_runtime.MODEL_NAME,
    run_id: str | None = None,
    val_report: str | Path | None = None,
    test_report: str | Path | None = None,
    traditional_val: str | Path | None = None,
    traditional_test: str | Path | None = None,
    layout_val: str | Path | None = None,
    layout_test: str | Path | None = None,
    input_size: int = 1280,
    notes: str = "",
    skip_onnx: bool = False,
) -> dict[str, Any]:
    """归档凸点模型：从已完成训练运行取 best.pt，导出 ONNX 并写模型卡。

    Args:
        dataset: 数据集名，默认 ``dsbi_dots``。
        model: 归档模型名，默认 ``braille-dots``。
        run_id: 训练运行编号；为空时自动选验证集 mAP50 最高的已完成运行。
        val_report: 验证集评估 JSON 路径；可省略。
        test_report: 测试集评估 JSON 路径；可省略。
        traditional_val: 传统图像处理在验证集的评估 JSON 路径；可省略。
        traditional_test: 传统图像处理在测试集的评估 JSON 路径；可省略。
        layout_val: 双 YOLO 版面生产链路在验证集上的评估 JSON 路径；可省略。
        layout_test: 双 YOLO 版面生产链路在测试集上的评估 JSON 路径；可省略。
        input_size: 导出与推理输入边长，默认 1280。
        notes: 写入模型卡的说明文字。
        skip_onnx: 仅测试归档流程时跳过 ONNX 导出。

    Returns:
        写入 ``model.json`` 的模型卡字典。
    """
    if dataset != dot_runtime.MODEL_DATASET or model != dot_runtime.MODEL_NAME:
        raise BrailleInputError(
            f"当前 Web 只读取 {dot_runtime.MODEL_DATASET}/{dot_runtime.MODEL_NAME} 模型档案",
            hint="请使用默认的 dsbi_dots / braille-dots 归档位置",
        )
    run_path = find_training_run(dataset, run_id)
    weights = run_path / "yolo" / "weights" / "best.pt"
    run_meta: dict[str, Any] = {}
    metrics: dict[str, Any] = {}
    config: dict[str, Any] = {}
    with suppress(Exception):
        run_meta = read_json(run_path / "run.json")
    with suppress(Exception):
        metrics = read_json(run_path / "metrics.json")
    config_path = run_path / "config.yaml"
    if config_path.is_file():
        with suppress(Exception):
            config = read_yaml(config_path)
    args_path = run_path / "yolo" / "args.yaml"
    if not config and args_path.is_file():
        with suppress(Exception):
            config = read_yaml(args_path)
    training_summary = metrics if metrics else run_meta.get("summary", {})
    best_row = _best_results_row(run_path)
    if not training_summary and best_row is not None:
        result_rows = read_csv(run_path / "yolo" / "results.csv")
        completed = len(result_rows)
        try:
            best_epoch: int | None = int(float(best_row.get("epoch", "0") or 0))
        except ValueError:
            best_epoch = None
        training_summary = {
            "epochs_completed": completed,
            "best_epoch": best_epoch,
            "precision": float(best_row.get("metrics/precision(B)", 0.0) or 0.0),
            "recall": float(best_row.get("metrics/recall(B)", 0.0) or 0.0),
            "mAP50": float(best_row.get("metrics/mAP50(B)", 0.0) or 0.0),
            "mAP50_95": float(best_row.get("metrics/mAP50-95(B)", 0.0) or 0.0),
            "total_time_s": float(result_rows[-1].get("time", 0.0) or 0.0),
        }
    val_raw = _load_optional_report(val_report)
    test_raw = _load_optional_report(test_report)
    trad_val_raw = _load_optional_report(traditional_val)
    trad_test_raw = _load_optional_report(traditional_test)
    layout_val_raw = _load_optional_report(layout_val)
    layout_test_raw = _load_optional_report(layout_test)
    val_metrics = _extract_metrics(val_raw) if val_raw is not None else {}
    test_metrics = _extract_metrics(test_raw) if test_raw is not None else {}
    trad_val = _extract_metrics(trad_val_raw) if trad_val_raw is not None else {}
    trad_test = _extract_metrics(trad_test_raw) if trad_test_raw is not None else {}
    layout_val_metrics = _extract_metrics(layout_val_raw) if layout_val_raw is not None else {}
    layout_test_metrics = _extract_metrics(layout_test_raw) if layout_test_raw is not None else {}
    threshold = 0.25
    target = dot_runtime.model_dir()
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{model}.staging-", dir=str(target.parent)))
    try:
        shutil.copy2(weights, staging / "model.pt")
        for name in MODEL_ARTIFACTS:
            source = run_path / "yolo" / name
            if source.is_file():
                link_or_copy(source, staging / name)
        onnx_info: dict[str, Any] = {"path": "model.onnx", "ready": False}
        if not skip_onnx:
            exported = _export_onnx(staging / "model.pt", input_size=input_size)
            onnx_target = staging / "model.onnx"
            if exported.resolve() != onnx_target.resolve():
                if exported.exists():
                    exported.replace(onnx_target)
                elif exported.with_suffix(".onnx").is_file():
                    exported.with_suffix(".onnx").replace(onnx_target)
            if not onnx_target.is_file():
                raise BrailleInputError("ONNX 导出完成但找不到 model.onnx", hint="请检查导出日志")
            onnx_info = {
                "path": "model.onnx",
                "ready": True,
                "bytes": onnx_target.stat().st_size,
                "input_size": int(input_size),
                "opset": 17,
            }
        summary_val = (
            training_summary.get("val") if isinstance(training_summary.get("val"), dict) else {}
        )

        def _summary_number(*keys: str) -> Any:
            """按多个候选键从训练摘要中取值（兼容旧版/新版 metrics.json）。"""
            for key in keys:
                value = training_summary.get(key)
                if value is not None:
                    return value
            return None

        training_info: dict[str, Any] = {
            "run_id": run_path.name,
            "run_ref": f"{dataset}/train/{run_path.name}",
            "config_name": config.get("name"),
            "config": config,
            "epochs_requested": config.get("epochs"),
            "epochs_completed": _summary_number("epochs_completed", "epochs"),
            "best_epoch": _summary_number("best_epoch"),
            "stopped_early": _summary_number("stopped_early"),
            "precision": _summary_number("precision") or summary_val.get("metrics/precision(B)"),
            "recall": _summary_number("recall") or summary_val.get("metrics/recall(B)"),
            "val_map50": _summary_number("mAP50")
            or summary_val.get("mAP50")
            or summary_val.get("metrics/mAP50(B)"),
            "val_map50_95": _summary_number("mAP50_95")
            or summary_val.get("mAP50_95")
            or summary_val.get("metrics/mAP50-95(B)"),
            "total_time_s": _summary_number("total_time_s"),
            "vram_peak_mb": _summary_number("vram_peak_mb"),
        }
        traditional = {"val": trad_val, "test": trad_test}
        metrics_section = {
            "threshold": {
                "val_conf_threshold": threshold,
                "conf_threshold": threshold,
                "note": "系统默认凸点确认阈值 0.25；训练 mAP 使用 Ultralytics 验证默认口径，不能与推理阈值直接混用。",
            },
            "val": val_metrics,
            "test": test_metrics,
            "traditional": traditional,
            "layout": {
                "val": layout_val_metrics,
                "test": layout_test_metrics,
            },
        }
        card: dict[str, Any] = {
            "schema": "odp.braille.model_card.v1",
            "dataset": dataset,
            "model": model,
            "task": "single-class braille dot detection",
            "model_name": "YOLO 凸点检测模型",
            "classes": ["dot"],
            "num_classes": 1,
            "input_size": int(input_size),
            "created_at": _now(),
            "source_run": f"{dataset}/train/{run_path.name}",
            "source_run_id": run_path.name,
            "weights": {"path": "model.pt", "bytes": (staging / "model.pt").stat().st_size},
            "onnx": onnx_info,
            "training": training_info,
            "val": val_metrics,
            "val_variants": _variant_metrics(val_raw),
            "test": test_metrics,
            "test_variants": _variant_metrics(test_raw),
            "traditional": traditional,
            "layout": {
                "val": layout_val_metrics,
                "test": layout_test_metrics,
            },
            "traditional_variants": {
                "val": _variant_metrics(trad_val_raw),
                "test": _variant_metrics(trad_test_raw),
            },
            "matching": (test_raw or val_raw or {}).get("matching", {})
            if isinstance(test_raw or val_raw, dict)
            else {},
            "metrics": metrics_section,
            "files": [],
            "notes": notes,
        }
        card["weights"]["sha256"] = _sha256(staging / "model.pt")
        artifacts = sorted(
            {
                *(
                    path.relative_to(staging).as_posix()
                    for path in staging.rglob("*")
                    if path.is_file()
                ),
                "model.json",
            }
        )
        card["files"] = artifacts
        write_json(staging / "model.json", card)
        replace_dir(staging, target)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    dot_runtime.clear_detector_cache()
    return card
