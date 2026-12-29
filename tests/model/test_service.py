"""模型对比、归档、别名与测试回写服务测试（不加载真实 YOLO 权重）。"""

from pathlib import Path
from types import SimpleNamespace

import pytest

from odplatform.common.fileio import read_json, write_json
from odplatform.model.config import ModelConfig, ModelGates
from odplatform.model.errors import ModelError
from odplatform.model.service import (
    build_model,
    compare_runs,
    resolve_model_ref,
    update_model_with_eval,
)
from odplatform.model.store import read_model_card, sha256_file


def _write_run(
    workspace: Path,
    run_id: str,
    *,
    map50: float,
    map50_95: float,
    recall: float,
    mlflow: dict | None = None,
):
    folder = workspace / "runs" / "dsbi" / "train" / run_id
    weights = folder / "yolo" / "weights"
    weights.mkdir(parents=True, exist_ok=True)
    (weights / "best.pt").write_bytes(f"fake-weights-{run_id}".encode())
    (folder / "yolo" / "results.png").write_bytes(b"fake-png")
    payload = {
        "val": {
            "metrics/mAP50(B)": map50,
            "metrics/mAP50-95(B)": map50_95,
            "metrics/precision(B)": 0.46,
            "metrics/recall(B)": recall,
            "fitness": map50_95,
        },
        "config": {
            "name": f"cfg-{run_id}",
            "imgsz": 1024,
            "batch": 8,
            "epochs": 300,
            "max_det": 1000,
            "device": "0",
        },
        "train": {
            "epochs_requested": 300,
            "epochs_completed": 300,
            "best_epoch": 100,
            "stopped_early": False,
            "vram_peak_mb": 4000.0,
            "total_time_s": 600.0,
        },
    }
    if mlflow is not None:
        payload["mlflow"] = mlflow
    write_json(folder / "metrics.json", payload)
    return folder


def _config(*, ensure_ok: bool = True, min_map50: float = 0.45) -> ModelConfig:
    return ModelConfig(
        dataset="dsbi",
        model="braille-yolo",
        source_run=None,
        ensure_ok=ensure_ok,
        gates=ModelGates(min_map50=min_map50, min_map50_95=0.30, min_recall=0.70),
        aliases={"production": "braille-yolo", "latest": "braille-yolo"},
    )


def _threshold() -> dict:
    return {
        "criterion": "验证集 F1 最高",
        "iou": 0.5,
        "selected": 0.40,
        "fallback": False,
        "selected_metrics": {
            "precision": 0.80,
            "recall": 0.70,
            "f1": 0.74,
            "localization_recall": 0.90,
            "tp": 10,
            "fp": 2,
            "fn": 3,
        },
        "candidates": [],
    }


def _patch_eval_deps(monkeypatch):
    monkeypatch.setattr(
        "odplatform.eval.predict.load_split_data",
        lambda dataset, part: SimpleNamespace(classes=("b01", "b02")),
    )
    monkeypatch.setattr(
        "odplatform.eval.predict.select_confidence_threshold",
        lambda *args, **kwargs: _threshold(),
    )

    def fake_export(path: Path, *, imgsz: int, opset: int = 17):
        (path.parent / "model.onnx").write_bytes(b"fake-onnx")
        return {"path": "model.onnx", "bytes": 9, "opset": opset}

    monkeypatch.setattr("odplatform.model.service._export_onnx", fake_export)


def test_compare_runs_writes_report_and_chooses_best(workspace: Path):
    _write_run(workspace, "run-low", map50=0.40, map50_95=0.25, recall=0.60)
    _write_run(workspace, "run-high", map50=0.50, map50_95=0.36, recall=0.85)
    comparison = compare_runs(_config())
    assert comparison["selection"]["chosen_run_id"] == "run-high"
    assert comparison["selection"]["gate_ok"] is True
    assert next(row["run_id"] for row in comparison["rows"]) == "run-high"
    md = (workspace / "models" / "dsbi" / "comparison.md").read_text(encoding="utf-8")
    assert "run-high" in md and "mAP50-95" in md
    json_data = read_json(workspace / "models" / "dsbi" / "comparison.json")
    assert json_data["selection"]["chosen_run_id"] == "run-high"


def test_compare_and_card_reference_mlflow_run(workspace: Path, monkeypatch):
    mlflow = {
        "status": "tracked",
        "run_id": "abc123def456",
        "tracking_uri": "http://127.0.0.1:5000",
        "experiment": "braille-detection",
    }
    _write_run(
        workspace,
        "run-high",
        map50=0.50,
        map50_95=0.36,
        recall=0.85,
        mlflow=mlflow,
    )
    _patch_eval_deps(monkeypatch)
    comparison = compare_runs(_config())
    assert comparison["rows"][0]["mlflow_run_id"] == "abc123def456"
    assert comparison["rows"][0]["mlflow_tracking_uri"] == "http://127.0.0.1:5000"
    assert comparison["selection"]["ranked"][0]["mlflow_run_id"] == "abc123def456"
    comparison_md = (workspace / "models" / "dsbi" / "comparison.md").read_text(encoding="utf-8")
    assert "abc123def456" in comparison_md

    card = build_model(_config())
    assert card["source_mlflow"] == {
        "run_id": "abc123def456",
        "tracking_uri": "http://127.0.0.1:5000",
        "experiment": "braille-detection",
    }
    model_md = (workspace / "models" / "dsbi" / "braille-yolo" / "README.md").read_text(
        encoding="utf-8"
    )
    assert "abc123def456" in model_md


def test_compare_without_eligible_still_writes_report(workspace: Path):
    _write_run(workspace, "run-low", map50=0.40, map50_95=0.25, recall=0.60)
    comparison = compare_runs(_config())
    assert comparison["selection"]["chosen_run_id"] is None
    assert comparison["selection"]["best_candidate_run_id"] == "run-low"
    assert comparison["selection"]["gate_ok"] is False
    assert (workspace / "models" / "dsbi" / "comparison.md").is_file()


def test_build_model_archives_and_registers_alias(workspace: Path, monkeypatch):
    _write_run(workspace, "run-good", map50=0.46, map50_95=0.33, recall=0.82)
    _patch_eval_deps(monkeypatch)
    card = build_model(_config())
    target = workspace / "models" / "dsbi" / "braille-yolo"
    assert card["source_run"] == "run-good"
    assert card["model_dir"] == "models/dsbi/braille-yolo"
    assert card["threshold"]["selected"] == 0.40
    for name in ("model.pt", "model.onnx", "model.json", "README.md", "threshold.json"):
        assert (target / name).is_file(), name
    assert (target / "results.png").is_file()
    stored = read_model_card("dsbi", "braille-yolo")
    assert stored["source_run"] == "run-good"
    assert stored["test"] is None
    assert stored["files"]["model.pt"]["sha256"]
    aliases = read_json(workspace / "models" / "dsbi" / "aliases.json")
    assert aliases["production"]["model"] == "braille-yolo"
    assert aliases["latest"]["model"] == "braille-yolo"
    assert (target / "README.md").read_text(encoding="utf-8").find("run-good") >= 0


def test_build_refuses_gate_failure(workspace: Path, monkeypatch):
    _write_run(workspace, "run-weak", map50=0.40, map50_95=0.25, recall=0.60)
    _patch_eval_deps(monkeypatch)
    with pytest.raises(ModelError, match="没有满足门槛"):
        build_model(_config())
    assert not (workspace / "models" / "dsbi" / "braille-yolo").exists()


def test_build_preserves_test_when_same_model_rebuilt(workspace: Path, monkeypatch):
    _write_run(workspace, "run-good", map50=0.46, map50_95=0.33, recall=0.82)
    _patch_eval_deps(monkeypatch)
    build_model(_config())
    record = {
        "run_id": "eval-old",
        "part": "test",
        "threshold": 0.40,
        "iou_threshold": 0.5,
        "evaluated_at": "2026-12-29T18:00:00+08:00",
        "metrics": {"mAP50": 0.41, "mAP50_95": 0.29},
        "overall": {"images": 1, "gt": 1, "pred": 1, "tp": 1, "fp": 0, "fn": 0},
    }
    update_model_with_eval(
        "dsbi",
        "braille-yolo",
        test_record=record,
        report_markdown="# 测试报告\n",
        report_json={"overall": record["overall"]},
    )
    build_model(_config())
    card = read_model_card("dsbi", "braille-yolo")
    assert card["test"]["run_id"] == "eval-old"
    assert (workspace / "models" / "dsbi" / "braille-yolo" / "test_report.md").is_file()


def test_update_model_with_eval_writes_report(workspace: Path, monkeypatch):
    _write_run(workspace, "run-good", map50=0.46, map50_95=0.33, recall=0.82)
    _patch_eval_deps(monkeypatch)
    build_model(_config())
    record = {
        "run_id": "eval-1",
        "part": "test",
        "threshold": 0.40,
        "iou_threshold": 0.5,
        "evaluated_at": "2026-12-29T18:00:00+08:00",
        "metrics": {"mAP50": 0.41, "mAP50_95": 0.29},
        "overall": {"images": 1, "gt": 1, "pred": 1, "tp": 1, "fp": 0, "fn": 0},
    }
    card = update_model_with_eval(
        "dsbi",
        "braille-yolo",
        test_record=record,
        report_markdown="# 测试报告\n\nmAP50=0.41\n",
        report_json={"overall": record["overall"]},
    )
    assert card["test"]["run_id"] == "eval-1"
    target = workspace / "models" / "dsbi" / "braille-yolo"
    assert (target / "test_report.md").is_file()
    assert read_json(target / "test_report.json")["overall"]["tp"] == 1
    readme = (target / "README.md").read_text(encoding="utf-8")
    assert "eval-1" in readme
    # 测试报告也要进入模型卡的文件校验表，且 model.json 里 README 的摘要与最终文件一致
    assert "test_report.md" in readme
    assert "test_report.json" in readme
    stored = read_model_card("dsbi", "braille-yolo")
    assert "test_report.json" in stored["files"]
    assert stored["files"]["README.md"]["sha256"] == sha256_file(target / "README.md")
    # 原子替换后旧文件和别名表仍可用
    assert (
        read_json(workspace / "models" / "dsbi" / "aliases.json")["production"]["model"]
        == "braille-yolo"
    )


def test_resolve_model_ref_by_alias_name_and_run(workspace: Path, monkeypatch):
    _write_run(workspace, "run-good", map50=0.48, map50_95=0.35, recall=0.82)
    _write_run(workspace, "run-other", map50=0.47, map50_95=0.34, recall=0.83)
    _patch_eval_deps(monkeypatch)
    config = _config()
    build_model(config)
    for ref in ("production", "braille-yolo", "run-good"):
        resolved = resolve_model_ref("dsbi", ref, config)
        assert resolved["kind"] == "model"
        assert resolved["name"] == "braille-yolo"
    resolved_run = resolve_model_ref("dsbi", "run-other", config)
    assert resolved_run["kind"] == "run"
    assert resolved_run["run"].run_id == "run-other"
    with pytest.raises(ModelError, match="找不到模型或训练运行"):
        resolve_model_ref("dsbi", "unknown-model", config)
