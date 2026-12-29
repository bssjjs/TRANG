"""端到端盲文流水线测试：阶段串联规则与真实临时工作区闭环。"""

import hashlib
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
from docx import Document

from odplatform.braille.pipeline import run_pipeline
from odplatform.braille.preprocess import write_image
from odplatform.common.fileio import read_json, write_json
from odplatform.model.config import ModelConfig, ModelGates

CLASSES = tuple(f"b{index:02d}" for index in range(1, 64))


def _config() -> ModelConfig:
    return ModelConfig(
        dataset="demo",
        model="braille-yolo",
        source_run=None,
        ensure_ok=True,
        gates=ModelGates(min_map50=0.45, min_map50_95=0.30, min_recall=0.70),
        aliases={"production": "braille-yolo"},
    )


def _dot_image(width: int = 360, height: int = 260) -> np.ndarray:
    image = np.full((height, width, 3), 200, dtype=np.uint8)
    for row in range(60, height - 60, 40):
        for col in range(60, width - 60, 30):
            image[row : row + 6, col : col + 6] = 0
    return image


def _write_archive(workspace: Path, dataset: str = "demo") -> None:
    model_dir = workspace / "models" / dataset / "braille-yolo"
    model_dir.mkdir(parents=True, exist_ok=True)
    (model_dir / "model.pt").write_bytes(b"fake-weights")
    write_json(
        model_dir / "model.json",
        {
            "dataset": dataset,
            "model": "braille-yolo",
            "num_classes": 63,
            "classes": list(CLASSES),
            "threshold": {"selected": 0.15, "criterion": "验证集 F1 最高"},
            "train_config": {"imgsz": 1024, "batch": 8, "device": "0", "max_det": 1000},
            "files": {"model.pt": {"sha256": hashlib.sha256(b"fake-weights").hexdigest()}},
        },
    )


def test_run_pipeline_chains_stages_and_forwards_options(tmp_path: Path, monkeypatch) -> None:
    """用替身验证阶段顺序、运行引用串联与参数透传。"""
    source = tmp_path / "page.png"
    source.write_bytes(b"image")
    phrases_file = tmp_path / "phrases.txt"
    phrases_file.write_text("诗人\n", encoding="utf-8")
    calls: list[tuple[str, Any]] = []

    def fake_preprocess(path, **kwargs):
        calls.append(("preprocess", (path, kwargs)))
        return SimpleNamespace(
            run_ref="demo/preprocess/p1",
            summary={"images": 1, "ok": 1, "with_issues": 0, "failed": 0},
        )

    def fake_infer(cfg, path, **kwargs):
        calls.append(("infer", (cfg, path, kwargs)))
        return {
            "dataset": "demo",
            "run_id": "i1",
            "payload": {
                "summary": {
                    "images": 1,
                    "detections": 2,
                    "dedupe_iou": 0.8,
                    "dedupe_removed": 1,
                }
            },
        }

    def fake_transcribe(infer_ref, **kwargs):
        calls.append(("transcribe", (infer_ref, kwargs)))
        return SimpleNamespace(
            run_ref="demo/transcribe/t1",
            summary={"images": 1, "cells": 2, "unknown_cells": 0, "suspicious_tokens": 0},
        )

    def fake_proofread(transcribe_ref):
        calls.append(("proofread", transcribe_ref))
        return SimpleNamespace(
            run_ref="demo/proofread/pf1",
            summary={"images": 1, "lines": 1, "suspicious_lines": 0, "changed_lines": 0},
        )

    def fake_export(ref, **kwargs):
        calls.append(("export", (ref, kwargs)))
        return SimpleNamespace(
            run_ref="demo/export/e1",
            summary={"images": 1, "lines": 1, "changed_lines": 0, "suspicious_lines": 0},
            files={"txt": "transcription.txt", "docx": None, "images": None},
        )

    monkeypatch.setattr("odplatform.braille.pipeline.preprocess_path", fake_preprocess)
    monkeypatch.setattr("odplatform.braille.pipeline.run_inference", fake_infer)
    monkeypatch.setattr("odplatform.braille.pipeline.transcribe_run", fake_transcribe)
    monkeypatch.setattr("odplatform.braille.pipeline.create_proofread", fake_proofread)
    monkeypatch.setattr("odplatform.braille.pipeline.export_transcription", fake_export)
    result = run_pipeline(
        _config(),
        source,
        model_ref="production",
        conf=0.25,
        iou=0.6,
        dedupe_iou=0.75,
        preferred_phrases=["诗人"],
        phrases_file=phrases_file,
        formats="txt",
        title="测试标题",
    )
    assert [name for name, _ in calls] == [
        "preprocess",
        "infer",
        "transcribe",
        "proofread",
        "export",
    ]
    pre_path, pre_kwargs = calls[0][1]
    assert Path(pre_path) == source
    assert pre_kwargs == {"dataset": "demo", "recursive": True}
    cfg, infer_path, infer_kwargs = calls[1][1]
    assert cfg.dataset == "demo"
    assert Path(infer_path) == source
    assert infer_kwargs == {
        "model_ref": "production",
        "conf": 0.25,
        "iou": 0.6,
        "dedupe_iou": 0.75,
    }
    assert calls[2][1][0] == "demo/infer/i1"
    assert calls[2][1][1] == {"preferred_phrases": ["诗人"], "phrases_file": phrases_file}
    assert calls[3][1] == "demo/transcribe/t1"
    assert calls[4][1] == (
        "demo/proofread/pf1",
        {"formats": "txt", "title": "测试标题"},
    )
    assert result.dataset == "demo"
    assert result.source == str(source)
    assert result.preprocess_ref == "demo/preprocess/p1"
    assert result.infer_ref == "demo/infer/i1"
    assert result.transcribe_ref == "demo/transcribe/t1"
    assert result.proofread_ref == "demo/proofread/pf1"
    assert result.export_ref == "demo/export/e1"
    assert result.infer_summary["dedupe_removed"] == 1
    assert result.export_files == {"txt": "transcription.txt", "docx": None, "images": None}


def test_run_pipeline_without_proofread_exports_transcribe(tmp_path: Path, monkeypatch) -> None:
    """关闭校对模板时直接导出转写运行，dedupe_iou=None 透传为关闭。"""
    source = tmp_path / "page.png"
    source.write_bytes(b"image")
    calls: dict[str, Any] = {}

    monkeypatch.setattr(
        "odplatform.braille.pipeline.preprocess_path",
        lambda path, **kwargs: SimpleNamespace(
            run_ref="demo/preprocess/p1",
            summary={"images": 1, "ok": 1, "with_issues": 0, "failed": 0},
        ),
    )

    def fake_infer(cfg, path, **kwargs):
        calls["infer_kwargs"] = kwargs
        return {
            "dataset": "demo",
            "run_id": "i1",
            "payload": {"summary": {"images": 1, "detections": 0}},
        }

    monkeypatch.setattr("odplatform.braille.pipeline.run_inference", fake_infer)
    monkeypatch.setattr(
        "odplatform.braille.pipeline.transcribe_run",
        lambda infer_ref, **kwargs: SimpleNamespace(
            run_ref="demo/transcribe/t1",
            summary={"images": 1, "cells": 0, "unknown_cells": 0, "suspicious_tokens": 0},
        ),
    )
    monkeypatch.setattr(
        "odplatform.braille.pipeline.create_proofread",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("不应生成校对稿")),
    )

    def fake_export(ref, **kwargs):
        calls["export_ref"] = ref
        return SimpleNamespace(
            run_ref="demo/export/e1",
            summary={"images": 1, "lines": 0, "changed_lines": 0, "suspicious_lines": 0},
            files={"txt": "transcription.txt", "docx": None, "images": None},
        )

    monkeypatch.setattr("odplatform.braille.pipeline.export_transcription", fake_export)
    result = run_pipeline(
        _config(),
        source,
        dedupe_iou=None,
        formats="txt",
        make_proofread=False,
    )
    assert calls["infer_kwargs"]["dedupe_iou"] is None
    assert calls["export_ref"] == "demo/transcribe/t1"
    assert result.proofread_ref is None
    assert result.proofread_summary is None
    assert result.export_ref == "demo/export/e1"


def test_run_pipeline_end_to_end_in_temp_workspace(
    workspace: Path, tmp_path: Path, monkeypatch
) -> None:
    """真实服务闭环：预处理→假 YOLO 推理（含重复框）→转写→校对模板→导出。"""
    _write_archive(workspace)
    source = tmp_path / "sample.png"
    write_image(source, _dot_image())

    def fake_predict(weights_path, image_paths, **kwargs):
        return [
            [
                {"cls": 48, "conf": 0.95, "box": (20.0, 20.0, 40.0, 60.0)},
                {"cls": 5, "conf": 0.92, "box": (90.0, 20.0, 110.0, 60.0)},
                {"cls": 0, "conf": 0.40, "box": (20.0, 20.0, 40.0, 60.0)},
            ]
        ]

    monkeypatch.setattr("odplatform.infer.service.predict_images", fake_predict)
    result = run_pipeline(_config(), source, formats="txt,docx,images", title="端到端测试")
    assert result.preprocess_ref.startswith("demo/preprocess/")
    assert result.infer_ref.startswith("demo/infer/")
    assert result.transcribe_ref.startswith("demo/transcribe/")
    assert result.proofread_ref is not None
    assert result.proofread_ref.startswith("demo/proofread/")
    assert result.export_ref.startswith("demo/export/")
    for ref in (
        result.preprocess_ref,
        result.infer_ref,
        result.transcribe_ref,
        result.proofread_ref,
        result.export_ref,
    ):
        assert (workspace / "runs" / Path(*ref.split("/"))).is_dir()
    assert result.infer_summary["detections"] == 2
    assert result.infer_summary["dedupe_removed"] == 1
    assert result.transcribe_summary["cells"] == 2
    assert result.export_summary["images"] == 1
    assert result.export_summary["annotated_images"] == 1
    assert result.export_files["txt"] == "transcription.txt"
    assert result.export_files["docx"] == "transcription.docx"
    assert result.export_files["images"] == "annotated/"
    export_dir = workspace / "runs" / Path(*result.export_ref.split("/"))
    assert (export_dir / "transcription.txt").is_file()
    assert (export_dir / "transcription.docx").is_file()
    assert list((export_dir / "annotated").iterdir())
    docx_text = "\n".join(
        p.text for p in Document(str(export_dir / "transcription.docx")).paragraphs
    )
    assert "端到端测试" in docx_text
    assert "未校对" in docx_text
    proofread_dir = workspace / "runs" / Path(*result.proofread_ref.split("/"))
    sheet = read_json(proofread_dir / "proofread.json")
    assert sheet["schema"] == "odp.braille.proofread.v1"
    assert sheet["transcribe_ref"] == result.transcribe_ref
    assert sheet["infer_ref"] == result.infer_ref
    assert sheet["images"][0]["lines"]
