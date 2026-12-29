"""模型档案服务：训练对比、选优、归档、ONNX 导出、别名与测试结果回写。"""

from __future__ import annotations

import logging
import shutil
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

from odplatform.common.fileio import (
    atomic_write_text,
    link_or_copy,
    read_json,
    replace_dir,
    write_json,
)
from odplatform.common.paths import area_dir
from odplatform.model.card import render_comparison_markdown, render_model_markdown
from odplatform.model.config import ModelConfig
from odplatform.model.errors import ModelError
from odplatform.model.store import (
    SELECTION_RULE,
    TrainRun,
    gate_checks,
    manifest_files,
    model_dir,
    read_model_card,
    scan_train_runs,
    select_source_run,
    sha256_file,
)

logger = logging.getLogger(__name__)

MODEL_ARTIFACTS = (
    "BoxPR_curve.png",
    "BoxF1_curve.png",
    "confusion_matrix.png",
    "confusion_matrix_normalized.png",
    "results.png",
    "results.csv",
)


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _export_onnx(weights_path: Path, *, imgsz: int, opset: int = 17) -> dict[str, Any]:
    """用 Ultralytics 把 ``weights_path`` 导出为同目录的 ``.onnx``，返回模型信息。"""
    try:
        from ultralytics import YOLO
    except ImportError as exc:  # pragma: no cover - 依赖缺失才触发
        raise ModelError(
            "导出 ONNX 需要 Ultralytics，但当前环境没有安装", hint="请执行 uv sync 安装依赖"
        ) from exc
    try:
        exported = YOLO(str(weights_path)).export(
            format="onnx",
            imgsz=int(imgsz),
            opset=int(opset),
            simplify=False,
            dynamic=False,
            device="0",
            verbose=False,
        )
    except Exception as exc:
        raise ModelError(
            f"ONNX 导出失败：{exc}",
            hint="请确认 ultralytics/onnx 依赖已安装，并且显存足够；可先用较小 imgsz 重试",
        ) from exc
    path = Path(exported) if exported else weights_path.with_suffix(".onnx")
    if not path.is_file() or path.stat().st_size == 0:
        raise ModelError(
            f"ONNX 导出没有产生有效文件：{path}", hint="请检查 Ultralytics 导出的日志与磁盘空间"
        )
    info: dict[str, Any] = {"path": path.name, "bytes": path.stat().st_size}
    try:
        import onnx

        onnx_model = onnx.load(str(path))
        inputs = onnx_model.graph.input
        outputs = onnx_model.graph.output
        if inputs:
            shape = inputs[0].type.tensor_type.shape
            dims = [dim.dim_value or dim.dim_param or "?" for dim in shape.dim]
            info["input"] = f"{inputs[0].name} {dims}"
        if outputs:
            shape = outputs[0].type.tensor_type.shape
            dims = [dim.dim_value or dim.dim_param or "?" for dim in shape.dim]
            info["output"] = f"{outputs[0].name} {dims}"
        info["opset"] = int(opset)
    except Exception as exc:
        logger.debug("读取 ONNX 图形信息失败：%s", exc)
    return info


def _write_aliases(dataset: str, config: ModelConfig, run_id: str) -> None:
    """把配置里的别名写入 ``models/<dataset>/aliases.json``（保留其他模型的别名）。"""
    path = area_dir("models") / dataset / "aliases.json"
    existing: dict[str, Any] = {}
    if path.is_file():
        try:
            loaded = read_json(path)
            if isinstance(loaded, dict):
                existing = loaded
        except Exception:
            existing = {}
    for alias, target in config.aliases.items():
        existing[alias] = {
            "model": target,
            "model_dir": f"models/{dataset}/{target}",
            "source_run": run_id if target == config.model else None,
        }
    write_json(path, existing)


def compare_runs(config: ModelConfig) -> dict[str, Any]:
    """汇总训练对比表与选优依据，写入 ``models/<dataset>/comparison.{json,md}``。"""
    runs, skipped = scan_train_runs(config.dataset)
    if not runs:
        raise ModelError(
            f"数据集 {config.dataset} 没有可比较的训练运行",
            hint="请先完成至少一次训练",
        )
    rows: list[dict[str, Any]] = []
    for run in runs:
        cfg = run.config
        checks = gate_checks(run, config)
        tracking = run.metrics.get("mlflow") if isinstance(run.metrics.get("mlflow"), dict) else {}
        mlflow_run_id = run.mlflow_run_id
        rows.append(
            {
                "run_id": run.run_id,
                "mlflow_run_id": mlflow_run_id,
                "mlflow_tracking_uri": tracking.get("tracking_uri") if mlflow_run_id else None,
                "config_name": run.config_name,
                "imgsz": cfg.get("imgsz"),
                "batch": cfg.get("batch"),
                "lr0": cfg.get("lr0"),
                "nbs": cfg.get("nbs"),
                "mosaic": (cfg.get("augment") or {}).get("mosaic"),
                "epochs_requested": run.train.get("epochs_requested", cfg.get("epochs")),
                "epochs_completed": run.train.get("epochs_completed"),
                "best_epoch": run.train.get("best_epoch"),
                "stopped_early": run.train.get("stopped_early"),
                "mAP50": run.val["mAP50"],
                "mAP50_95": run.val["mAP50_95"],
                "precision": run.val["precision"],
                "recall": run.val["recall"],
                "fitness": run.val["fitness"],
                "vram_peak_mb": run.train.get("vram_peak_mb"),
                "total_time_s": run.train.get("total_time_s"),
                "gate_ok": all(item["passed"] for item in checks),
            }
        )
    try:
        chosen, selection = select_source_run(config)
        chosen_run_id: str | None = chosen.run_id
    except ModelError as exc:
        best = runs[0]
        checks = gate_checks(best, config)
        chosen_run_id = None
        selection = {
            "rule": SELECTION_RULE,
            "requested_source_run": config.source_run,
            "chosen_run_id": None,
            "best_candidate_run_id": best.run_id,
            "chosen_config_name": None,
            "gate_ok": False,
            "gates": {
                "min_map50": config.gates.min_map50,
                "min_map50_95": config.gates.min_map50_95,
                "min_recall": config.gates.min_recall,
            },
            "checks": checks,
            "error": str(exc),
            "ranked": [
                {
                    "run_id": run.run_id,
                    "mlflow_run_id": run.mlflow_run_id,
                    "config_name": run.config_name,
                    "mAP50": run.val["mAP50"],
                    "mAP50_95": run.val["mAP50_95"],
                    "precision": run.val["precision"],
                    "recall": run.val["recall"],
                    "gate_ok": all(item["passed"] for item in gate_checks(run, config)),
                }
                for run in runs
            ],
            "skipped": skipped,
        }
    selection["ranked"] = [
        {
            "run_id": row["run_id"],
            "mlflow_run_id": row["mlflow_run_id"],
            "config_name": row["config_name"],
            "mAP50": row["mAP50"],
            "mAP50_95": row["mAP50_95"],
            "precision": row["precision"],
            "recall": row["recall"],
            "gate_ok": row["gate_ok"],
        }
        for row in rows
    ]
    comparison = {
        "dataset": config.dataset,
        "model": config.model,
        "generated_at": _now(),
        "selection_rule": SELECTION_RULE,
        "rows": rows,
        "selection": selection,
        "skipped": skipped,
    }
    target_dir = area_dir("models") / config.dataset
    target_dir.mkdir(parents=True, exist_ok=True)
    write_json(target_dir / "comparison.json", comparison)
    atomic_write_text(target_dir / "comparison.md", render_comparison_markdown(comparison))
    comparison["files"] = {
        "json": f"models/{config.dataset}/comparison.json",
        "markdown": f"models/{config.dataset}/comparison.md",
        "chosen_run_id": chosen_run_id,
    }
    return comparison


def _copy_artifacts(run: TrainRun, staging: Path) -> None:
    """把训练曲线与混淆矩阵等可读产物复制进模型档案。"""
    source_dir = run.path / "yolo"
    for name in MODEL_ARTIFACTS:
        source = source_dir / name
        if source.is_file():
            link_or_copy(source, staging / name)


def _stage_existing_test(
    staging: Path, existing_dir: Path, old_card: dict[str, Any] | None
) -> None:
    """若旧档案的测试结果仍对应当前模型与阈值，则原样带入，避免重复测试。"""
    if not old_card or not old_card.get("test"):
        return
    for name in ("test_report.json", "test_report.md"):
        source = existing_dir / name
        if source.is_file():
            link_or_copy(source, staging / name)


def build_model(config: ModelConfig) -> dict[str, Any]:
    """按配置选优并把最佳运行归档为 ``models/<dataset>/<model>/``。"""
    chosen, selection = select_source_run(config)
    if not chosen.weights_path.is_file():
        raise ModelError(
            f"训练运行 {chosen.run_id} 缺少最佳权重：{chosen.weights_path}",
            hint="请确认训练成功完成并产生 yolo/weights/best.pt",
        )
    # 延迟导入避免 model 模块在仅有 config/store 的场景下也被迫加载评估代码
    from odplatform.eval.predict import load_split_data, select_confidence_threshold

    val_split = load_split_data(config.dataset, "val")
    threshold = select_confidence_threshold(
        chosen.weights_path,
        val_split,
        imgsz=int(chosen.config.get("imgsz", 640)),
        batch=int(chosen.config.get("batch", 16)),
        max_det=int(chosen.config.get("max_det", 1000)),
        device=str(chosen.config.get("device", "0")),
    )
    target = model_dir(config.dataset, config.model)
    target.parent.mkdir(parents=True, exist_ok=True)
    existing_dir = target
    old_card: dict[str, Any] | None = None
    if existing_dir.is_dir():
        try:
            old = read_json(existing_dir / "model.json")
            if isinstance(old, dict):
                old_card = old
        except Exception:
            old_card = None
    preserve_test = (
        old_card is not None
        and old_card.get("source_run") == chosen.run_id
        and float((old_card.get("threshold") or {}).get("selected", -1))
        == float(threshold["selected"])
    )
    staging = Path(tempfile.mkdtemp(prefix=f".{config.model}.staging-", dir=str(target.parent)))
    try:
        link_or_copy(chosen.weights_path, staging / "model.pt")
        _copy_artifacts(chosen, staging)
        if preserve_test and old_card is not None and old_card.get("test"):
            _stage_existing_test(staging, existing_dir, old_card)
        onnx_info = _export_onnx(staging / "model.pt", imgsz=int(chosen.config.get("imgsz", 640)))
        if onnx_info.get("path") != "model.onnx":
            produced = staging / str(onnx_info["path"])
            if produced.is_file():
                produced.replace(staging / "model.onnx")
            onnx_info["path"] = "model.onnx"
        write_json(staging / "threshold.json", threshold)
        artifacts = manifest_files(staging, exclude={"model.json", "README.md"})
        source_mlflow = (
            chosen.metrics.get("mlflow") if isinstance(chosen.metrics.get("mlflow"), dict) else {}
        )
        card: dict[str, Any] = {
            "dataset": config.dataset,
            "model": config.model,
            "model_dir": f"models/{config.dataset}/{config.model}",
            "created_at": _now(),
            "source_run": chosen.run_id,
            "source_config": chosen.config_name,
            "source_mlflow": {
                "run_id": source_mlflow.get("run_id"),
                "tracking_uri": source_mlflow.get("tracking_uri"),
                "experiment": source_mlflow.get("experiment"),
            }
            if source_mlflow.get("status") in {"tracked", "ok"} and source_mlflow.get("run_id")
            else None,
            "num_classes": len(val_split.classes),
            "classes": list(val_split.classes),
            "train_config": chosen.config,
            "val": {
                "metrics": chosen.val,
                "source": f"runs/{config.dataset}/train/{chosen.run_id}/metrics.json",
            },
            "selection": selection,
            "threshold": threshold,
            "onnx": onnx_info,
            "test": (old_card or {}).get("test") if preserve_test else None,
            "aliases": dict(config.aliases),
            "files": artifacts,
        }
        atomic_write_text(staging / "README.md", render_model_markdown(card))
        card["files"] = manifest_files(staging, exclude={"model.json"})
        write_json(staging / "model.json", card)
        replace_dir(staging, target)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    _write_aliases(config.dataset, config, chosen.run_id)
    card["weights_sha256"] = sha256_file(target / "model.pt")
    return card


def update_model_with_eval(
    dataset: str,
    model: str,
    *,
    test_record: dict[str, Any],
    report_markdown: str,
    report_json: dict[str, Any],
) -> dict[str, Any]:
    """把测试集报告写回模型档案（原子替换整个目录），并更新模型卡与 README。"""
    target = model_dir(dataset, model)
    card = read_model_card(dataset, model)
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{model}.eval-", dir=str(target.parent)))
    try:
        for item in target.rglob("*"):
            if item.is_file():
                relative = item.relative_to(target)
                link_or_copy(item, staging / relative)
        atomic_write_text(staging / "test_report.md", report_markdown)
        write_json(staging / "test_report.json", report_json)
        card["test"] = {
            **test_record,
            "report_md": "test_report.md",
            "report_json": "test_report.json",
        }
        card["files"] = manifest_files(staging, exclude={"model.json", "README.md"})
        atomic_write_text(staging / "README.md", render_model_markdown(card))
        card["files"] = manifest_files(staging, exclude={"model.json"})
        write_json(staging / "model.json", card)
        replace_dir(staging, target)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return card


def resolve_model_ref(dataset: str, ref: str, config: ModelConfig | None) -> dict[str, Any]:
    """解析别名、模型名或训练 run_id。"""
    aliases = config.aliases if config is not None else {}
    target = aliases.get(ref, ref)
    candidate = model_dir(dataset, target)
    if (candidate / "model.json").is_file():
        card = read_model_card(dataset, target)
        return {
            "kind": "model",
            "name": target,
            "alias": ref if ref in aliases else None,
            "dir": candidate,
            "card": card,
        }
    runs, _ = scan_train_runs(dataset)
    for run in runs:
        if run.run_id == ref:
            # 如果已有档案来自该 run，优先使用档案（带阈值与模型卡）
            models_root = area_dir("models") / dataset
            if models_root.is_dir():
                for model_folder in sorted(path for path in models_root.iterdir() if path.is_dir()):
                    card_path = model_folder / "model.json"
                    if card_path.is_file():
                        try:
                            card = read_json(card_path)
                        except Exception:
                            continue
                        if isinstance(card, dict) and card.get("source_run") == ref:
                            return {
                                "kind": "model",
                                "name": model_folder.name,
                                "alias": None,
                                "dir": model_folder,
                                "card": card,
                            }
            return {"kind": "run", "run": run, "name": None, "alias": None, "dir": run.path}
    hint = (
        "可用别名：" + "、".join(sorted(aliases))
        if aliases
        else "请检查 configs/models.yaml 的 aliases"
    )
    hint += "；也可使用已归档模型名或训练 run_id"
    raise ModelError(f"找不到模型或训练运行：{ref}（数据集 {dataset}）", hint=hint)
