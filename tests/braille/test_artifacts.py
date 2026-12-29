"""盲文运行产物定位测试：运行引用解析、阶段白名单与产物结构校验。"""

from pathlib import Path

import pytest

from odplatform.braille.artifacts import (
    load_run_artifact,
    parse_run_ref,
    run_dir_for_ref,
)
from odplatform.braille.errors import BrailleInputError
from odplatform.common.fileio import write_json


def _write_run(workspace: Path, ref: str, payload: dict | None, filename: str) -> Path:
    run_dir = workspace / "runs" / Path(*ref.split("/"))
    run_dir.mkdir(parents=True, exist_ok=True)
    if payload is not None:
        write_json(run_dir / filename, payload)
    return run_dir


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("dsbi/infer/20261229-1", ("dsbi", "infer", "20261229-1")),
        ("dsbi\\transcribe\\run-2", ("dsbi", "transcribe", "run-2")),
        ("/demo/export/abc/", ("demo", "export", "abc")),
        ("_workspace/reviewed/x", ("_workspace", "reviewed", "x")),
    ],
)
def test_parse_run_ref_normalizes_common_forms(raw: str, expected: tuple[str, str, str]) -> None:
    """正反斜杠、首尾多余斜杠都可解析成三段，不改变段内容。"""
    assert parse_run_ref(raw) == expected


@pytest.mark.parametrize(
    "raw",
    ["", "dsbi/infer", "dsbi/infer/run/extra", "dsbi//run", "dsbi/./run", "dsbi/../run", None],
)
def test_parse_run_ref_rejects_invalid_refs(raw) -> None:
    """空值、段数不对、空段或路径穿越引用都应拒绝。"""
    with pytest.raises(BrailleInputError, match="运行引用"):
        parse_run_ref(raw)


def test_run_dir_for_ref_checks_stage_and_existence(workspace: Path) -> None:
    """阶段不在白名单或目录不存在时明确报错；数据集段可用 _workspace。"""
    run_dir = _write_run(workspace, "dsbi/transcribe/r1", {}, "transcribe.json")
    dataset, stage, run_id, path = run_dir_for_ref(
        "dsbi/transcribe/r1", allowed_stages={"transcribe", "proofread"}
    )
    assert (dataset, stage, run_id) == ("dsbi", "transcribe", "r1")
    assert path == run_dir
    with pytest.raises(BrailleInputError, match="不支持从"):
        run_dir_for_ref("dsbi/transcribe/r1", allowed_stages={"infer"})
    with pytest.raises(BrailleInputError, match="找不到运行目录"):
        run_dir_for_ref("dsbi/transcribe/missing")


def test_load_run_artifact_reads_payload(workspace: Path) -> None:
    """合法运行产物返回规范化引用、目录与 JSON 内容。"""
    payload = {"schema": "odp.braille.transcribe.v1", "images": []}
    run_dir = _write_run(workspace, "dsbi/transcribe/r1", payload, "transcribe.json")
    artifact = load_run_artifact("dsbi\\transcribe\\r1", allowed_stages={"transcribe"})
    assert artifact.ref == "dsbi/transcribe/r1"
    assert artifact.dataset == "dsbi"
    assert artifact.stage == "transcribe"
    assert artifact.run_id == "r1"
    assert artifact.run_dir == run_dir
    assert artifact.json_path == run_dir / "transcribe.json"
    assert artifact.payload == payload


def test_load_run_artifact_workspace_dataset(workspace: Path) -> None:
    """_workspace 段的运行属于无数据集的运行，dataset 返回 None。"""
    run_dir = _write_run(workspace, "_workspace/infer/r1", {"images": []}, "detections.json")
    artifact = load_run_artifact("_workspace/infer/r1")
    assert artifact.dataset is None
    assert artifact.run_dir == run_dir


def test_load_run_artifact_errors(workspace: Path) -> None:
    """缺文件、未知阶段、images 缺失、schema 不符都应拒绝。"""
    _write_run(workspace, "dsbi/infer/no-file", None, "detections.json")
    with pytest.raises(BrailleInputError, match="找不到运行产物"):
        load_run_artifact("dsbi/infer/no-file")
    unknown_dir = workspace / "runs" / "dsbi" / "mystery" / "r1"
    unknown_dir.mkdir(parents=True)
    with pytest.raises(BrailleInputError, match="未知的运行阶段"):
        load_run_artifact("dsbi/mystery/r1")
    _write_run(workspace, "dsbi/infer/no-images", {"schema": "odp.infer.v1"}, "detections.json")
    with pytest.raises(BrailleInputError, match="images"):
        load_run_artifact("dsbi/infer/no-images")
    _write_run(
        workspace,
        "dsbi/infer/wrong-schema",
        {"schema": "other.v9", "images": []},
        "detections.json",
    )
    with pytest.raises(BrailleInputError, match="schema 不匹配"):
        load_run_artifact("dsbi/infer/wrong-schema")
    with pytest.raises(BrailleInputError, match="不支持从"):
        load_run_artifact("dsbi/infer/no-images", allowed_stages={"transcribe"})
