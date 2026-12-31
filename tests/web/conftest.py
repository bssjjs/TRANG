"""BRAP Web API 测试公共夹具：隔离工作区、登录辅助与模拟识别流水线。"""

from __future__ import annotations

import copy
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from odplatform.web import db, recognition
from odplatform.web.app import create_app

DEFAULT_ADMIN_PASSWORD = "Admin@12345"
NEW_ADMIN_PASSWORD = "Admin@12345678"
TEACHER_PASSWORD = "Teacher@12345"
TEACHER_NEW_PASSWORD = "Teacher@123456"


def sample_result() -> dict[str, Any]:
    """新凸点流程的模拟识别结果：含两个音节候选、一个数字与一个疑似漏点格。"""
    return {
        "quality": {
            "ok": False,
            "issues": ["图片轻微模糊，建议重新拍摄"],
            "framing_issues": [],
            "skew_angle_deg": 1.2,
            "deskew_applied_deg": 1.2,
            "width": 640,
            "height": 480,
        },
        "preprocess": {
            "width": 640,
            "height": 480,
            "skew_angle_deg": 1.2,
            "deskew_applied": True,
        },
        "detection": {
            "candidate_count": 6,
            "detected_count": 5,
            "confidence_threshold": 0.25,
            "candidate_confidence": 0.03,
            "iou_threshold": 0.3,
            "max_detections": 2000,
            "row_pitch_hint": 0.0,
            "col_pitch_hint": 0.0,
            "engine": "fake",
        },
        "dots": [
            {
                "index": 0,
                "x": 112.0,
                "y": 112.0,
                "box": [109.4, 109.4, 114.6, 114.6],
                "confidence": 0.93,
                "source": "dot_model",
                "status": "matched",
                "line": 1,
                "column": 1,
                "cell_index": 0,
                "slot": 1,
            },
            {
                "index": 1,
                "x": 113.0,
                "y": 143.0,
                "box": [110.4, 140.4, 115.6, 145.6],
                "confidence": 0.88,
                "source": "dot_model",
                "status": "matched",
                "line": 1,
                "column": 1,
                "cell_index": 0,
                "slot": 3,
            },
            {
                "index": 2,
                "x": 132.0,
                "y": 112.0,
                "box": [129.4, 109.4, 134.6, 114.6],
                "confidence": 0.91,
                "source": "dot_model",
                "status": "matched",
                "line": 1,
                "column": 1,
                "cell_index": 0,
                "slot": 4,
            },
            {
                "index": 3,
                "x": 172.0,
                "y": 113.0,
                "box": [169.4, 110.4, 174.6, 115.6],
                "confidence": 0.86,
                "source": "dot_model",
                "status": "matched",
                "line": 1,
                "column": 2,
                "cell_index": 1,
                "slot": 1,
            },
            {
                "index": 4,
                "x": 192.0,
                "y": 128.0,
                "box": [189.4, 125.4, 194.6, 130.6],
                "confidence": 0.79,
                "source": "traditional",
                "status": "matched",
                "line": 1,
                "column": 2,
                "cell_index": 1,
                "slot": 5,
            },
        ],
        "lines": [
            {
                "line": 1,
                "text": "ba女123",
                "dot_count": 5,
                "cell_count": 2,
                "suspected_missing_slots": [4],
                "cells": [],
                "tokens": [],
            }
        ],
        "cells": [
            {
                "id": 0,
                "line": 1,
                "position": 1,
                "cell_box": [100, 100, 160, 160],
                "status": "ok",
                "suspected_missing_slots": [],
                "slots": [],
            },
            {
                "id": 1,
                "line": 1,
                "position": 2,
                "cell_box": [170, 100, 230, 160],
                "status": "suspect_missing",
                "suspected_missing_slots": [4],
                "slots": [],
            },
        ],
        "tokens": [
            {
                "index": 0,
                "kind": "syllable",
                "line": 1,
                "cells": [0],
                "labels": ["b01"],
                "pinyin": "ba",
                "tone": 1,
                "text": "ba",
                "suspicious": False,
                "reasons": [],
                "candidates": [{"char": "八"}, {"char": "把"}, {"char": "爸"}],
                "selected_char": "",
            },
            {
                "index": 1,
                "kind": "syllable",
                "line": 1,
                "cells": [1],
                "labels": ["b02"],
                "pinyin": "nv",
                "tone": 3,
                "text": "nv",
                "suspicious": True,
                "reasons": ["疑似漏点"],
                "candidates": [{"char": "女"}],
                "selected_char": "",
            },
            {
                "index": 2,
                "kind": "number",
                "line": 1,
                "cells": [2],
                "labels": ["b03"],
                "pinyin": "",
                "text": "123",
                "suspicious": False,
                "reasons": [],
                "candidates": [],
                "selected_char": "",
            },
        ],
        "outliers": [],
        "stats": {
            "dot_count": 5,
            "cell_count": 2,
            "line_count": 1,
            "suspected_missing_slots": 1,
            "suspected_missing_count": 1,
            "outliers": 0,
            "warning_count": 1,
        },
        "pinyin": "ba nv",
        "text": "ba nv 123",
    }


def make_png(width: int = 640, height: int = 480) -> bytes:
    """生成一张可用于上传的最小合法 PNG 图片字节。"""
    image = np.full((height, width, 3), 245, dtype=np.uint8)
    cv2.rectangle(image, (100, 100), (160, 160), (20, 20, 20), 2)
    ok, buffer = cv2.imencode(".png", image)
    assert ok
    return buffer.tobytes()


def _prepare_model_files(workspace: Path) -> None:
    """在临时工作区写入最小凸点模型卡（不创建权重，测试可自行决定是否可用）。"""
    model_dir = workspace / "models" / "dsbi_dots" / "braille-dots"
    model_dir.mkdir(parents=True, exist_ok=True)
    (model_dir / "model.json").write_text(
        '{"input_size": 1024, "notes": "测试模型卡", "metrics": {"threshold": {"conf_threshold": 0.25}}}',
        encoding="utf-8",
    )
    demo_dir = workspace / "models" / "dsbi_dots" / "demo"
    demo_dir.mkdir(parents=True, exist_ok=True)
    (demo_dir / "01-demo.png").write_bytes(make_png(120, 90))
    (demo_dir / "02-demo.png").write_bytes(make_png(120, 90))


class FakeDetector:
    """只用于替换模型检测器的假对象。"""

    engine_name = "fake"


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
def fake_pipeline(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """替换模型加载、识别流水线与标注图绘制，返回调用记录与模拟结果。"""
    result = sample_result()
    calls: list[dict[str, Any]] = []

    def fake_recognize(
        image_bgr: np.ndarray,
        detector: Any,
        *,
        conf_threshold: float = 0.25,
        iou_threshold: float = 0.3,
        max_detections: int = 2000,
        row_pitch: float | None = None,
        col_pitch: float | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        del kwargs
        calls.append(
            {
                "shape": tuple(image_bgr.shape),
                "detector": detector,
                "conf_threshold": conf_threshold,
                "iou_threshold": iou_threshold,
                "max_detections": max_detections,
                "row_pitch": row_pitch,
                "col_pitch": col_pitch,
            }
        )
        return copy.deepcopy(result)

    def fake_render(image_bgr: np.ndarray, result: dict[str, Any]) -> np.ndarray:
        del result
        return image_bgr.copy()

    monkeypatch.setattr(recognition.dot_runtime, "get_detector", lambda: FakeDetector())
    monkeypatch.setattr(recognition, "recognize_image", fake_recognize)
    monkeypatch.setattr(recognition, "render_annotation", fake_render)
    return {"calls": calls, "result": result}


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
