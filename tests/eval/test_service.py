"""测试集最终评估服务测试：只评估一次、回写模型卡且不加载真实 YOLO 权重。"""

from pathlib import Path
from types import SimpleNamespace

import pytest

from odplatform.common.fileio import read_json
from odplatform.eval.errors import EvalError
from odplatform.eval.service import evaluate_test
from odplatform.model.config import ModelConfig, ModelGates
from odplatform.model.service import build_model
from odplatform.model.store import read_model_card


def _config() -> ModelConfig:
    return ModelConfig(
        dataset="dsbi",
        model="braille-yolo",
        source_run=None,
        ensure_ok=True,
        gates=ModelGates(min_map50=0.45, min_map50_95=0.30, min_recall=0.70),
        aliases={"production": "braille-yolo", "latest": "braille-yolo"},
    )


def _write_train_run(workspace: Path, run_id: str) -> None:
    folder = workspace / "runs" / "dsbi" / "train" / run_id
    weights = folder / "yolo" / "weights"
    weights.mkdir(parents=True, exist_ok=True)
    (weights / "best.pt").write_bytes(f"fake-weights-{run_id}".encode())
    (folder / "yolo" / "results.png").write_bytes(b"fake-png")
    from odplatform.common.fileio import write_json

    write_json(
        folder / "metrics.json",
        {
            "val": {
                "metrics/mAP50(B)": 0.48,
                "metrics/mAP50-95(B)": 0.35,
                "metrics/precision(B)": 0.46,
                "metrics/recall(B)": 0.82,
                "fitness": 0.35,
            },
            "config": {
                "name": "cfg-braille",
                "imgsz": 1024,
                "batch": 8,
                "epochs": 300,
                "max_det": 1000,
                "device": "0",
            },
            "train": {
                "epochs_requested": 300,
                "epochs_completed": 300,
                "best_epoch": 294,
                "stopped_early": False,
            },
        },
    )


def _build_archive(workspace: Path, monkeypatch) -> ModelConfig:
    _write_train_run(workspace, "run-good")
    threshold = {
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
    monkeypatch.setattr(
        "odplatform.eval.predict.load_split_data",
        lambda dataset, part: SimpleNamespace(classes=("b01", "b02")),
    )
    monkeypatch.setattr(
        "odplatform.eval.predict.select_confidence_threshold",
        lambda *args, **kwargs: threshold,
    )

    def fake_export(path: Path, *, imgsz: int, opset: int = 17):
        (path.parent / "model.onnx").write_bytes(b"fake-onnx")
        return {"path": "model.onnx", "bytes": 9, "opset": opset}

    monkeypatch.setattr("odplatform.model.service._export_onnx", fake_export)
    cfg = _config()
    build_model(cfg)
    return cfg


def _fake_test_split(tmp_path: Path) -> SimpleNamespace:
    manifest_path = tmp_path / "manifest.jsonl"
    manifest_path.write_text(
        '{"id": "book/a.jpg", "objects": [{"cls": "b01", "box": [0, 0, 10, 10]}]}\n',
        encoding="utf-8",
    )
    data_yaml = tmp_path / "data.yaml"
    data_yaml.write_text("names:\n  0: b01\n  1: b02\n", encoding="utf-8")
    return SimpleNamespace(
        part="test",
        ids=("book/a.jpg", "other/b.jpg"),
        image_paths=(tmp_path / "a.jpg", tmp_path / "b.jpg"),
        classes=("b01", "b02"),
        manifest={
            "book/a.jpg": {
                "objects": [
                    {"cls": "b01", "box": [0, 0, 10, 10]},
                    {"cls": "b02", "box": [20, 20, 30, 30]},
                ]
            },
            "other/b.jpg": {"objects": []},
        },
        data_yaml=data_yaml,
        split_path=tmp_path / "split.json",
        manifest_path=manifest_path,
    )


def _fake_predictions():
    return [
        [
            {"cls": 0, "conf": 0.9, "box": (0.0, 0.0, 10.0, 10.0)},
            {"cls": 1, "conf": 0.8, "box": (50.0, 50.0, 60.0, 60.0)},
        ],
        [{"cls": 0, "conf": 0.7, "box": (5.0, 5.0, 6.0, 6.0)}],
    ]


def _patch_test_dependencies(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(
        "odplatform.eval.service.load_split_data", lambda dataset, part: _fake_test_split(tmp_path)
    )
    monkeypatch.setattr(
        "odplatform.eval.service.train_summary", lambda dataset: ({"book"}, {0: 10, 1: 5})
    )

    def fake_predict(weights, image_paths, **kwargs):
        return _fake_predictions()

    monkeypatch.setattr("odplatform.eval.service.predict_images", fake_predict)
    monkeypatch.setattr(
        "odplatform.eval.service._validate_on_test",
        lambda *args, **kwargs: (
            {"mAP50": 0.5, "mAP50_95": 0.3},
            {0: {"ap50": 0.6, "ap50_95": 0.4}},
        ),
    )


def test_evaluate_test_writes_report_updates_card_and_blocks_repeat(
    workspace: Path, tmp_path: Path, monkeypatch
):
    cfg = _build_archive(workspace, monkeypatch)
    _patch_test_dependencies(monkeypatch, tmp_path)

    result = evaluate_test(cfg, "production")
    run_id = result["run_id"]
    report = result["report"]
    overall = report["overall"]
    assert report["model"] == "braille-yolo"
    assert report["dataset"] == "dsbi"
    assert report["split"] == "test"
    assert report["train_run"] == "run-good"
    assert report["eval_run"] == run_id
    assert report["threshold"] == pytest.approx(0.40)
    assert overall["images"] == 2
    assert overall["gt"] == 2
    assert overall["pred"] == 3
    assert overall["tp"] == 1
    assert overall["fp"] == 2
    assert overall["fn"] == 1
    assert overall["precision"] == pytest.approx(1 / 3, abs=1e-6)
    assert overall["recall"] == 0.5
    assert overall["f1"] == pytest.approx(0.4, abs=1e-6)
    assert overall["localization_recall"] == 0.5
    assert overall["mAP50"] == 0.5
    assert overall["mAP50_95"] == 0.3
    assert report["per_class"][0]["ap50"] == pytest.approx(0.6)
    assert report["per_class"][1]["ap50"] is None

    eval_dir = workspace / "runs" / "dsbi" / "eval" / run_id
    assert (eval_dir / "report.json").is_file()
    assert (eval_dir / "report.md").is_file()
    assert (eval_dir / "predictions.jsonl").is_file()
    assert len((eval_dir / "predictions.jsonl").read_text(encoding="utf-8").splitlines()) == 2
    saved = read_json(eval_dir / "report.json")
    assert saved["overall"]["tp"] == 1

    card = read_model_card("dsbi", "braille-yolo")
    assert card["test"]["run_id"] == run_id
    assert card["test"]["metrics"]["mAP50"] == pytest.approx(0.5)
    assert card["test"]["overall"]["precision"] == pytest.approx(1 / 3, abs=1e-6)
    assert card["files"]["test_report.json"]["bytes"] > 0
    assert (workspace / "models" / "dsbi" / "braille-yolo" / "README.md").is_file()
    readme = (workspace / "models" / "dsbi" / "braille-yolo" / "README.md").read_text(
        encoding="utf-8"
    )
    assert "测试集" in readme and "0.5000" in readme

    # 测试集只评估一次：再次调用被拒绝，且不产生新的评估运行
    with pytest.raises(EvalError, match="只评估一次"):
        evaluate_test(cfg, "production")
    assert len([p for p in (workspace / "runs" / "dsbi" / "eval").iterdir() if p.is_dir()]) == 1


def test_evaluate_test_rejects_unarchived_run(workspace: Path, monkeypatch):
    _write_train_run(workspace, "run-good")
    with pytest.raises(EvalError, match="尚未归档"):
        evaluate_test(_config(), "run-good")
    eval_root = workspace / "runs" / "dsbi" / "eval"
    assert not eval_root.exists() or not any(eval_root.iterdir())


def test_evaluate_test_rejects_class_mismatch(workspace: Path, tmp_path: Path, monkeypatch):
    cfg = _build_archive(workspace, monkeypatch)
    split = _fake_test_split(tmp_path)
    split.classes = ("b01", "b02", "b03")
    monkeypatch.setattr("odplatform.eval.service.load_split_data", lambda dataset, part: split)
    with pytest.raises(EvalError, match="类别表"):
        evaluate_test(cfg, "production")
    assert not (workspace / "runs" / "dsbi" / "eval").exists() or not any(
        (workspace / "runs" / "dsbi" / "eval").iterdir()
    )


def test_evaluate_test_rejects_invalid_overrides(workspace: Path, monkeypatch):
    cfg = _build_archive(workspace, monkeypatch)
    with pytest.raises(EvalError, match="IoU"):
        evaluate_test(cfg, "production", iou_threshold=0)
    with pytest.raises(EvalError, match="IoU"):
        evaluate_test(cfg, "production", iou_threshold=1.5)
    with pytest.raises(EvalError, match="imgsz"):
        evaluate_test(cfg, "production", imgsz=0)
    with pytest.raises(EvalError, match="batch"):
        evaluate_test(cfg, "production", batch=True)
    with pytest.raises(EvalError, match="max_det"):
        evaluate_test(cfg, "production", max_det=-1)
    assert not (workspace / "runs" / "dsbi" / "eval").exists() or not any(
        (workspace / "runs" / "dsbi" / "eval").iterdir()
    )
