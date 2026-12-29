"""导出服务测试：TXT、Word、标注图、修改记录与非法输入校验。"""

from pathlib import Path

import pytest
from docx import Document

from odplatform.braille.errors import BrailleInputError
from odplatform.braille.export import export_transcription, parse_export_formats
from odplatform.common.fileio import read_json, write_json


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json(path, payload)


def _transcribe_payload() -> dict:
    return {
        "schema": "odp.braille.transcribe.v1",
        "infer_ref": "demo/infer/i1",
        "model": "braille-yolo",
        "model_ref": "production",
        "threshold": 0.15,
        "images": [
            {
                "id": "page1.jpg",
                "path": "page1.jpg",
                "annotated": "annotated/page1.jpg",
                "lines": [
                    {"line": 1, "text": "你好", "suspicious_tokens": 2},
                    {"line": 2, "text": "世界", "suspicious_tokens": 0},
                ],
            },
            {
                "id": "page2.jpg",
                "path": "page2.jpg",
                "annotated": "annotated/page2.jpg",
                "lines": [{"line": 1, "text": "再见", "suspicious_tokens": 0}],
            },
        ],
    }


def _write_infer(workspace: Path, *, missing: str | None = None) -> None:
    annotated_dir = workspace / "runs" / "demo" / "infer" / "i1" / "annotated"
    annotated_dir.mkdir(parents=True, exist_ok=True)
    for name in ("page1.jpg", "page2.jpg"):
        if name != missing:
            (annotated_dir / name).write_bytes(f"annotated-{name}".encode())
    _write_json(
        workspace / "runs" / "demo" / "infer" / "i1" / "detections.json",
        {"schema": "odp.infer.v1", "images": []},
    )


def _write_source(workspace: Path, stage: str, run_id: str, payload: dict) -> str:
    filename = {
        "transcribe": "transcribe.json",
        "proofread": "proofread.json",
        "reviewed": "reviewed.json",
    }[stage]
    _write_json(workspace / "runs" / "demo" / stage / run_id / filename, payload)
    return f"demo/{stage}/{run_id}"


def _reviewed_payload() -> dict:
    return {
        "schema": "odp.braille.reviewed.v1",
        "infer_ref": "demo/infer/i1",
        "model": "braille-yolo",
        "model_ref": "production",
        "threshold": 0.15,
        "transcribe_ref": "demo/transcribe/t1",
        "images": [
            {
                "id": "page1.jpg",
                "path": "page1.jpg",
                "annotated": "annotated/page1.jpg",
                "text": "你好！\n世界",
                "notes": "补了标点\n第二行备注",
                "lines": [
                    {
                        "line": 1,
                        "text": "你好！",
                        "original": "你好",
                        "changed": True,
                        "suspicious": True,
                    },
                    {
                        "line": 2,
                        "text": "世界",
                        "original": "世界",
                        "changed": False,
                        "suspicious": False,
                    },
                ],
            }
        ],
    }


def test_export_transcribe_default_formats_writes_txt_docx_and_images(
    workspace: Path,
) -> None:
    """默认导出生成 TXT、Word、标注图目录与报告，未校对状态明确标注。"""
    _write_infer(workspace)
    ref = _write_source(workspace, "transcribe", "t1", _transcribe_payload())
    source_before = (
        workspace / "runs" / "demo" / "transcribe" / "t1" / "transcribe.json"
    ).read_bytes()
    result = export_transcription(ref)
    assert result.run_ref.startswith("demo/export/")
    assert result.payload["schema"] == "odp.braille.export.v1"
    assert result.payload["source_ref"] == ref
    assert result.payload["source_stage"] == "transcribe"
    assert result.payload["status"] == "unreviewed"
    assert result.payload["title"] == "盲文图像转写结果"
    assert result.payload["formats"] == ["txt", "docx", "images"]
    assert result.payload["changes"] == []
    assert result.files == {
        "txt": "transcription.txt",
        "docx": "transcription.docx",
        "images": "annotated/",
    }
    assert result.summary == {
        "images": 2,
        "lines": 3,
        "changed_lines": 0,
        "suspicious_lines": 1,
        "annotated_images": 2,
    }
    txt = (result.run_dir / "transcription.txt").read_text(encoding="utf-8")
    assert "# 盲文图像转写结果" in txt
    assert "未校对" in txt
    assert "你好" in txt and "再见" in txt
    assert "page1.jpg" in txt and "page2.jpg" in txt
    docx_path = result.run_dir / "transcription.docx"
    assert docx_path.is_file() and docx_path.stat().st_size > 0
    paragraphs = [p.text for p in Document(str(docx_path)).paragraphs]
    docx_text = "\n".join(paragraphs)
    assert "盲文图像转写结果" in docx_text
    assert "自动转写稿（未校对）" in docx_text
    assert "你好" in docx_text and "再见" in docx_text
    assert "尚未人工校对" in docx_text
    annotated_dir = result.run_dir / "annotated"
    assert (annotated_dir / "page1.jpg").read_bytes() == b"annotated-page1.jpg"
    assert (annotated_dir / "page2.jpg").read_bytes() == b"annotated-page2.jpg"
    assert (result.run_dir / "export.json").is_file()
    report = result.report_path.read_text(encoding="utf-8")
    assert "未校对" in report and "标注图目录" in report
    assert (
        workspace / "runs" / "demo" / "transcribe" / "t1" / "transcribe.json"
    ).read_bytes() == source_before
    run_info = read_json(result.run_dir / "run.json")
    assert run_info["status"] == "succeeded"
    assert run_info["inputs"]["source"] == ref
    assert run_info["inputs"]["infer"] == "demo/infer/i1"


def test_export_reviewed_writes_changes_notes_and_reviewed_status(
    workspace: Path, tmp_path: Path
) -> None:
    """已校对稿导出包含最终文本、备注与修改记录，且不依赖标注图。"""
    _write_infer(workspace)
    ref = _write_source(workspace, "reviewed", "r1", _reviewed_payload())
    result = export_transcription(ref, formats="txt,docx", title=" 期末作业批改 ")
    assert result.payload["status"] == "reviewed"
    assert result.payload["source_stage"] == "reviewed"
    assert result.payload["title"] == "期末作业批改"
    assert result.payload["changes"] == [
        {"image": "page1.jpg", "line": 1, "original": "你好", "text": "你好！"}
    ]
    assert result.files == {
        "txt": "transcription.txt",
        "docx": "transcription.docx",
        "images": None,
    }
    assert result.summary["changed_lines"] == 1
    assert result.summary["suspicious_lines"] == 1
    assert not (result.run_dir / "annotated").exists()
    txt = (result.run_dir / "transcription.txt").read_text(encoding="utf-8")
    assert "# 期末作业批改" in txt
    assert "人工校对稿（已校对）" in txt
    assert "未经人工校对" not in txt
    assert "补了标点" in txt and "你好！" in txt
    docx_path = result.run_dir / "transcription.docx"
    paragraphs = [p.text for p in Document(str(docx_path)).paragraphs]
    docx_text = "\n".join(paragraphs)
    assert "人工校对稿（已校对）" in docx_text
    assert "备注：补了标点" in docx_text
    assert "修改记录" in docx_text
    assert "你好" in docx_text and "你好！" in docx_text
    report = result.report_path.read_text(encoding="utf-8")
    assert "修改记录" in report and "补了标点" in report.replace("\n", " ")


def test_export_proofread_template_is_marked_unreviewed(workspace: Path) -> None:
    """校对模板本身未修改时，导出仍标记为未校对并说明模板尚未修改。"""
    payload = _transcribe_payload()
    payload["schema"] = "odp.braille.proofread.v1"
    payload["transcribe_ref"] = "demo/transcribe/t1"
    for image in payload["images"]:
        image["notes"] = ""
        for line in image["lines"]:
            line["original"] = line["text"]
    ref = _write_source(workspace, "proofread", "p1", payload)
    result = export_transcription(ref, formats="txt")
    assert result.payload["status"] == "unreviewed"
    assert result.payload["source_stage"] == "proofread"
    txt = (result.run_dir / "transcription.txt").read_text(encoding="utf-8")
    assert "校对模板尚未修改，未校对" in txt
    assert result.files["docx"] is None and result.files["images"] is None


def test_export_missing_or_invalid_annotated_errors(workspace: Path) -> None:
    """缺失标注图或路径越界时拒绝导出标注图；只导出文档仍可成功。"""
    _write_infer(workspace, missing="page2.jpg")
    ref = _write_source(workspace, "transcribe", "t1", _transcribe_payload())
    with pytest.raises(BrailleInputError, match="缺失标注图"):
        export_transcription(ref, formats="images")
    assert not (workspace / "runs" / "demo" / "export").exists()
    ok = export_transcription(ref, formats="txt,docx")
    assert ok.files == {"txt": "transcription.txt", "docx": "transcription.docx", "images": None}

    payload = _transcribe_payload()
    payload["images"][0]["annotated"] = "../outside.jpg"
    bad_ref = _write_source(workspace, "transcribe", "t2", payload)
    with pytest.raises(BrailleInputError, match="路径非法"):
        export_transcription(bad_ref, formats="images")


def test_export_without_infer_ref_requires_docs_only(workspace: Path) -> None:
    """缺少推理引用时无法提供标注图，但只导出 TXT/Word 不受影响。"""
    payload = _transcribe_payload()
    payload.pop("infer_ref")
    ref = _write_source(workspace, "transcribe", "t1", payload)
    with pytest.raises(BrailleInputError, match="没有记录推理引用"):
        export_transcription(ref, formats="txt,images")
    result = export_transcription(ref, formats="txt")
    assert result.files["txt"] == "transcription.txt"


def test_export_rejects_bad_formats_and_titles(workspace: Path) -> None:
    """格式别名、重复项与非法格式按规则处理；过长标题拒绝。"""
    assert parse_export_formats("txt,word,image,TXT") == ("txt", "docx", "images")
    assert parse_export_formats(["txt,doc", "images"]) == ("txt", "docx", "images")
    assert parse_export_formats(None) == ("txt", "docx", "images")
    with pytest.raises(BrailleInputError, match="不支持的导出格式"):
        parse_export_formats("txt,pdf")
    with pytest.raises(BrailleInputError, match="不能为空"):
        parse_export_formats(" , ")
    ref = _write_source(workspace, "transcribe", "t1", _transcribe_payload())
    with pytest.raises(BrailleInputError, match="标题过长"):
        export_transcription(ref, formats="txt", title="长" * 121)
    with pytest.raises(BrailleInputError, match="标题必须是字符串"):
        export_transcription(ref, formats="txt", title=123)  # type: ignore[arg-type]


def test_export_duplicate_target_names_get_suffix(workspace: Path) -> None:
    """标注图目标文件名冲突时自动追加序号，不覆盖前一张。"""
    _write_infer(workspace)
    payload = _transcribe_payload()
    payload["images"] = [
        {
            "id": "sub/page.jpg",
            "annotated": "annotated/page1.jpg",
            "lines": [{"line": 1, "text": "甲", "suspicious_tokens": 0}],
        },
        {
            "id": "sub/page.jpg",
            "annotated": "annotated/page2.jpg",
            "lines": [{"line": 1, "text": "乙", "suspicious_tokens": 0}],
        },
    ]
    ref = _write_source(workspace, "transcribe", "t-dup", payload)
    with pytest.raises(BrailleInputError, match="id 缺失或重复"):
        export_transcription(ref, formats="txt")
    payload["images"][1]["id"] = "page.jpg"
    payload["images"][0]["id"] = "./page.jpg"
    ref2 = _write_source(workspace, "transcribe", "t-dup2", payload)
    result = export_transcription(ref2, formats="images")
    target_dir = result.run_dir / "annotated"
    files = sorted(
        p.relative_to(target_dir).as_posix() for p in target_dir.rglob("*") if p.is_file()
    )
    assert files == ["page.jpg", "page_2.jpg"]
