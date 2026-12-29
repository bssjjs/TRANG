"""``odp infer run`` 命令行输出与参数传递测试（不加载真实模型）。"""

from pathlib import Path

from click.testing import CliRunner

from odplatform.cli import infer_cmd
from odplatform.model.config import ModelConfig, ModelGates


def _config() -> ModelConfig:
    return ModelConfig(
        dataset="dsbi",
        model="braille-yolo",
        source_run=None,
        ensure_ok=True,
        gates=ModelGates(min_map50=0.45, min_map50_95=0.30, min_recall=0.70),
        aliases={"production": "braille-yolo"},
    )


def _payload() -> dict:
    return {
        "schema": "odp.infer.v1",
        "dataset": "dsbi",
        "model": "braille-yolo",
        "model_ref": "production",
        "model_alias": "production",
        "threshold": 0.15,
        "threshold_source": "card",
        "iou": 0.7,
        "source": "demo.jpg",
        "images": [{"id": "demo.jpg", "count": 2, "line_count": 1}],
        "summary": {"images": 1, "detections": 2, "images_with_detections": 1},
        "save_annotated": True,
    }


def test_infer_run_echoes_summary(tmp_path: Path, monkeypatch) -> None:
    """命令行摘要应包含运行目录、模型、阈值、逐图数量与输出路径。"""
    demo = tmp_path / "demo.jpg"
    demo.write_bytes(b"demo")
    captured: dict = {}

    def fake_run(cfg, source, **kwargs):
        captured["source"] = source
        captured["kwargs"] = kwargs
        return {
            "dataset": "dsbi",
            "run_id": "20261229-180000-abcd",
            "run_dir": tmp_path,
            "payload": _payload(),
        }

    monkeypatch.setattr(infer_cmd, "load_model_config", lambda _path: _config())
    monkeypatch.setattr(infer_cmd, "run_inference", fake_run)
    outcome = CliRunner().invoke(infer_cmd.infer_group, ["run", str(demo)])
    assert outcome.exit_code == 0, outcome.output
    assert "推理完成：dsbi/infer/20261229-180000-abcd" in outcome.output
    assert "braille-yolo（别名 production）" in outcome.output
    assert "置信度阈值 0.15（模型卡验证集选定）" in outcome.output
    assert "检出盲符 2 个" in outcome.output
    assert "demo.jpg：2 个盲符，1 行" in outcome.output
    assert "runs/dsbi/infer/20261229-180000-abcd/detections.json" in outcome.output
    assert "annotated/" in outcome.output
    assert captured["kwargs"]["model_ref"] == "production"
    assert captured["kwargs"]["save_annotated"] is True


def test_infer_run_passes_overrides(tmp_path: Path, monkeypatch) -> None:
    """--conf/--imgsz/--no-save-annotated 等选项应传入服务层。"""
    demo = tmp_path / "demo.jpg"
    demo.write_bytes(b"demo")
    captured: dict = {}

    def fake_run(cfg, source, **kwargs):
        captured["kwargs"] = kwargs
        payload = _payload()
        payload["threshold"] = 0.3
        payload["threshold_source"] = "override"
        payload["save_annotated"] = False
        return {"dataset": "dsbi", "run_id": "r1", "run_dir": tmp_path, "payload": payload}

    monkeypatch.setattr(infer_cmd, "load_model_config", lambda _path: _config())
    monkeypatch.setattr(infer_cmd, "run_inference", fake_run)
    outcome = CliRunner().invoke(
        infer_cmd.infer_group,
        [
            "run",
            str(demo),
            "--model",
            "production",
            "--dataset",
            "dsbi",
            "--imgsz",
            "640",
            "--batch",
            "4",
            "--max-det",
            "50",
            "--conf",
            "0.3",
            "--iou",
            "0.5",
            "--no-save-annotated",
        ],
    )
    assert outcome.exit_code == 0, outcome.output
    assert "置信度阈值 0.30（命令行覆盖）" in outcome.output
    assert "annotated/" not in outcome.output
    assert captured["kwargs"] == {
        "model_ref": "production",
        "imgsz": 640,
        "batch": 4,
        "device": None,
        "max_det": 50,
        "conf": 0.3,
        "iou": 0.5,
        "save_annotated": False,
    }


def test_infer_registered_in_root_cli() -> None:
    """infer 通过 LAZY_COMMANDS 登记，odp --help 能看到它。"""
    from odplatform.cli.app import cli

    outcome = CliRunner().invoke(cli, ["--help"])
    assert outcome.exit_code == 0, outcome.output
    assert "infer" in outcome.output
