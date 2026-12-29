"""模型档案的存储与选优：读取训练运行指标、按门槛挑最佳运行、定位档案目录。"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from odplatform.common.fileio import read_json
from odplatform.common.naming import check_name
from odplatform.common.paths import area_dir, runs_dir
from odplatform.model.config import ModelConfig
from odplatform.model.errors import ModelError

SELECTION_RULE = (
    "按验证集指标从高到低选优：mAP50-95 → mAP50 → recall → precision；"
    "只使用验证集，不使用测试集挑模型"
)


@dataclass(frozen=True)
class TrainRun:
    """一个带完整指标的训练运行。"""

    run_id: str
    path: Path
    config_name: str
    config: dict[str, Any]
    val: dict[str, float]
    train: dict[str, Any]
    metrics: dict[str, Any]

    @property
    def weights_path(self) -> Path:
        """训练运行里的最佳权重路径。"""
        return self.path / "yolo" / "weights" / "best.pt"

    @property
    def mlflow_run_id(self) -> str | None:
        """训练运行时写入的 MLflow run_id；未记录或记录失败时为 None。

        当前追踪服务成功时写入 ``status="tracked"``；历史回填数据使用
        ``status="ok"``，两种都视为已关联。
        """
        tracking = self.metrics.get("mlflow")
        if isinstance(tracking, dict) and tracking.get("status") in {"tracked", "ok"}:
            value = tracking.get("run_id")
            return str(value) if value else None
        return None


def sha256_file(path: Path) -> str:
    """计算文件 SHA-256。"""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _extract_val(metrics: dict[str, Any]) -> dict[str, float] | None:
    raw = metrics.get("val")
    if not isinstance(raw, dict):
        return None
    mapping = {
        "mAP50": ("metrics/mAP50(B)", "mAP50"),
        "mAP50_95": ("metrics/mAP50-95(B)", "mAP50_95"),
        "precision": ("metrics/precision(B)", "precision"),
        "recall": ("metrics/recall(B)", "recall"),
    }
    values: dict[str, float] = {}
    for name, keys in mapping.items():
        found = None
        for key in keys:
            if key in raw and (number := _float(raw[key])) is not None:
                found = number
                break
        if found is None:
            return None
        values[name] = found
    fitness = _float(raw.get("fitness"))
    values["fitness"] = (
        fitness if fitness is not None else 0.1 * values["mAP50"] + 0.9 * values["mAP50_95"]
    )
    return values


def scan_train_runs(dataset: str) -> tuple[list[TrainRun], list[dict[str, str]]]:
    """扫描一个数据集下的全部训练运行。

    Returns:
        ``(runs, skipped)``：runs 按选优规则从好到差排序；skipped 列出还没有完整
        指标的训练目录（例如仍在训练或中途失败）。
    """
    dataset = check_name(dataset, "数据集名")
    root = runs_dir() / dataset / "train"
    if not root.is_dir():
        return [], []
    runs: list[TrainRun] = []
    skipped: list[dict[str, str]] = []
    for folder in sorted(path for path in root.iterdir() if path.is_dir()):
        run_id = folder.name
        metrics_path = folder / "metrics.json"
        if not metrics_path.is_file():
            skipped.append(
                {"run_id": run_id, "reason": "缺少 metrics.json（可能仍在训练或已失败）"}
            )
            continue
        try:
            metrics = read_json(metrics_path)
        except Exception as exc:
            skipped.append({"run_id": run_id, "reason": f"metrics.json 无法读取：{exc}"})
            continue
        val = _extract_val(metrics) if isinstance(metrics, dict) else None
        config = metrics.get("config") if isinstance(metrics, dict) else None
        if val is None or not isinstance(config, dict):
            skipped.append({"run_id": run_id, "reason": "metrics.json 缺少验证集指标或配置"})
            continue
        runs.append(
            TrainRun(
                run_id=run_id,
                path=folder,
                config_name=str(config.get("name", "")),
                config=config,
                val=val,
                train=metrics.get("train", {}) if isinstance(metrics.get("train"), dict) else {},
                metrics=metrics,
            )
        )
    runs.sort(
        key=lambda run: (
            run.val["mAP50_95"],
            run.val["mAP50"],
            run.val["recall"],
            run.val["precision"],
        ),
        reverse=True,
    )
    return runs, skipped


def gate_checks(run: TrainRun, config: ModelConfig) -> list[dict[str, Any]]:
    """逐项检查验证集门槛，返回每项的名称、实际值、要求与是否通过。"""
    checks = [
        {
            "name": "min_map50",
            "metric": "mAP50",
            "value": run.val["mAP50"],
            "minimum": config.gates.min_map50,
            "passed": run.val["mAP50"] >= config.gates.min_map50,
        },
        {
            "name": "min_map50_95",
            "metric": "mAP50-95",
            "value": run.val["mAP50_95"],
            "minimum": config.gates.min_map50_95,
            "passed": run.val["mAP50_95"] >= config.gates.min_map50_95,
        },
        {
            "name": "min_recall",
            "metric": "recall",
            "value": run.val["recall"],
            "minimum": config.gates.min_recall,
            "passed": run.val["recall"] >= config.gates.min_recall,
        },
    ]
    return checks


def _failed_gate_text(checks: list[dict[str, Any]]) -> str:
    return "；".join(
        f"{item['metric']}={item['value']:.4f} < {item['minimum']:.4f}"
        for item in checks
        if not item["passed"]
    )


def select_source_run(config: ModelConfig) -> tuple[TrainRun, dict[str, Any]]:
    """按配置选出来源训练运行，并给出完整的选择依据（含门槛逐项检查）。"""
    runs, skipped = scan_train_runs(config.dataset)
    if not runs:
        raise ModelError(
            f"数据集 {config.dataset} 没有带完整指标的训练运行",
            hint="请先执行 odp train run --config configs/datasets/<dataset>/train-*.yaml，并等训练完成",
        )
    by_id = {run.run_id: run for run in runs}
    if config.source_run is not None:
        chosen = by_id.get(config.source_run)
        if chosen is None:
            available = "、".join(run.run_id for run in runs[:8])
            raise ModelError(
                f"模型配置指定的 source_run={config.source_run} 不存在或缺少 metrics.json",
                hint=f"可用训练运行（按验证集从好到差）：{available}",
            )
    else:
        checks_by_id = {run.run_id: gate_checks(run, config) for run in runs}
        eligible = [run for run in runs if all(item["passed"] for item in checks_by_id[run.run_id])]
        if eligible:
            chosen = eligible[0]
        else:
            best = runs[0]
            failed = _failed_gate_text(checks_by_id[best.run_id])
            if config.ensure_ok:
                raise ModelError(
                    f"数据集 {config.dataset} 没有满足门槛的训练运行；最好的 {best.run_id}（{best.config_name}）未通过：{failed}",
                    hint=(
                        "请先改进训练/增加数据，或按实际情况调整 configs/models.yaml 的 gates；"
                        "也可以显式设置 source_run 并设置 ensure_ok: false（模型卡会标记 gate_ok=false）"
                    ),
                )
            chosen = best
    checks = gate_checks(chosen, config)
    gate_ok = all(item["passed"] for item in checks)
    if not gate_ok and config.ensure_ok:
        raise ModelError(
            f"训练运行 {chosen.run_id}（{chosen.config_name}）未通过模型门槛：{_failed_gate_text(checks)}",
            hint="请换用更好的运行，或按实际情况调整 configs/models.yaml 的 gates",
        )
    selection = {
        "rule": SELECTION_RULE,
        "requested_source_run": config.source_run,
        "chosen_run_id": chosen.run_id,
        "chosen_config_name": chosen.config_name,
        "gate_ok": gate_ok,
        "gates": {
            "min_map50": config.gates.min_map50,
            "min_map50_95": config.gates.min_map50_95,
            "min_recall": config.gates.min_recall,
        },
        "checks": checks,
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
    return chosen, selection


def model_dir(dataset: str, model: str) -> Path:
    """模型档案目录：``models/<数据集>/<模型名>/``（交付产物，不可清理）。"""
    dataset = check_name(dataset, "数据集名")
    model = check_name(model, "模型名")
    return area_dir("models") / dataset / model


def file_facts(path: Path) -> dict[str, Any]:
    """文件的 SHA-256 与字节数。"""
    return {"sha256": sha256_file(path), "bytes": path.stat().st_size}


def manifest_files(root: Path, *, exclude: set[str] | None = None) -> dict[str, dict[str, Any]]:
    """列出目录内所有文件（相对 POSIX 路径）及其 SHA-256、字节数。"""
    excluded = exclude or set()
    result: dict[str, dict[str, Any]] = {}
    if not root.is_dir():
        return result
    for path in sorted(item for item in root.rglob("*") if item.is_file()):
        relative = path.relative_to(root).as_posix()
        if relative in excluded:
            continue
        result[relative] = file_facts(path)
    return result


def read_model_card(dataset: str, model: str) -> dict[str, Any]:
    """读取已归档模型的 model.json。"""
    target = model_dir(dataset, model) / "model.json"
    if not target.is_file():
        raise ModelError(
            f"模型 {model}（数据集 {dataset}）还没有归档",
            hint="请先执行 odp model build --config configs/models.yaml",
        )
    card = read_json(target)
    if not isinstance(card, dict):
        raise ModelError(f"模型卡 {target} 不是合法对象", hint="请重新执行 odp model build 生成")
    return card
