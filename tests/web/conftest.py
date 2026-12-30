"""Web API 测试的公共夹具：隔离工作区、登录辅助与模拟识别流水线。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odplatform.common.fileio import atomic_write_text, write_json
from odplatform.web import db, recognition
from odplatform.web.app import create_app

DEFAULT_ADMIN_PASSWORD = "Admin@12345"
NEW_ADMIN_PASSWORD = "Admin@12345678"
TEACHER_PASSWORD = "Teacher@12345"
TEACHER_NEW_PASSWORD = "Teacher@123456"


def _prepare_model_files(workspace: Path) -> None:
    """在临时工作区写入最小模型配置与模型卡，满足识别阈值解析。"""
    configs = workspace / "configs"
    configs.mkdir(parents=True, exist_ok=True)
    atomic_write_text(
        configs / "models.yaml",
        "dataset: dsbi\n"
        "model: braille-yolo\n"
        "source_run: null\n"
        "ensure_ok: true\n"
        "aliases:\n"
        "  production: braille-yolo\n",
    )
    model_dir = workspace / "models" / "dsbi" / "braille-yolo"
    write_json(
        model_dir / "model.json",
        {
            "dataset": "dsbi",
            "model": "braille-yolo",
            "num_classes": 63,
            "classes": [f"b{index:02d}" for index in range(1, 64)],
            "created_at": "2026-12-29T00:00:00+00:00",
            "threshold": {"selected": 0.15, "criterion": "f1", "iou": 0.5},
            "val": {"metrics": {"map50": 0.49, "map50_95": 0.36, "recall": 0.92}},
            "test": {"map50": 0.47, "map50_95": 0.34},
            "onnx": {"path": "model.onnx", "opset": 17},
        },
    )


@pytest.fixture
def client(workspace: Path) -> Iterator[TestClient]:
    """初始化临时工作区中的 Web 数据库并返回测试客户端。"""
    _prepare_model_files(workspace)
    db.initialize_database()
    with TestClient(create_app()) as test_client:
        yield test_client


def auth_headers(token: str) -> dict[str, str]:
    """组装 Bearer 认证请求头。"""
    return {"Authorization": f"Bearer {token}"}


def login(client: TestClient, username: str, password: str) -> dict[str, Any]:
    """登录并断言成功，返回登录响应体。"""
    response = client.post("/api/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return response.json()


def ready_admin(client: TestClient) -> dict[str, str]:
    """用默认管理员登录、修改初始密码并返回管理员请求头。"""
    data = login(client, "admin", DEFAULT_ADMIN_PASSWORD)
    assert data["user"]["must_change_password"] is True
    response = client.post(
        "/api/auth/change-password",
        json={"old_password": DEFAULT_ADMIN_PASSWORD, "new_password": NEW_ADMIN_PASSWORD},
        headers=auth_headers(data["access_token"]),
    )
    assert response.status_code == 200, response.text
    return auth_headers(response.json()["access_token"])


def create_ready_teacher(
    client: TestClient,
    admin_headers: dict[str, str],
    *,
    username: str = "teacher1",
    display_name: str = "王老师",
) -> tuple[dict[str, Any], dict[str, str]]:
    """由管理员创建教师账号，完成首次改密并返回（用户资料，请求头）。"""
    created = client.post(
        "/api/users",
        json={
            "username": username,
            "display_name": display_name,
            "role": "teacher",
            "password": TEACHER_PASSWORD,
        },
        headers=admin_headers,
    )
    assert created.status_code == 201, created.text
    data = login(client, username, TEACHER_PASSWORD)
    assert data["user"]["must_change_password"] is True
    changed = client.post(
        "/api/auth/change-password",
        json={"old_password": TEACHER_PASSWORD, "new_password": TEACHER_NEW_PASSWORD},
        headers=auth_headers(data["access_token"]),
    )
    assert changed.status_code == 200, changed.text
    return changed.json()["user"], auth_headers(changed.json()["access_token"])


@pytest.fixture
def fake_pipeline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """替换质量预检与识别流水线，返回原图与产物模拟所需的上下文。"""
    assets = tmp_path / "fake-assets"
    assets.mkdir()
    for name in ("annotated.jpg", "enhanced.jpg", "binary.jpg"):
        (assets / name).write_bytes(f"fake-{name}".encode())
    detections: list[dict[str, Any]] = []
    for cell_index in range(12):
        line_no = 1 if cell_index < 5 else 2
        position = cell_index if line_no == 1 else cell_index - 5
        x1 = 10 + position * 30
        y1 = 20 if line_no == 1 else 80
        detections.append(
            {
                "order": cell_index + 1,
                "line": line_no,
                "position_in_line": position + 1,
                "class_id": cell_index,
                "label": f"b{cell_index + 1:02d}",
                "confidence": 0.9,
                "box": [x1, y1, x1 + 20, y1 + 30],
            }
        )

    def _tokens(line_no: int, text: str, first_cell: int, suspicious_at: int | None = None):
        items: list[dict[str, Any]] = []
        for offset, char in enumerate(text):
            cell = first_cell + offset
            suspicious = offset == suspicious_at
            item: dict[str, Any] = {
                "kind": "syllable",
                "line": line_no,
                "cells": [cell],
                "labels": [detections[cell]["label"]],
                "text": char,
                "suspicious": suspicious,
                "reasons": ["多候选"] if suspicious else [],
            }
            if suspicious:
                item["pinyin"] = "niao"
            items.append(item)
        return items

    image_record = {
        "id": "page-1",
        "width": 640,
        "height": 480,
        "lines": [
            {
                "line": 1,
                "text": "我爱这土地",
                "unknown_cells": 0,
                "suspicious_tokens": 0,
                "tokens": _tokens(1, "我爱这土地", 0),
            },
            {
                "line": 2,
                "text": "假如我是一只鸟",
                "unknown_cells": 0,
                "suspicious_tokens": 1,
                "tokens": _tokens(2, "假如我是一只鸟", 5, suspicious_at=6),
            },
        ],
    }
    calls: list[dict[str, Any]] = []

    def fake_preflight(image_bytes: bytes, suffix: str) -> dict[str, Any]:
        del image_bytes, suffix
        return {"ok": True, "issues": [], "width": 640, "height": 480}

    def fake_execute(
        image_path: Path,
        *,
        threshold: float,
        preferred_phrases: list[str],
    ) -> dict[str, Any]:
        calls.append(
            {
                "image_path": image_path,
                "threshold": threshold,
                "preferred_phrases": list(preferred_phrases),
            }
        )
        return {
            "preprocess_ref": "dsbi/preprocess/mock",
            "infer_ref": "dsbi/infer/mock",
            "transcribe_ref": "dsbi/transcribe/mock",
            "proofread_ref": "dsbi/proofread/mock",
            "image_record": image_record,
            "detections": detections,
            "annotated_src": assets / "annotated.jpg",
            "enhanced_src": assets / "enhanced.jpg",
            "binary_src": assets / "binary.jpg",
        }

    monkeypatch.setattr(recognition, "_preflight_quality", fake_preflight)
    monkeypatch.setattr(recognition, "_execute_pipeline", fake_execute)
    return {
        "calls": calls,
        "assets": assets,
        "image_record": image_record,
        "detections": detections,
    }


@pytest.fixture
def admin_headers(client: TestClient) -> dict[str, str]:
    """已完成初始改密的管理员请求头。"""
    return ready_admin(client)


@pytest.fixture
def teacher(client: TestClient, admin_headers: dict[str, str]) -> dict[str, Any]:
    """已完成初始改密的教师账号、请求头与登录凭据。"""
    user, headers = create_ready_teacher(client, admin_headers)
    return {
        "user": user,
        "headers": headers,
        "username": "teacher1",
        "password": TEACHER_NEW_PASSWORD,
        "temporary_password": TEACHER_PASSWORD,
    }
