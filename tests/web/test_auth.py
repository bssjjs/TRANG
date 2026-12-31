"""认证、初始改密与账号权限的接口测试。"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_health_is_public_and_ready_endpoints_require_auth(client: TestClient) -> None:
    """健康检查无需登录，业务接口未带令牌返回 401。"""
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    for path in (
        "/api/recognitions",
        "/api/system/settings",
        "/api/system/model",
        "/api/system/logs",
    ):
        response = client.get(path)
        assert response.status_code == 401
        assert response.json()["code"] == "authentication_error"


def test_default_admin_must_change_password_before_using_apis(client: TestClient) -> None:
    """默认管理员首次登录后必须改密，改密后旧令牌立即失效。"""
    response = client.post("/api/auth/login", json={"username": "admin", "password": "Admin@12345"})
    assert response.status_code == 200
    data = response.json()
    assert data["user"]["must_change_password"] is True
    old_headers = _bearer(data["access_token"])
    blocked = client.get("/api/recognitions", headers=old_headers)
    assert blocked.status_code == 403
    assert blocked.json()["code"] == "password_change_required"

    weak = client.post(
        "/api/auth/change-password",
        json={"old_password": "Admin@12345", "new_password": "short"},
        headers=old_headers,
    )
    assert weak.status_code == 422
    assert "至少需要 8 字节" in weak.json()["detail"]

    changed = client.post(
        "/api/auth/change-password",
        json={"old_password": "Admin@12345", "new_password": "Admin@12345678"},
        headers=old_headers,
    )
    assert changed.status_code == 200
    new_headers = _bearer(changed.json()["access_token"])
    assert changed.json()["user"]["must_change_password"] is False

    assert client.get("/api/recognitions", headers=old_headers).status_code == 401
    assert client.get("/api/recognitions", headers=new_headers).status_code == 200
    assert client.get("/api/auth/me", headers=new_headers).json()["user"]["username"] == "admin"


def test_logout_invalidates_all_tokens(client: TestClient, admin_headers: dict[str, str]) -> None:
    """退出后当前账号已签发的令牌全部失效。"""
    assert client.get("/api/auth/me", headers=admin_headers).status_code == 200
    logged_out = client.post("/api/auth/logout", headers=admin_headers)
    assert logged_out.status_code == 200
    assert logged_out.json() == {"logged_out": True}
    assert client.get("/api/auth/me", headers=admin_headers).status_code == 401


def test_teacher_cannot_manage_users_but_admin_can(
    client: TestClient,
    admin_headers: dict[str, str],
    teacher: dict[str, Any],
) -> None:
    """教师无法访问账号管理，管理员可创建、修改与重置账号。"""
    teacher_headers = teacher["headers"]
    forbidden = client.get("/api/users", headers=teacher_headers)
    assert forbidden.status_code == 403
    assert forbidden.json()["code"] == "forbidden"

    users = client.get("/api/users", headers=admin_headers)
    assert users.status_code == 200
    assert users.json()["total"] == 2
    assert all("password_hash" not in item for item in users.json()["items"])

    created = client.post(
        "/api/users",
        json={"username": "teacher2", "display_name": "李老师", "role": "teacher"},
        headers=admin_headers,
    )
    assert created.status_code == 201
    assert len(created.json()["initial_password"]) >= 8
    new_user_id = created.json()["user"]["id"]

    reset = client.post(
        f"/api/users/{new_user_id}/reset-password",
        json={"password": "Reset@123456"},
        headers=admin_headers,
    )
    assert reset.status_code == 200
    assert reset.json()["user"]["must_change_password"] is True

    disabled = client.patch(
        f"/api/users/{teacher['user']['id']}",
        json={"is_active": False},
        headers=admin_headers,
    )
    assert disabled.status_code == 200
    assert disabled.json()["user"]["is_active"] is False
    stale = client.get("/api/recognitions", headers=teacher_headers)
    assert stale.status_code == 403
    assert stale.json()["code"] == "forbidden"


def test_validation_error_is_localized_and_extra_fields_are_rejected(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    """请求体多余字段返回统一的中文校验错误。"""
    response = client.post(
        "/api/users",
        json={
            "username": "teacher3",
            "display_name": "赵老师",
            "role": "teacher",
            "unexpected": 1,
        },
        headers=admin_headers,
    )
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "validation_error"
    assert body["detail"] == "请求参数不合法"
    assert body["details"]
    assert any(item["field"] == "unexpected" for item in body["details"])


def test_teacher_can_use_recognitions_but_not_admin_system_logs(
    client: TestClient, teacher: dict[str, Any]
) -> None:
    """教师改密后可访问业务接口，初始密码不能再登录。"""
    teacher_headers = teacher["headers"]
    assert client.get("/api/recognitions", headers=teacher_headers).status_code == 200
    assert client.get("/api/system/settings", headers=teacher_headers).status_code == 200
    denied = client.get("/api/system/logs", headers=teacher_headers)
    assert denied.status_code == 403

    login_response = client.post(
        "/api/auth/login",
        json={"username": teacher["username"], "password": teacher["temporary_password"]},
    )
    assert login_response.status_code == 401
    assert login_response.json()["code"] == "authentication_error"
