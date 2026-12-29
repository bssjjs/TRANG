"""模型信息与运行时阈值接口测试。"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient


def test_model_info_and_threshold_override(
    client: TestClient,
    admin_headers: dict[str, str],
    teacher: dict[str, Any],
    fake_pipeline: dict[str, Any],
) -> None:
    """教师可看模型信息，只有管理员能改阈值；阈值作用于之后的上传。"""
    teacher_headers = teacher["headers"]

    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    info = client.get("/api/system/model", headers=teacher_headers)
    assert info.status_code == 200, info.text
    body = info.json()
    assert body["dataset"] == "dsbi"
    assert body["model"] == "braille-yolo"
    assert body["threshold"]["selected"] == 0.15
    assert body["threshold"]["effective"] == 0.15
    assert body["threshold"]["is_overridden"] is False
    assert body["num_classes"] == 63

    forbidden = client.put(
        "/api/system/model/threshold", json={"threshold": 0.3}, headers=teacher_headers
    )
    assert forbidden.status_code == 403

    invalid = client.put(
        "/api/system/model/threshold", json={"threshold": 0}, headers=admin_headers
    )
    assert invalid.status_code == 422

    changed = client.put(
        "/api/system/model/threshold", json={"threshold": 0.3}, headers=admin_headers
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["threshold"]["effective"] == 0.3
    assert changed.json()["threshold"]["override"] == 0.3
    assert changed.json()["threshold"]["is_overridden"] is True

    uploaded = client.post(
        "/api/recognitions",
        headers=admin_headers,
        files={"file": ("page.jpg", b"fake-jpeg-bytes", "image/jpeg")},
        data={"title": "使用默认阈值", "use_textbook": "false"},
    )
    assert uploaded.status_code == 201, uploaded.text
    assert uploaded.json()["threshold"] == 0.3
    assert fake_pipeline["calls"][-1]["threshold"] == 0.3

    explicit = client.post(
        "/api/recognitions",
        headers=admin_headers,
        files={"file": ("page.jpg", b"fake-jpeg-bytes", "image/jpeg")},
        data={"title": "单次指定阈值", "threshold": "0.4", "use_textbook": "false"},
    )
    assert explicit.status_code == 201, explicit.text
    assert explicit.json()["threshold"] == 0.4
    assert fake_pipeline["calls"][-1]["threshold"] == 0.4

    reset = client.put(
        "/api/system/model/threshold", json={"threshold": None}, headers=admin_headers
    )
    assert reset.status_code == 200
    assert reset.json()["threshold"]["effective"] == 0.15
    assert reset.json()["threshold"]["is_overridden"] is False
