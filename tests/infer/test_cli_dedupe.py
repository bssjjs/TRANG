"""``odp infer run --dedupe-iou`` 命令行参数与输出测试（不加载真实模型）。"""

from pathlib import Path

from click.testing import CliRunner

from odplatform.cli import infer_cmd


def _result(tmp_path: Path, *, dedupe_iou: float | None) -> dict:
    payload = {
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
        "summary": {
            "images": 1,
            "detections": 2,
            "images_with_detections": 1,
            "dedupe_removed": 1,
        },
        "save_annotated": True,
    }
    if dedupe_iou is not None:
        payload["dedupe_iou"] = dedupe_iou
        payload["dedupe_removed"] = 1
    return {
        "dataset": "dsbi",
        "run_id": "20261229-220000-abcd",
        "run_dir": tmp_path,
        "payload": payload,
    }


def test_infer_run_passes_dedupe_iou_and_echoes_it(tmp_path: Path, monkeypatch) -> None:
    """``--dedupe-iou`` 传入服务层，并在摘要中显示抑制数量。"""
    demo = tmp_path / "demo.jpg"
    demo.write_bytes(b"demo")
    captured: dict = {}

    def fake_run(cfg, source, **kwargs):
        captured["kwargs"] = kwargs
        return _result(tmp_path, dedupe_iou=kwargs.get("dedupe_iou"))

    monkeypatch.setattr(infer_cmd, "load_model_config", lambda _path: object())
    monkeypatch.setattr(infer_cmd, "run_inference", fake_run)
    outcome = CliRunner().invoke(
        infer_cmd.infer_group,
        ["run", str(demo), "--dedupe-iou", "0.8"],
    )
    assert outcome.exit_code == 0, outcome.output
    assert captured["kwargs"]["dedupe_iou"] == 0.8
    assert "后处理：重复框抑制 IoU>0.80，抑制 1 个原始预测" in outcome.output


def test_infer_run_without_dedupe_keeps_legacy_kwargs(tmp_path: Path, monkeypatch) -> None:
    """未指定 ``--dedupe-iou`` 时不向服务层传该键，也不输出后处理摘要。"""
    demo = tmp_path / "demo.jpg"
    demo.write_bytes(b"demo")
    captured: dict = {}

    def fake_run(cfg, source, **kwargs):
        captured["kwargs"] = kwargs
        return _result(tmp_path, dedupe_iou=None)

    monkeypatch.setattr(infer_cmd, "load_model_config", lambda _path: object())
    monkeypatch.setattr(infer_cmd, "run_inference", fake_run)
    outcome = CliRunner().invoke(infer_cmd.infer_group, ["run", str(demo)])
    assert outcome.exit_code == 0, outcome.output
    assert "dedupe_iou" not in captured["kwargs"]
    assert "后处理" not in outcome.output
