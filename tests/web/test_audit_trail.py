"""操作留痕、学生建档日期筛选与取景质量预检的接口测试。"""

from __future__ import annotations

from typing import Any

import cv2
import numpy as np
from fastapi.testclient import TestClient

from odplatform.web import db


def _create_student(
    client: TestClient,
    headers: dict[str, str],
    *,
    name: str,
    student_no: str,
    class_name: str = "三年级一班",
) -> dict[str, Any]:
    """通过接口创建学生并返回学生信息。"""
    response = client.post(
        "/api/students",
        json={
            "name": name,
            "class_name": class_name,
            "student_no": student_no,
            "note": "审计测试",
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def _logs(client: TestClient, headers: dict[str, str], **params: Any) -> dict[str, Any]:
    """查询管理员操作日志并断言成功。"""
    response = client.get("/api/system/logs", params=params, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def test_login_success_and_failure_are_logged_without_passwords(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    """登录成功、失败与改密都应留痕，且日志不得包含口令明文。"""
    bad = client.post("/api/auth/login", json={"username": "admin", "password": "wrong-secret-123"})
    assert bad.status_code == 401

    body = _logs(client, admin_headers, action="auth.", limit=100)
    actions = [item["action"] for item in body["items"]]
    assert "auth.login" in actions
    assert "auth.login_failed" in actions
    assert "auth.change_password" in actions
    serialized = str(body)
    assert "wrong-secret-123" not in serialized
    assert "Admin@123456" not in serialized
    failed = next(item for item in body["items"] if item["action"] == "auth.login_failed")
    assert failed["actor_username"] == "admin"
    assert failed["target_type"] == "user"
    assert failed["created_at"]
    assert failed["ip"]


def test_teacher_cannot_read_logs_and_admin_filters_by_actor(
    client: TestClient, admin_headers: dict[str, str], teacher: dict[str, Any]
) -> None:
    """日志仅管理员可查，并支持按动作前缀与操作者过滤。"""
    teacher_headers = teacher["headers"]
    forbidden = client.get("/api/system/logs", headers=teacher_headers)
    assert forbidden.status_code == 403

    textbooks = client.get("/api/textbooks", headers=teacher_headers)
    assert textbooks.status_code == 200
    textbook_id = textbooks.json()["items"][0]["id"]
    favorited = client.post(f"/api/textbooks/{textbook_id}/favorite", headers=teacher_headers)
    assert favorited.status_code == 200, favorited.text

    by_actor = _logs(client, admin_headers, action="textbook.favorite", actor="teacher1")
    assert by_actor["total"] == 1
    entry = by_actor["items"][0]
    assert entry["actor_username"] == "teacher1"
    assert entry["actor_role"] == "teacher"
    assert entry["target_type"] == "textbook"
    assert entry["target_id"] == str(textbook_id)


def test_student_crud_textbook_and_threshold_actions_are_logged(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    """学生、教材与阈值等写操作都应写入审计日志。"""
    student = _create_student(client, admin_headers, name="审计甲", student_no="A001")
    updated = client.patch(
        f"/api/students/{student['id']}", json={"note": "改备注"}, headers=admin_headers
    )
    assert updated.status_code == 200, updated.text

    created_book = client.post(
        "/api/textbooks",
        json={"title": "审计教材", "content": "测试内容"},
        headers=admin_headers,
    )
    assert created_book.status_code == 201, created_book.text
    book_id = created_book.json()["id"]
    patched_book = client.patch(
        f"/api/textbooks/{book_id}", json={"description": "新简介"}, headers=admin_headers
    )
    assert patched_book.status_code == 200, patched_book.text
    deleted_book = client.delete(f"/api/textbooks/{book_id}", headers=admin_headers)
    assert deleted_book.status_code == 200, deleted_book.text

    threshold = client.put(
        "/api/system/model/threshold", json={"threshold": 0.3}, headers=admin_headers
    )
    assert threshold.status_code == 200, threshold.text
    client.put("/api/system/model/threshold", json={"threshold": None}, headers=admin_headers)

    deleted = client.delete(f"/api/students/{student['id']}", headers=admin_headers)
    assert deleted.status_code == 200, deleted.text

    student_logs = _logs(client, admin_headers, action="student.", limit=50)
    student_actions = [item["action"] for item in student_logs["items"]]
    assert {"student.create", "student.update", "student.delete"} <= set(student_actions)
    assert "改备注" not in str(student_logs) or student_logs["total"] >= 3
    textbook_logs = _logs(client, admin_headers, action="textbook.", limit=50)
    textbook_actions = {item["action"] for item in textbook_logs["items"]}
    assert {"textbook.create", "textbook.update", "textbook.delete"} <= textbook_actions
    threshold_logs = _logs(client, admin_headers, action="system.threshold_update")
    assert threshold_logs["total"] == 2


def test_recognition_and_assignment_actions_are_logged(
    client: TestClient, admin_headers: dict[str, str], fake_pipeline: dict[str, Any]
) -> None:
    """识别上传、作业批改与错点增删改都应留痕。"""
    student = _create_student(client, admin_headers, name="审计乙", student_no="A002")
    uploaded = client.post(
        "/api/recognitions",
        headers=admin_headers,
        files={"file": ("page.jpg", b"fake-jpeg-bytes", "image/jpeg")},
        data={"title": "审计页", "use_textbook": "false", "student_id": str(student["id"])},
    )
    assert uploaded.status_code == 201, uploaded.text
    recognition_id = uploaded.json()["id"]

    assignment = client.post(
        "/api/assignments",
        json={
            "title": "审计作业",
            "student_id": student["id"],
            "assigned_date": "2026-12-28",
            "recognition_ids": [recognition_id],
        },
        headers=admin_headers,
    )
    assert assignment.status_code == 201, assignment.text
    assignment_id = assignment.json()["id"]
    graded = client.patch(
        f"/api/assignments/{assignment_id}/grading",
        json={"grade": "良好", "score": 88},
        headers=admin_headers,
    )
    assert graded.status_code == 200, graded.text
    error = client.post(
        f"/api/assignments/{assignment_id}/errors",
        json={"error_type": "missed", "recognition_id": recognition_id, "line_no": 1},
        headers=admin_headers,
    )
    assert error.status_code == 201, error.text
    error_id = error.json()["id"]
    patched_error = client.patch(
        f"/api/assignments/{assignment_id}/errors/{error_id}",
        json={"note": "复核"},
        headers=admin_headers,
    )
    assert patched_error.status_code == 200, patched_error.text
    removed_error = client.delete(
        f"/api/assignments/{assignment_id}/errors/{error_id}", headers=admin_headers
    )
    assert removed_error.status_code == 200, removed_error.text
    exported = client.post(
        f"/api/assignments/{assignment_id}/export",
        json={"formats": ["txt"]},
        headers=admin_headers,
    )
    assert exported.status_code in (200, 201), exported.text
    deleted = client.delete(f"/api/assignments/{assignment_id}", headers=admin_headers)
    assert deleted.status_code == 200, deleted.text

    logs = _logs(client, admin_headers, limit=200)
    actions = {item["action"] for item in logs["items"]}
    expected = {
        "recognition.create",
        "assignment.create",
        "assignment.grading_update",
        "grading_error.create",
        "grading_error.update",
        "grading_error.delete",
        "assignment.export",
        "assignment.delete",
    }
    assert expected <= actions
    export_entry = next(item for item in logs["items"] if item["action"] == "assignment.export")
    assert export_entry["target_type"] == "export"
    assert export_entry["target_id"] == str(exported.json()["id"])


def test_student_created_date_filter_is_inclusive_and_validated(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    """学生列表支持按建档日期闭区间筛选，并拒绝非法日期与颠倒区间。"""
    first = _create_student(client, admin_headers, name="建档一号", student_no="D001")
    second = _create_student(client, admin_headers, name="建档二号", student_no="D002")
    third = _create_student(client, admin_headers, name="建档三号", student_no="D003")
    timestamps = {
        first["id"]: "2026-11-01 04:00:00+00:00",
        second["id"]: "2026-12-05 04:00:00+00:00",
        third["id"]: "2026-12-20 04:00:00+00:00",
    }
    with db.db_session() as connection:
        for student_id, created_at in timestamps.items():
            connection.execute(
                "UPDATE students SET created_at = ? WHERE id = ?", (created_at, student_id)
            )

    def names(**params: Any) -> list[str]:
        response = client.get("/api/students", params=params, headers=admin_headers)
        assert response.status_code == 200, response.text
        return [item["name"] for item in response.json()["items"]]

    assert names(created_from="2026-11-15", created_to="2026-12-10") == ["建档二号"]
    assert names(created_from="2026-12-05", created_to="2026-12-20") == [
        "建档三号",
        "建档二号",
    ]
    assert names(created_from="2026-11-01", created_to="2026-11-01") == ["建档一号"]
    assert names(created_to="2026-11-30") == ["建档一号"]
    assert names(created_from="2026-12-06") == ["建档三号"]
    assert names(created_from="  ") == names()

    bad_format = client.get(
        "/api/students", params={"created_from": "2026-13-01"}, headers=admin_headers
    )
    assert bad_format.status_code == 400
    assert "建档开始日期" in bad_format.text
    reversed_range = client.get(
        "/api/students",
        params={"created_from": "2026-12-10", "created_to": "2026-12-01"},
        headers=admin_headers,
    )
    assert reversed_range.status_code == 400
    assert "不能晚于" in reversed_range.text


def test_blank_upload_is_rejected_by_framing_preflight(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    """几乎空白的纸面应在进入检测前被拒绝并给出可操作的提示。"""
    rng = np.random.default_rng(3)
    blank = np.full((900, 700, 3), 205, dtype=np.float32)
    blank += rng.normal(0.0, 2.0, (900, 700, 1)).astype(np.float32)
    blank = np.clip(blank, 0, 255).astype(np.uint8)
    ok, buffer = cv2.imencode(".png", blank)
    assert ok
    response = client.post(
        "/api/recognitions",
        headers=admin_headers,
        files={"file": ("blank.png", buffer.tobytes(), "image/png")},
        data={"title": "空白页", "use_textbook": "false"},
    )
    assert response.status_code == 422, response.text
    assert "画面几乎空白" in response.text
    with db.db_session() as connection:
        count = connection.execute("SELECT COUNT(*) AS total FROM recognitions").fetchone()
    assert int(count["total"]) == 0
