"""凸点识别 Web API 新流程测试：上传识别、人工校对、导出、历史、设置与重置。"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odplatform.web import recognition
from tests.web.conftest import make_png


def _upload(
    client: TestClient,
    headers: dict[str, str],
    *,
    title: str | None = None,
    filename: str = "braille.png",
    content: bytes | None = None,
) -> Any:
    """上传一张测试图片并返回响应对象。"""
    data = {"title": title} if title is not None else None
    return client.post(
        "/api/recognitions",
        files={"file": (filename, content or make_png(), "image/png")},
        data=data,
        headers=headers,
    )


def test_upload_recognizes_and_serves_media_and_exports(
    client: TestClient,
    admin_headers: dict[str, str],
    fake_pipeline: dict[str, Any],
) -> None:
    """上传图片执行凸点识别，返回质检结果、候选字、图片与 TXT/Word 导出。"""
    response = _upload(client, admin_headers, title="凸点测试页")
    assert response.status_code == 201, response.text
    record = response.json()
    assert record["status"] == "completed"
    assert record["title"] == "凸点测试页"
    assert record["result"]["quality"]["issues"] == ["图片轻微模糊，建议重新拍摄"]
    assert record["result"]["tokens"][0]["pinyin"] == "ba"
    assert record["result"]["tokens"][0]["candidates"] == [
        {"char": "八"},
        {"char": "把"},
        {"char": "爸"},
    ]
    assert record["result"]["tokens"][1]["suspicious"] is True
    assert record["result"]["tokens"][1]["reasons"] == ["疑似漏点"]
    assert record["result"]["stats"]["suspected_missing_slots"] == 1
    assert record["result"]["preprocess"]["deskew_applied"] is True
    assert record["result"]["detection"]["engine"] == "fake"
    assert len(record["result"]["dots"]) == 5
    assert record["result"]["dots"][0]["x"] == pytest.approx(112.0)
    assert record["result"]["dots"][0]["confidence"] == pytest.approx(0.93)
    assert record["result"]["dots"][4]["source"] == "traditional"
    assert record["image_url"] == f"/api/recognitions/{record['id']}/media/original"
    assert record["preprocessed_url"] == f"/api/recognitions/{record['id']}/media/preprocessed"
    assert record["annotated_url"] == f"/api/recognitions/{record['id']}/media/annotated"

    call = fake_pipeline["calls"][0]
    assert call["conf_threshold"] == 0.25
    assert call["iou_threshold"] == 0.30
    assert call["max_detections"] == 2000
    assert call["row_pitch"] is None
    assert call["col_pitch"] is None
    assert call["shape"] == (480, 640, 3)

    original = client.get(record["image_url"], headers=admin_headers)
    assert original.status_code == 200
    assert original.headers["content-type"].startswith("image/png")
    annotated = client.get(record["annotated_url"], headers=admin_headers)
    assert annotated.status_code == 200
    assert annotated.content[:8] == b"\x89PNG\r\n\x1a\n"
    preprocessed = client.get(record["preprocessed_url"], headers=admin_headers)
    assert preprocessed.status_code == 200
    assert preprocessed.headers["content-type"].startswith("image/png")
    assert preprocessed.content[:8] == b"\x89PNG\r\n\x1a\n"

    txt = client.get(f"/api/recognitions/{record['id']}/export/txt", headers=admin_headers)
    assert txt.status_code == 200
    text = txt.content.decode("utf-8")
    assert "凸点测试页" in text
    assert "ba nv 123" in text
    assert "图片轻微模糊" in text

    docx = client.get(f"/api/recognitions/{record['id']}/export/docx", headers=admin_headers)
    assert docx.status_code == 200
    with zipfile.ZipFile(io.BytesIO(docx.content)) as archive:
        document = archive.read("word/document.xml").decode("utf-8")
    assert "凸点测试页" in document
    assert "ba nv 123" in document

    annotation = client.get(
        f"/api/recognitions/{record['id']}/export/annotation", headers=admin_headers
    )
    assert annotation.status_code == 200
    assert annotation.content[:8] == b"\x89PNG\r\n\x1a\n"


def test_upload_requires_auth_and_rejects_bad_image(
    client: TestClient,
    admin_headers: dict[str, str],
    fake_pipeline: dict[str, Any],
) -> None:
    """未登录无法上传；无法解码的文件返回明确错误且不调用识别流水线。"""
    del fake_pipeline
    assert _upload(client, {}).status_code == 401
    bad = _upload(client, admin_headers, filename="broken.png", content=b"not-an-image")
    assert bad.status_code in (400, 422)
    assert bad.json()["code"] in {"invalid_input", "recognition_failed"}
    assert client.get("/api/recognitions", headers=admin_headers).json()["total"] == 0


def test_patch_selects_common_char_and_marks_proofread(
    client: TestClient,
    admin_headers: dict[str, str],
    fake_pipeline: dict[str, Any],
) -> None:
    """人工点选常用字只改转写文本，并保留原始拼音；可标记为已人工校对。"""
    del fake_pipeline
    record = _upload(client, admin_headers).json()
    patched = client.patch(
        f"/api/recognitions/{record['id']}",
        json={
            "title": "人工校对页",
            "token_edits": [
                {"index": 0, "selected_char": "八"},
                {"index": 1, "selected_char": "女"},
            ],
            "mark_proofread": True,
        },
        headers=admin_headers,
    )
    assert patched.status_code == 200, patched.text
    updated = patched.json()
    assert updated["title"] == "人工校对页"
    assert updated["proofread"] is True
    assert updated["proofread_at"]
    assert updated["result"]["tokens"][0]["selected_char"] == "八"
    assert updated["result"]["tokens"][0]["pinyin"] == "ba"
    assert updated["result"]["tokens"][1]["selected_char"] == "女"
    assert updated["text"] == "八 女 123"
    assert updated["result"]["text"] == "八 女 123"
    assert updated["result"]["pinyin"] == "ba nv"

    txt = client.get(f"/api/recognitions/{record['id']}/export/txt", headers=admin_headers)
    assert "八 女 123" in txt.content.decode("utf-8")

    missing = client.patch(
        f"/api/recognitions/{record['id']}",
        json={"token_edits": [{"index": 99, "selected_char": "甲"}]},
        headers=admin_headers,
    )
    assert missing.status_code in (400, 404, 422)


def test_list_search_filter_and_pagination(
    client: TestClient,
    admin_headers: dict[str, str],
    fake_pipeline: dict[str, Any],
) -> None:
    """历史记录支持标题搜索、状态筛选与分页，列表不返回大字段 result。"""
    del fake_pipeline
    first = _upload(client, admin_headers, title="拼音练习").json()
    _upload(client, admin_headers, title="数字练习")
    listing = client.get("/api/recognitions", headers=admin_headers)
    assert listing.status_code == 200
    body = listing.json()
    assert body["total"] == 2
    assert len(body["items"]) == 2
    assert "result" not in body["items"][0]
    assert body["items"][0]["id"] != first["id"]

    searched = client.get("/api/recognitions", params={"q": "数字"}, headers=admin_headers).json()
    assert searched["total"] == 1
    assert searched["items"][0]["title"] == "数字练习"
    filtered = client.get(
        "/api/recognitions", params={"status": "completed"}, headers=admin_headers
    ).json()
    assert filtered["total"] == 2
    paged = client.get(
        "/api/recognitions", params={"limit": 1, "offset": 1}, headers=admin_headers
    ).json()
    assert paged["total"] == 2
    assert len(paged["items"]) == 1


def test_delete_and_rerun_recognition(
    client: TestClient,
    admin_headers: dict[str, str],
    fake_pipeline: dict[str, Any],
) -> None:
    """删除会移除记录与图片；重新识别复用原图并生成新记录。"""
    original = _upload(client, admin_headers, title="原始页").json()
    rerun = client.post(f"/api/recognitions/{original['id']}/rerun", headers=admin_headers)
    assert rerun.status_code == 201, rerun.text
    created = rerun.json()
    assert created["id"] != original["id"]
    assert "重新识别" in created["title"]
    assert len(fake_pipeline["calls"]) == 2

    deleted = client.delete(f"/api/recognitions/{original['id']}", headers=admin_headers)
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True, "id": original["id"]}
    assert (
        client.get(f"/api/recognitions/{original['id']}", headers=admin_headers).status_code == 404
    )
    assert client.get(original["image_url"], headers=admin_headers).status_code == 404
    assert (
        client.delete(f"/api/recognitions/{original['id']}", headers=admin_headers).status_code
        == 404
    )


def test_settings_update_applies_to_next_recognitions_and_reset(
    client: TestClient,
    admin_headers: dict[str, str],
    teacher: dict[str, Any],
    fake_pipeline: dict[str, Any],
) -> None:
    """管理员修改阈值与点距先验并生效；教师只读；重置需确认并清空记录恢复默认。"""
    got = client.get("/api/system/settings", headers=admin_headers)
    assert got.status_code == 200
    assert got.json()["settings"] == {
        "conf_threshold": 0.25,
        "iou_threshold": 0.30,
        "max_detections": 2000,
        "row_pitch": 0.0,
        "col_pitch": 0.0,
    }
    denied = client.put(
        "/api/system/settings",
        json={"conf_threshold": 0.4},
        headers=teacher["headers"],
    )
    assert denied.status_code == 403

    updated = client.put(
        "/api/system/settings",
        json={"conf_threshold": 0.4, "row_pitch": 3.5, "col_pitch": 4.0},
        headers=admin_headers,
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["settings"]["conf_threshold"] == 0.4
    assert updated.json()["settings"]["row_pitch"] == 3.5
    invalid = client.put(
        "/api/system/settings", json={"conf_threshold": 0.001}, headers=admin_headers
    )
    assert invalid.status_code in (400, 422)
    empty = client.put("/api/system/settings", json={}, headers=admin_headers)
    assert empty.status_code in (400, 422)

    created = _upload(client, admin_headers, title="待清理").json()
    call = fake_pipeline["calls"][-1]
    assert call["conf_threshold"] == 0.4
    assert call["row_pitch"] == 3.5
    assert call["col_pitch"] == 4.0
    assert created["status"] == "completed"

    unconfirmed = client.post("/api/system/reset", json={"confirm": False}, headers=admin_headers)
    assert unconfirmed.status_code == 422
    assert client.get("/api/recognitions", headers=admin_headers).json()["total"] == 1

    reset = client.post("/api/system/reset", json={"confirm": True}, headers=admin_headers)
    assert reset.status_code == 200, reset.text
    result = reset.json()
    assert result["reset"] is True
    assert result["cleared_recognitions"] == 1
    assert result["settings"]["conf_threshold"] == 0.25
    assert result["settings"]["row_pitch"] == 0.0
    assert result["examples_created"] == 0
    assert client.get("/api/recognitions", headers=admin_headers).json()["total"] == 0
    assert (
        client.get("/api/system/settings", headers=admin_headers).json()["settings"][
            "conf_threshold"
        ]
        == 0.25
    )

    admin_reset_denied = client.post(
        "/api/system/reset", json={"confirm": True}, headers=teacher["headers"]
    )
    assert admin_reset_denied.status_code == 403


def test_reset_recreates_examples_when_model_ready(
    client: TestClient,
    admin_headers: dict[str, str],
    fake_pipeline: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """模型可用时重置后自动用内置示例图重建示例记录，且只建一次。"""
    del fake_pipeline
    monkeypatch.setattr(recognition.dot_runtime, "model_available", lambda: True)
    first = recognition.ensure_examples()
    assert first == 2
    assert recognition.ensure_examples() == 0
    listing = client.get("/api/recognitions", headers=admin_headers).json()
    assert listing["total"] == 2
    assert [item["title"] for item in listing["items"]] == [
        "示例：02-demo",
        "示例：01-demo",
    ]
    reset = client.post("/api/system/reset", json={"confirm": True}, headers=admin_headers)
    assert reset.status_code == 200
    assert reset.json()["examples_created"] == 2
    assert client.get("/api/recognitions", headers=admin_headers).json()["total"] == 2


def test_model_info_and_operation_logs(
    client: TestClient,
    admin_headers: dict[str, str],
    fake_pipeline: dict[str, Any],
) -> None:
    """模型信息展示新凸点模型卡、默认参数和说明；操作写入审计日志。"""
    del fake_pipeline
    info = client.get("/api/system/model", headers=admin_headers)
    assert info.status_code == 200
    data = info.json()
    assert data["dataset"] == "dsbi_dots"
    assert data["model"] == "braille-dots"
    assert data["classes"] == ["dot"]
    assert data["model_ready"] is False
    assert data["settings"]["conf_threshold"] == 0.25
    assert len(data["settings_schema"]) == 5
    assert all(item["label"] for item in data["settings_schema"])

    _upload(client, admin_headers, title="日志测试")
    logs = client.get("/api/system/logs", params={"action": "recognition."}, headers=admin_headers)
    assert logs.status_code == 200
    body = logs.json()
    assert body["total"] >= 1
    actions = {item["action"] for item in body["items"]}
    assert "recognition.create" in actions


def test_export_files_written_under_record_dir(
    client: TestClient,
    admin_headers: dict[str, str],
    fake_pipeline: dict[str, Any],
    workspace: Path,
) -> None:
    """识别记录目录只在 var/api/recognitions 下生成原图、预处理图与标注图。"""
    del fake_pipeline
    record = _upload(client, admin_headers).json()
    record_dir = workspace / "var" / "api" / "recognitions" / str(record["id"])
    assert (record_dir / "original.png").exists()
    assert (record_dir / "preprocessed.png").exists()
    assert (record_dir / "annotated.png").exists()
    assert not list(record_dir.glob("*.tmp"))
    preprocessed_url = f"/api/recognitions/{record['id']}/media/preprocessed"
    assert client.get(preprocessed_url, headers=admin_headers).status_code == 200

    # 旧版本记录没有预处理图：接口返回 404，记录不再暴露预处理图地址。
    (record_dir / "preprocessed.png").unlink()
    legacy = client.get(f"/api/recognitions/{record['id']}", headers=admin_headers)
    assert legacy.status_code == 200
    assert legacy.json()["preprocessed_url"] is None
    assert legacy.json()["preprocessed_path"] is None
    old_media = client.get(preprocessed_url, headers=admin_headers)
    assert old_media.status_code == 404
    assert "预处理图" in old_media.json()["detail"]
    missing = client.get("/api/recognitions/999999/media/original", headers=admin_headers)
    assert missing.status_code == 404
