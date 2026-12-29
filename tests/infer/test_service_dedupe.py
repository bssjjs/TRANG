"""推理服务去重选项测试：开启后抑制重复框并如实记录数量，非法阈值提前拒绝。"""

import hashlib
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest

from odplatform.common.fileio import atomic_write_bytes, read_json, write_json
from odplatform.infer.errors import InferError
from odplatform.infer.service import run_inference
from odplatform.model.config import ModelConfig, ModelGates

CLASSES = tuple(f"b{index:02d}" for index in range(1, 64))


def _config() -> ModelConfig:
    return ModelConfig(
        dataset="dsbi",
        model="braille-yolo",
        source_run=None,
        ensure_ok=True,
        gates=ModelGates(min_map50=0.45, min_map50_95=0.30, min_recall=0.70),
        aliases={"production": "braille-yolo"},
    )


def _write_image(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    image = np.full((120, 160, 3), 255, dtype=np.uint8)
    ok, buffer = cv2.imencode(".png", image)
    assert ok
    atomic_write_bytes(path, buffer.tobytes())


def _write_archive(workspace: Path) -> Path:
    model_dir = workspace / "models" / "dsbi" / "braille-yolo"
    model_dir.mkdir(parents=True, exist_ok=True)
    weights = model_dir / "model.pt"
    weights.write_bytes(b"fake-weights")
    write_json(
        model_dir / "model.json",
        {
            "dataset": "dsbi",
            "model": "braille-yolo",
            "num_classes": 63,
            "classes": list(CLASSES),
            "threshold": {"selected": 0.15, "criterion": "验证集 F1 最高"},
            "train_config": {"imgsz": 1024, "batch": 8, "device": "0", "max_det": 1000},
            "files": {"model.pt": {"sha256": hashlib.sha256(b"fake-weights").hexdigest()}},
        },
    )
    return weights


def test_dedupe_removes_overlaps_and_records_counts(
    workspace: Path, tmp_path: Path, monkeypatch
) -> None:
    """不同类别但完全重合的预测被抑制，并在结果、摘要与报告中留下记录。"""
    _write_archive(workspace)
    source = tmp_path / "page.png"
    _write_image(source)
    captured: dict[str, Any] = {}

    def fake_predict(weights_path, image_paths, **kwargs):
        captured["kwargs"] = kwargs
        return [
            [
                {"cls": 0, "conf": 0.9, "box": (10.0, 20.0, 40.0, 60.0)},
                {"cls": 1, "conf": 0.6, "box": (10.0, 20.0, 40.0, 60.0)},
                {"cls": 2, "conf": 0.8, "box": (80.0, 22.0, 110.0, 62.0)},
            ]
        ]

    monkeypatch.setattr("odplatform.infer.service.predict_images", fake_predict)
    result = run_inference(_config(), source, dedupe_iou=0.8)
    payload = result["payload"]
    summary = payload["summary"]
    assert captured["kwargs"]["iou"] == 0.7
    assert payload["dedupe_iou"] == 0.8
    assert payload["dedupe_removed"] == 1
    assert [item["label"] for item in payload["images"][0]["detections"]] == ["b01", "b03"]
    assert [item["order"] for item in payload["images"][0]["detections"]] == [1, 2]
    assert payload["images"][0]["dedupe_removed"] == 1
    assert summary["detections"] == 2
    assert summary["dedupe_removed"] == 1
    assert summary["dedupe_iou"] == 0.8
    run_dir = Path(result["run_dir"])
    on_disk = read_json(run_dir / "detections.json")
    assert on_disk["dedupe_removed"] == 1
    report = (run_dir / "report.md").read_text(encoding="utf-8")
    assert "后处理" in report and "去重" in report
    run_info = read_json(run_dir / "run.json")
    assert run_info["summary"]["dedupe_removed"] == 1


def test_dedupe_disabled_keeps_legacy_fields(workspace: Path, tmp_path: Path, monkeypatch) -> None:
    """未传 dedupe_iou 时不改变旧字段结构，两个重叠预测都保留。"""
    _write_archive(workspace)
    source = tmp_path / "page.png"
    _write_image(source)

    def fake_predict(weights_path, image_paths, **kwargs):
        return [
            [
                {"cls": 0, "conf": 0.9, "box": (10.0, 20.0, 40.0, 60.0)},
                {"cls": 1, "conf": 0.6, "box": (10.0, 20.0, 40.0, 60.0)},
            ]
        ]

    monkeypatch.setattr("odplatform.infer.service.predict_images", fake_predict)
    result = run_inference(_config(), source)
    payload = result["payload"]
    assert payload["summary"]["detections"] == 2
    assert "dedupe_iou" not in payload
    assert "dedupe_removed" not in payload["summary"]


def test_invalid_dedupe_threshold_rejected_before_run(
    workspace: Path, tmp_path: Path, monkeypatch
) -> None:
    """非法去重阈值在创建运行和调用模型之前报错。"""
    _write_archive(workspace)
    source = tmp_path / "page.png"
    _write_image(source)
    monkeypatch.setattr(
        "odplatform.infer.service.predict_images",
        lambda *args, **kwargs: pytest.fail("参数非法时不应调用模型"),
    )
    with pytest.raises(InferError, match="后处理去重 IoU 阈值"):
        run_inference(_config(), source, dedupe_iou=0.0)
    assert not (workspace / "runs" / "dsbi" / "infer").exists()
