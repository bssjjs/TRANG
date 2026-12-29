"""阶段 3 新增命令的命令行转发与摘要输出测试（服务层使用桩对象）。"""

from pathlib import Path

import pytest
from click.testing import CliRunner

from odplatform.braille.export import ExportRunResult
from odplatform.braille.pipeline import PipelineResult
from odplatform.braille.proofread import ProofreadRunResult, ReviewedRunResult
from odplatform.cli import braille_cmd
from odplatform.common.paths import area_dir


def _pipeline_result(export_dir: Path) -> PipelineResult:
    return PipelineResult(
        dataset="dsbi",
        source="page.png",
        preprocess_ref="dsbi/preprocess/pre1",
        infer_ref="dsbi/infer/inf1",
        transcribe_ref="dsbi/transcribe/tr1",
        proofread_ref="dsbi/proofread/pf1",
        export_ref="dsbi/export/exp1",
        preprocess_summary={"images": 1, "ok": 1, "with_issues": 0, "failed": 0},
        infer_summary={"images": 1, "detections": 2, "dedupe_removed": 1},
        transcribe_summary={"cells": 2, "unknown_cells": 0, "suspicious_tokens": 0},
        proofread_summary={"images": 1, "lines": 1, "suspicious_lines": 0},
        export_summary={"images": 1, "lines": 1, "changed_lines": 0, "suspicious_lines": 0},
        export_files={"txt": "transcription.txt", "docx": "transcription.docx", "images": None},
    )


def test_pipeline_command_forwards_options_and_echoes_stages(
    workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``odp braille pipeline`` 默认开启去重与校对稿，并把选项原样交给流水线。"""
    source = tmp_path / "page.png"
    source.write_bytes(b"png")
    export_dir = area_dir("runs") / "dsbi" / "export" / "exp1"
    export_dir.mkdir(parents=True)
    captured: dict = {}

    def fake_pipeline(cfg, src, **kwargs):
        captured["source"] = src
        captured["kwargs"] = kwargs
        return _pipeline_result(export_dir)

    monkeypatch.setattr(braille_cmd, "load_model_config", lambda _path: object())
    monkeypatch.setattr(braille_cmd, "run_pipeline", fake_pipeline)
    outcome = CliRunner().invoke(
        braille_cmd.braille_group,
        [
            "pipeline",
            str(source),
            "--conf",
            "0.2",
            "--iou",
            "0.6",
            "--phrase",
            "盲文",
            "--formats",
            "txt,docx",
            "--title",
            "期末作业",
            "--no-proofread",
        ],
    )
    assert outcome.exit_code == 0, outcome.output
    kwargs = captured["kwargs"]
    assert kwargs["conf"] == 0.2
    assert kwargs["iou"] == 0.6
    assert kwargs["dedupe_iou"] == 0.8
    assert kwargs["preferred_phrases"] == ["盲文"]
    assert kwargs["formats"] == "txt,docx"
    assert kwargs["title"] == "期末作业"
    assert kwargs["make_proofread"] is False
    assert "端到端流水线完成：dsbi（来源" in outcome.output
    assert "预处理：dsbi/preprocess/pre1" in outcome.output
    assert "后处理抑制 1 个原始预测" in outcome.output
    assert "校对稿：dsbi/proofread/pf1" in outcome.output
    assert "导出：dsbi/export/exp1" in outcome.output
    assert str(export_dir / "transcription.txt") in outcome.output
    assert "transcription.docx" in outcome.output


def test_pipeline_command_no_dedupe_passes_none(
    workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``--no-dedupe`` 时传 ``dedupe_iou=None``，摘要不出现后处理数量。"""
    source = tmp_path / "page.png"
    source.write_bytes(b"png")
    export_dir = area_dir("runs") / "dsbi" / "export" / "exp1"
    export_dir.mkdir(parents=True)
    captured: dict = {}

    def fake_pipeline(cfg, src, **kwargs):
        captured["kwargs"] = kwargs
        result = _pipeline_result(export_dir)
        result.infer_summary = {"images": 1, "detections": 2}
        return result

    monkeypatch.setattr(braille_cmd, "load_model_config", lambda _path: object())
    monkeypatch.setattr(braille_cmd, "run_pipeline", fake_pipeline)
    outcome = CliRunner().invoke(
        braille_cmd.braille_group,
        ["pipeline", str(source), "--no-dedupe"],
    )
    assert outcome.exit_code == 0, outcome.output
    assert captured["kwargs"]["dedupe_iou"] is None
    assert "后处理抑制" not in outcome.output


def test_proofread_init_and_apply_commands(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """校对稿生成与保存命令输出运行引用、统计与文件路径。"""
    created = ProofreadRunResult(
        run_ref="dsbi/proofread/pf1",
        run_dir=tmp_path,
        sheet_path=tmp_path / "proofread.json",
        original_text_path=tmp_path / "original.txt",
        report_path=tmp_path / "report.md",
        summary={"images": 1, "lines": 2, "suspicious_lines": 1},
        images=[],
    )
    reviewed = ReviewedRunResult(
        run_ref="dsbi/reviewed/rv1",
        run_dir=tmp_path,
        json_path=tmp_path / "reviewed.json",
        text_path=tmp_path / "reviewed.txt",
        report_path=tmp_path / "reviewed.md",
        summary={"images": 1, "lines": 2, "changed_images": 1, "changed_lines": 1},
        images=[],
    )
    monkeypatch.setattr(braille_cmd, "create_proofread", lambda _ref: created)
    monkeypatch.setattr(braille_cmd, "apply_proofread", lambda _ref, _path: reviewed)
    runner = CliRunner()
    init = runner.invoke(braille_cmd.braille_group, ["proofread", "init", "dsbi/transcribe/tr1"])
    assert init.exit_code == 0, init.output
    assert "校对稿已生成：dsbi/proofread/pf1" in init.output
    assert "自动标记可疑行 1 行" in init.output
    edited = tmp_path / "edited.json"
    edited.write_text("{}", encoding="utf-8")
    apply = runner.invoke(
        braille_cmd.braille_group,
        ["proofread", "apply", "dsbi/proofread/pf1", str(edited)],
    )
    assert apply.exit_code == 0, apply.output
    assert "校对结果已保存：dsbi/reviewed/rv1" in apply.output
    assert "修改 1 张图片的 1 行" in apply.output


def test_export_command_echoes_files_and_review_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """导出命令显示来源阶段、校对状态与每个导出文件路径。"""
    result = ExportRunResult(
        run_ref="dsbi/export/exp1",
        run_dir=tmp_path,
        json_path=tmp_path / "export.json",
        report_path=tmp_path / "report.md",
        files={"txt": "transcription.txt", "docx": "transcription.docx", "images": None},
        summary={"images": 1, "lines": 2, "changed_lines": 1, "suspicious_lines": 0},
        payload={
            "source_ref": "dsbi/reviewed/rv1",
            "source_stage": "reviewed",
            "status": "reviewed",
        },
    )
    captured: dict = {}

    def fake_export(ref, *, formats, title):
        captured.update(ref=ref, formats=formats, title=title)
        return result

    monkeypatch.setattr(braille_cmd, "export_transcription", fake_export)
    outcome = CliRunner().invoke(
        braille_cmd.braille_group,
        ["export", "dsbi/reviewed/rv1", "--formats", "txt,docx", "--title", "批改结果"],
    )
    assert outcome.exit_code == 0, outcome.output
    assert captured == {"ref": "dsbi/reviewed/rv1", "formats": "txt,docx", "title": "批改结果"}
    assert "导出完成：dsbi/export/exp1" in outcome.output
    assert "dsbi/reviewed/rv1（reviewed，已校对）" in outcome.output
    assert "txt：" in outcome.output and "transcription.txt" in outcome.output
    assert "docx：" in outcome.output and "transcription.docx" in outcome.output


def test_braille_help_lists_stage3_commands() -> None:
    """``odp braille --help`` 展示预处理、转写、流水线、校对与导出命令。"""
    outcome = CliRunner().invoke(braille_cmd.braille_group, ["--help"])
    assert outcome.exit_code == 0, outcome.output
    for command in ("preprocess", "transcribe", "pipeline", "proofread", "export"):
        assert command in outcome.output
