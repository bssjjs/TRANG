"""人工校对服务测试：校对模板生成、修改校验与 reviewed 运行保存。"""

import json
from pathlib import Path

import pytest

from odplatform.braille.errors import BrailleInputError
from odplatform.braille.proofread import apply_proofread, create_proofread
from odplatform.common.fileio import read_json, write_json


def _transcribe_payload() -> dict:
    return {
        "schema": "odp.braille.transcribe.v1",
        "infer_ref": "demo/infer/i1",
        "model": "braille-yolo",
        "model_ref": "production",
        "threshold": 0.15,
        "preferred_phrases": ["诗人"],
        "images": [
            {
                "id": "page1.jpg",
                "path": "page1.jpg",
                "annotated": "annotated/page1.jpg",
                "width": 200,
                "height": 100,
                "cell_count": 5,
                "unknown_cells": 0,
                "suspicious_tokens": 2,
                "text": "你好\n世界",
                "suspicious": [{"line": 1, "token": 0}],
                "lines": [
                    {
                        "line": 1,
                        "text": "你好",
                        "suspicious_tokens": 2,
                        "tokens": [{"text": "你"}, {"text": "好"}],
                    },
                    {"line": 2, "text": "世界", "suspicious_tokens": 0, "tokens": []},
                ],
            },
            {
                "id": "page2.jpg",
                "path": "page2.jpg",
                "annotated": None,
                "width": 200,
                "height": 100,
                "cell_count": 0,
                "unknown_cells": 0,
                "suspicious_tokens": 0,
                "text": "",
                "lines": [],
            },
        ],
    }


def _write_transcribe(workspace: Path, payload: dict | None = None) -> str:
    run_dir = workspace / "runs" / "demo" / "transcribe" / "t1"
    run_dir.mkdir(parents=True, exist_ok=True)
    write_json(run_dir / "transcribe.json", payload or _transcribe_payload())
    return "demo/transcribe/t1"


def _edit_sheet(sheet_path: Path, tmp_path: Path, edited: dict | None = None) -> Path:
    if edited is None:
        edited = read_json(sheet_path)
    target = tmp_path / "edited.json"
    target.write_text(json.dumps(edited, ensure_ascii=False), encoding="utf-8")
    return target


def test_create_proofread_writes_template_and_keeps_suspicious_flags(
    workspace: Path,
) -> None:
    """模板保留逐行文本、原稿与可疑标记，生成可读说明但不改动转写运行。"""
    ref = _write_transcribe(workspace)
    source_before = (
        workspace / "runs" / "demo" / "transcribe" / "t1" / "transcribe.json"
    ).read_bytes()
    result = create_proofread(ref)
    assert result.run_ref.startswith("demo/proofread/")
    assert result.summary == {
        "images": 2,
        "lines": 2,
        "suspicious_lines": 1,
        "changed_lines": 0,
    }
    assert result.sheet_path.is_file()
    assert result.original_text_path.is_file()
    assert result.report_path.is_file()
    sheet = read_json(result.sheet_path)
    assert sheet["schema"] == "odp.braille.proofread.v1"
    assert sheet["transcribe_ref"] == ref
    assert sheet["infer_ref"] == "demo/infer/i1"
    assert sheet["preferred_phrases"] == ["诗人"]
    assert sheet["images"][0]["notes"] == ""
    assert sheet["images"][0]["lines"][0] == {
        "line": 1,
        "text": "你好",
        "original": "你好",
        "suspicious": True,
    }
    assert sheet["images"][0]["lines"][1]["suspicious"] is False
    assert sheet["images"][1]["lines"] == []
    assert "只修改" in sheet["instructions"]
    assert "校对" in result.report_path.read_text(encoding="utf-8")
    assert "你好" in result.original_text_path.read_text(encoding="utf-8")
    assert (
        workspace / "runs" / "demo" / "transcribe" / "t1" / "transcribe.json"
    ).read_bytes() == source_before
    run_info = read_json(result.run_dir / "run.json")
    assert run_info["status"] == "succeeded"
    assert run_info["inputs"]["transcribe"] == ref


def test_apply_proofread_saves_reviewed_run_with_changes_and_notes(
    workspace: Path, tmp_path: Path
) -> None:
    """修改文本与备注后生成新 reviewed 运行，原始校对稿保持不变。"""
    _write_transcribe(workspace)
    created = create_proofread("demo/transcribe/t1")
    sheet_before = created.sheet_path.read_bytes()
    edited = read_json(created.sheet_path)
    edited["images"][0]["lines"][0]["text"] = "你好！"
    edited["images"][0]["notes"] = "补了感叹号"
    edited["images"][1]["lines"].append({"line": 1, "text": "新增行", "original": ""})
    edited_path = _edit_sheet(created.sheet_path, tmp_path, edited)
    # 图片 2 原模板没有行，按当前实现不允许增行；这里先验证报错，再测合法修改。
    with pytest.raises(BrailleInputError, match="行号与原始模板不一致"):
        apply_proofread(created.run_ref, edited_path)
    assert not (workspace / "runs" / "demo" / "reviewed").exists()

    edited = read_json(created.sheet_path)
    edited["images"][0]["lines"][0]["text"] = "你好！"
    edited["images"][0]["notes"] = "补了感叹号"
    edited_path = _edit_sheet(created.sheet_path, tmp_path, edited)
    result = apply_proofread(created.run_ref, edited_path)
    assert result.run_ref.startswith("demo/reviewed/")
    assert result.summary == {
        "images": 2,
        "lines": 2,
        "changed_lines": 1,
        "changed_images": 1,
    }
    reviewed = read_json(result.json_path)
    assert reviewed["schema"] == "odp.braille.reviewed.v1"
    assert reviewed["proofread_ref"] == created.run_ref
    assert reviewed["transcribe_ref"] == "demo/transcribe/t1"
    image = reviewed["images"][0]
    assert image["text"] == "你好！\n世界"
    assert image["notes"] == "补了感叹号"
    assert image["changed_lines"] == 1
    assert image["lines"][0] == {
        "line": 1,
        "text": "你好！",
        "original": "你好",
        "changed": True,
        "suspicious": True,
    }
    assert image["lines"][1]["changed"] is False
    assert reviewed["images"][1]["text"] == ""
    assert "你好！" in result.text_path.read_text(encoding="utf-8")
    report = result.report_path.read_text(encoding="utf-8")
    assert "修改明细" in report and "你好！" in report and "补了感叹号" in report
    assert created.sheet_path.read_bytes() == sheet_before
    assert read_json(created.sheet_path)["images"][0]["lines"][0]["text"] == "你好"
    run_info = read_json(result.run_dir / "run.json")
    assert run_info["status"] == "succeeded"
    assert run_info["inputs"]["proofread"] == created.run_ref
    assert run_info["inputs"]["transcribe"] == "demo/transcribe/t1"


def test_apply_without_changes_creates_reviewed_with_zero_changes(
    workspace: Path, tmp_path: Path
) -> None:
    """原样保存也生成 reviewed 运行，修改行数与修改图片数为 0。"""
    _write_transcribe(workspace)
    created = create_proofread("demo/transcribe/t1")
    edited_path = _edit_sheet(created.sheet_path, tmp_path)
    result = apply_proofread(created.run_ref, edited_path)
    assert result.summary["changed_lines"] == 0
    assert result.summary["changed_images"] == 0
    assert read_json(result.json_path)["images"][0]["lines"][0]["changed"] is False
    assert "没有修改任何行" in result.report_path.read_text(encoding="utf-8")


def test_apply_rejects_wrong_stage_and_bad_json(workspace: Path, tmp_path: Path) -> None:
    """阶段不匹配、JSON 语法错误或顶层不是对象时拒绝保存。"""
    _write_transcribe(workspace)
    created = create_proofread("demo/transcribe/t1")
    good = _edit_sheet(created.sheet_path, tmp_path)
    with pytest.raises(BrailleInputError, match="不支持从"):
        apply_proofread("demo/transcribe/t1", good)
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(BrailleInputError, match="不是合法的 JSON"):
        apply_proofread(created.run_ref, bad)
    bad.write_text("[]", encoding="utf-8")
    with pytest.raises(BrailleInputError, match="顶层应为 JSON 对象"):
        apply_proofread(created.run_ref, bad)
    with pytest.raises(BrailleInputError, match="找不到修改后的校对稿"):
        apply_proofread(created.run_ref, tmp_path / "missing.json")
    assert not (workspace / "runs" / "demo" / "reviewed").exists()


def _invalid_cases() -> list[tuple[str, object]]:
    return [
        ("missing-images", lambda e: e.pop("images")),
        ("images-not-list", lambda e: e.__setitem__("images", {})),
        ("image-not-object", lambda e: e["images"].__setitem__(0, "bad")),
        ("missing-id", lambda e: e["images"][0].pop("id")),
        ("duplicate-image", lambda e: e["images"][1].__setitem__("id", "page1.jpg")),
        ("missing-image", lambda e: e["images"].pop(0)),
        ("extra-image", lambda e: e["images"].append({"id": "extra.jpg", "lines": []})),
        ("missing-lines", lambda e: e["images"][0].pop("lines")),
        ("lines-not-list", lambda e: e["images"][0].__setitem__("lines", {})),
        ("line-not-object", lambda e: e["images"][0]["lines"].__setitem__(0, "bad")),
        ("line-not-int", lambda e: e["images"][0]["lines"][0].__setitem__("line", "1")),
        ("duplicate-line", lambda e: e["images"][0]["lines"][1].__setitem__("line", 1)),
        ("text-not-str", lambda e: e["images"][0]["lines"][0].__setitem__("text", 3)),
        ("text-newline", lambda e: e["images"][0]["lines"][0].__setitem__("text", "你\n好")),
        ("notes-not-str", lambda e: e["images"][0].__setitem__("notes", 5)),
        (
            "extra-line",
            lambda e: e["images"][0]["lines"].append({"line": 3, "text": "多余", "original": ""}),
        ),
        (
            "missing-line",
            lambda e: e["images"][0]["lines"].pop(1),
        ),
    ]


@pytest.mark.parametrize(
    "name,mutate", _invalid_cases(), ids=[name for name, _ in _invalid_cases()]
)
def test_apply_rejects_structurally_invalid_sheet(
    workspace: Path, tmp_path: Path, name: str, mutate
) -> None:
    """图片/行被增删、id 或行号重复、文本类型非法时拒绝保存且不产生 reviewed 运行。"""
    _write_transcribe(workspace)
    created = create_proofread("demo/transcribe/t1")
    edited = read_json(created.sheet_path)
    mutate(edited)
    target = _edit_sheet(created.sheet_path, tmp_path, edited)
    with pytest.raises(BrailleInputError):
        apply_proofread(created.run_ref, target)
    assert not (workspace / "runs" / "demo" / "reviewed").exists()


def test_create_proofread_rejects_malformed_transcribe(workspace: Path) -> None:
    """转写产物行结构不合法时拒绝生成校对稿。"""
    payload = _transcribe_payload()
    payload["images"][0]["lines"][0]["line"] = 0
    _write_transcribe(workspace, payload)
    with pytest.raises(BrailleInputError, match="line/text"):
        create_proofread("demo/transcribe/t1")
    assert not (workspace / "runs" / "demo" / "proofread").exists()
