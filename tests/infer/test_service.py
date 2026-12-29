"""推理服务测试：用假预测结果验证归档校验、输出结构、排序与标注图保存。"""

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


def _write_image(path: Path, width: int = 160, height: int = 120) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    image = np.full((height, width, 3), 255, dtype=np.uint8)
    ok, buffer = cv2.imencode(".png", image)
    assert ok
    atomic_write_bytes(path, buffer.tobytes())


def _write_archive(
    workspace: Path,
    *,
    threshold: float | None = 0.15,
    train_config: dict[str, Any] | None = None,
) -> Path:
    """在临时工作区写一个最小可用的盲文模型归档，返回权重路径。"""
    model_dir = workspace / "models" / "dsbi" / "braille-yolo"
    model_dir.mkdir(parents=True, exist_ok=True)
    weights = model_dir / "model.pt"
    weights.write_bytes(b"fake-weights")
    card: dict[str, Any] = {
        "dataset": "dsbi",
        "model": "braille-yolo",
        "num_classes": 63,
        "classes": list(CLASSES),
        "threshold": {"selected": threshold, "criterion": "验证集 F1 最高"},
        "train_config": train_config
        if train_config is not None
        else {"imgsz": 1024, "batch": 8, "device": "0", "max_det": 1000},
        "files": {
            "model.pt": {"sha256": __import__("hashlib").sha256(b"fake-weights").hexdigest()}
        },
    }
    write_json(model_dir / "model.json", card)
    return weights


def _read_annotated(path: Path) -> np.ndarray:
    image = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
    assert image is not None
    return image


def test_run_inference_folder_writes_detections_and_annotations(
    workspace: Path, tmp_path: Path, monkeypatch
) -> None:
    """文件夹输入按文件名排序推理，输出结构化结果、报告、标注图与运行记录。"""
    weights = _write_archive(workspace)
    inputs = tmp_path / "inputs"
    _write_image(inputs / "a.png", width=160, height=120)
    _write_image(inputs / "b.png", width=160, height=120)
    captured: dict[str, Any] = {}

    def fake_predict(weights_path, image_paths, **kwargs):
        captured["weights"] = Path(weights_path)
        captured["paths"] = [Path(path).name for path in image_paths]
        captured["kwargs"] = kwargs
        return [
            [
                {"cls": 0, "conf": 0.9134567, "box": (10.0, 20.0, 40.0, 60.0)},
                {"cls": 26, "conf": 0.5, "box": (80.0, 22.0, 110.0, 62.0)},
            ],
            [],
        ]

    monkeypatch.setattr("odplatform.infer.service.predict_images", fake_predict)
    result = run_inference(_config(), inputs, model_ref="production")
    payload = result["payload"]
    run_dir = Path(result["run_dir"])
    assert result["dataset"] == "dsbi"
    assert run_dir == workspace / "runs" / "dsbi" / "infer" / result["run_id"]
    assert captured["weights"] == weights
    assert captured["paths"] == ["a.png", "b.png"]
    assert captured["kwargs"] == {
        "imgsz": 1024,
        "batch": 8,
        "conf": 0.15,
        "max_det": 1000,
        "device": "0",
        "iou": 0.7,
    }
    assert payload["schema"] == "odp.infer.v1"
    assert payload["model"] == "braille-yolo"
    assert payload["model_ref"] == "production"
    assert payload["model_alias"] == "production"
    assert payload["threshold"] == 0.15
    assert payload["threshold_source"] == "card"
    assert payload["images"][0]["id"] == "a.png"
    assert payload["images"][0]["count"] == 2
    assert payload["images"][0]["line_count"] == 1
    first = payload["images"][0]["detections"]
    assert [item["label"] for item in first] == ["b01", "b27"]
    assert [item["order"] for item in first] == [1, 2]
    assert first[1]["dots"] == [1, 1, 0, 1, 1, 0]
    assert payload["images"][1]["count"] == 0
    assert payload["images"][1]["line_count"] == 0
    assert payload["summary"] == {
        "images": 2,
        "detections": 2,
        "images_with_detections": 1,
        "threshold": 0.15,
        "model": "braille-yolo",
        "classes": 63,
    }
    on_disk = read_json(run_dir / "detections.json")
    assert on_disk["summary"]["detections"] == 2
    report = (run_dir / "report.md").read_text(encoding="utf-8")
    assert "盲文盲符推理报告" in report
    assert "检出盲符：2 个" in report
    assert "尚未进行盲文到汉字的转写" in report
    annotated = run_dir / "annotated" / "a.jpg"
    assert annotated.is_file() and annotated.stat().st_size > 0
    assert not np.array_equal(_read_annotated(annotated), np.full((120, 160, 3), 255, np.uint8))
    assert (run_dir / "annotated" / "b.jpg").is_file()
    assert payload["images"][0]["annotated"] == "annotated/a.jpg"
    run_info = read_json(run_dir / "run.json")
    assert run_info["status"] == "succeeded"
    assert run_info["summary"]["detections"] == 2
    assert run_info["summary"]["images"] == 2
    assert run_info["inputs"]["model"].startswith("dsbi/braille-yolo@")
    assert run_info["inputs"]["source"] == str(inputs.resolve())


def test_run_inference_single_file_overrides_and_no_annotated(
    workspace: Path, tmp_path: Path, monkeypatch
) -> None:
    """单图中文路径、显式参数覆盖与关闭标注图都应按命令行选项生效。"""
    _write_archive(workspace)
    source = tmp_path / "毕设 样张.png"
    _write_image(source)
    captured: dict[str, Any] = {}

    def fake_predict(weights_path, image_paths, **kwargs):
        captured["kwargs"] = kwargs
        return [[{"cls": 1, "conf": 0.42, "box": (5.0, 6.0, 25.0, 36.0)}]]

    monkeypatch.setattr("odplatform.infer.service.predict_images", fake_predict)
    result = run_inference(
        _config(),
        source,
        model_ref="braille-yolo",
        imgsz=640,
        batch=2,
        device="cpu",
        max_det=5,
        conf=0.3,
        iou=0.5,
        save_annotated=False,
    )
    payload = result["payload"]
    run_dir = Path(result["run_dir"])
    assert captured["kwargs"] == {
        "imgsz": 640,
        "batch": 2,
        "conf": 0.3,
        "max_det": 5,
        "device": "cpu",
        "iou": 0.5,
    }
    assert payload["threshold"] == 0.3
    assert payload["threshold_source"] == "override"
    assert payload["model_alias"] is None
    assert payload["source_kind"] == "file"
    assert payload["images"][0]["id"] == "毕设 样张.png"
    assert payload["images"][0]["detections"][0]["label"] == "b02"
    assert "annotated" not in payload["images"][0]
    assert not (run_dir / "annotated").exists()
    assert payload["save_annotated"] is False
    config = (run_dir / "config.yaml").read_text(encoding="utf-8")
    assert "threshold: 0.3" in config
    assert "imgsz: 640" in config


def test_run_inference_rejects_unarchived_run_ref(
    workspace: Path, tmp_path: Path, monkeypatch
) -> None:
    """训练 run 存在但尚未归档时，明确拒绝并提示先 model build。"""
    train_dir = workspace / "runs" / "dsbi" / "train" / "run-unarchived"
    write_json(
        train_dir / "metrics.json",
        {
            "val": {
                "metrics/mAP50(B)": 0.5,
                "metrics/mAP50-95(B)": 0.35,
                "metrics/precision(B)": 0.5,
                "metrics/recall(B)": 0.8,
            },
            "config": {"name": "fake-config", "imgsz": 1024, "batch": 8},
        },
    )
    _write_image(tmp_path / "a.png")
    called = False

    def fake_predict(*args, **kwargs):
        nonlocal called
        called = True
        return []

    monkeypatch.setattr("odplatform.infer.service.predict_images", fake_predict)
    with pytest.raises(InferError, match="尚未归档为最终模型"):
        run_inference(_config(), tmp_path / "a.png", model_ref="run-unarchived")
    assert not called
    assert not (workspace / "runs" / "dsbi" / "infer").exists()


def test_run_inference_rejects_tampered_weights(
    workspace: Path, tmp_path: Path, monkeypatch
) -> None:
    """model.pt 与模型卡 SHA-256 不一致时拒绝推理。"""
    weights = _write_archive(workspace)
    weights.write_bytes(b"tampered-weights")
    _write_image(tmp_path / "a.png")
    with pytest.raises(InferError, match="校验失败"):
        run_inference(_config(), tmp_path / "a.png")
    assert not (workspace / "runs" / "dsbi" / "infer").exists()


def test_run_inference_rejects_invalid_options(
    workspace: Path, tmp_path: Path, monkeypatch
) -> None:
    """非法阈值、IoU 与推理尺寸在创建运行前报错。"""
    _write_archive(workspace)
    _write_image(tmp_path / "a.png")
    monkeypatch.setattr(
        "odplatform.infer.service.predict_images",
        lambda *args, **kwargs: pytest.fail("参数非法时不应调用模型"),
    )
    with pytest.raises(InferError, match="置信度阈值"):
        run_inference(_config(), tmp_path / "a.png", conf=1.5)
    with pytest.raises(InferError, match="NMS IoU"):
        run_inference(_config(), tmp_path / "a.png", iou=0.0)
    with pytest.raises(InferError, match="imgsz"):
        run_inference(_config(), tmp_path / "a.png", imgsz=0)
    assert not (workspace / "runs" / "dsbi" / "infer").exists()


def test_run_inference_rejects_missing_or_empty_threshold(
    workspace: Path, tmp_path: Path, monkeypatch
) -> None:
    """模型卡缺阈值且未用 --conf 覆盖时，提示重新归档或显式指定。"""
    _write_archive(workspace, threshold=None)
    _write_image(tmp_path / "a.png")
    monkeypatch.setattr(
        "odplatform.infer.service.predict_images",
        lambda *args, **kwargs: pytest.fail("缺阈值时不应调用模型"),
    )
    with pytest.raises(InferError, match="没有有效的置信度阈值"):
        run_inference(_config(), tmp_path / "a.png")


def test_run_inference_source_errors(tmp_path: Path) -> None:
    """来源不存在、格式不支持或文件夹为空时给出清晰原因。"""
    with pytest.raises(InferError, match="找不到待推理的图片或文件夹"):
        run_inference(_config(), tmp_path / "missing.jpg")
    unsupported = tmp_path / "notes.txt"
    unsupported.write_text("hello", encoding="utf-8")
    with pytest.raises(InferError, match="不支持的图片格式"):
        run_inference(_config(), unsupported)
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(InferError, match="没有可识别的图片"):
        run_inference(_config(), empty)


def test_run_inference_records_failed_run_for_corrupt_image(
    workspace: Path, tmp_path: Path, monkeypatch
) -> None:
    """图片无法解码时运行记录为 failed，不写入半成品 detections.json。"""
    _write_archive(workspace)
    corrupt = tmp_path / "bad.png"
    corrupt.write_bytes(b"not an image")
    monkeypatch.setattr(
        "odplatform.infer.service.predict_images",
        lambda *args, **kwargs: [[]],
    )
    with pytest.raises(InferError, match="无法解码图片"):
        run_inference(_config(), corrupt)
    infer_root = workspace / "runs" / "dsbi" / "infer"
    run_dirs = [path for path in infer_root.iterdir() if path.is_dir()]
    assert len(run_dirs) == 1
    run_info = read_json(run_dirs[0] / "run.json")
    assert run_info["status"] == "failed"
    assert not (run_dirs[0] / "detections.json").exists()
