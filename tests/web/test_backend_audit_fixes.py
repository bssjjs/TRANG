"""后端审计修复回归测试：学生删除引用、作业日期、错点行号、阈值范围、批改读取与姓名校验。"""

from __future__ import annotations

import sqlite3
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odplatform.web import db, model_info
from odplatform.web.errors import InvalidInputError


def _count_rows(sql: str, params: tuple[Any, ...] = ()) -> int:
    """查询单行 COUNT 结果。"""
    with db.db_session() as connection:
        row = connection.execute(sql, params).fetchone()
    return int(row["total"]) if row else 0


def _fetch_row(sql: str, params: tuple[Any, ...] = ()) -> sqlite3.Row | None:
    """查询单条记录。"""
    with db.db_session() as connection:
        return connection.execute(sql, params).fetchone()


def _create_student(
    client: TestClient,
    headers: dict[str, str],
    *,
    name: str = "小明",
    class_name: str = "三年级一班",
    student_no: str = "2026001",
) -> dict[str, Any]:
    """创建学生并返回接口结果。"""
    response = client.post(
        "/api/students",
        json={"name": name, "class_name": class_name, "student_no": student_no},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def _upload_recognition(
    client: TestClient,
    headers: dict[str, str],
    *,
    student_id: int | None = None,
    title: str = "识别页",
    threshold: str | None = None,
) -> dict[str, Any]:
    """上传模拟图片并返回识别记录。"""
    data: dict[str, Any] = {"title": title, "use_textbook": "false"}
    if student_id is not None:
        data["student_id"] = str(student_id)
    if threshold is not None:
        data["threshold"] = threshold
    response = client.post(
        "/api/recognitions",
        headers=headers,
        files={"file": ("page.jpg", b"fake-jpeg-bytes", "image/jpeg")},
        data=data,
    )
    assert response.status_code == 201, response.text
    return response.json()


def _post_assignment(
    client: TestClient,
    headers: dict[str, str],
    *,
    student_id: int,
    recognition_ids: list[int],
    **overrides: Any,
) -> Any:
    """提交创建作业请求，可用关键字覆盖默认字段。"""
    payload: dict[str, Any] = {
        "title": "第一课作业",
        "student_id": student_id,
        "assigned_date": "2026-12-29",
        "due_date": "2027-01-05",
        "recognition_ids": list(recognition_ids),
    }
    payload.update(overrides)
    return client.post("/api/assignments", json=payload, headers=headers)


def test_delete_student_blocked_by_recognitions_and_assignments(
    client: TestClient,
    admin_headers: dict[str, str],
    fake_pipeline: dict[str, Any],
) -> None:
    """有识别记录或作业的学生不能删除，引用记录的归属保持不变。"""
    student = _create_student(client, admin_headers, name="仅识别")
    page = _upload_recognition(client, admin_headers, student_id=student["id"], title="识别页")

    blocked = client.delete(f"/api/students/{student['id']}", headers=admin_headers)
    assert blocked.status_code == 409
    body = blocked.json()
    assert body["code"] == "conflict"
    assert "识别记录" in body["detail"]
    assert body["hint"]
    recognition = client.get(f"/api/recognitions/{page['id']}", headers=admin_headers)
    assert recognition.status_code == 200
    assert recognition.json()["student"]["id"] == student["id"]

    assignment = _post_assignment(
        client,
        admin_headers,
        student_id=student["id"],
        recognition_ids=[page["id"]],
    )
    assert assignment.status_code == 201, assignment.text
    both = client.delete(f"/api/students/{student['id']}", headers=admin_headers)
    assert both.status_code == 409
    detail = both.json()["detail"]
    assert "1 份作业" in detail
    assert "1 条识别记录" in detail
    assert "识别记录" in detail and "作业" in detail

    assignment_id = assignment.json()["id"]
    with db.db_session() as connection:
        connection.execute("DELETE FROM assignment_pages WHERE assignment_id = ?", (assignment_id,))
        connection.execute("DELETE FROM assignments WHERE id = ?", (assignment_id,))
        connection.execute("DELETE FROM recognitions WHERE id = ?", (page["id"],))
        connection.commit()
    removed = client.delete(f"/api/students/{student['id']}", headers=admin_headers)
    assert removed.status_code == 200
    assert removed.json() == {"deleted": True, "id": student["id"]}


def test_assignment_dates_are_normalized_and_validated(
    client: TestClient,
    admin_headers: dict[str, str],
    fake_pipeline: dict[str, Any],
) -> None:
    """作业日期只接受真实存在的 YYYY-MM-DD，入库、比较和返回均用规范值。"""
    student = _create_student(client, admin_headers, name="日期学生", student_no="2026002")
    page = _upload_recognition(client, admin_headers, student_id=student["id"], title="日期页")
    before = _count_rows("SELECT COUNT(*) AS total FROM assignments")

    invalid_cases = [
        ("assigned_date", "20260105", "布置日期", "YYYY-MM-DD 格式"),
        ("assigned_date", "2026-1-5", "布置日期", "YYYY-MM-DD 格式"),
        ("assigned_date", "2026-02-30", "布置日期", "不是有效的 YYYY-MM-DD 日期"),
        ("assigned_date", "2026-13-01", "布置日期", "不是有效的 YYYY-MM-DD 日期"),
        ("assigned_date", "2026-12-29T00:00:00", "布置日期", "YYYY-MM-DD 格式"),
        ("assigned_date", "abc", "布置日期", "YYYY-MM-DD 格式"),
        ("assigned_date", "   ", "布置日期", "不能为空"),
        ("assigned_date", "", "布置日期", "不能为空"),
        ("due_date", "20270105", "截止日期", "YYYY-MM-DD 格式"),
        ("due_date", "2027-1-5", "截止日期", "YYYY-MM-DD 格式"),
        ("due_date", "2027-02-30", "截止日期", "不是有效的 YYYY-MM-DD 日期"),
    ]
    for field, value, label, expected_text in invalid_cases:
        response = _post_assignment(
            client,
            admin_headers,
            student_id=student["id"],
            recognition_ids=[page["id"]],
            **{field: value},
        )
        assert response.status_code == 422, (field, value, response.text)
        body = response.json()
        assert body["code"] == "invalid_input"
        assert label in body["detail"]
        assert expected_text in body["detail"]
        if expected_text != "不能为空":
            assert body["hint"]

    missing = client.post(
        "/api/assignments",
        json={
            "title": "缺少布置日期",
            "student_id": student["id"],
            "due_date": "2027-01-05",
            "recognition_ids": [page["id"]],
        },
        headers=admin_headers,
    )
    assert missing.status_code == 422
    missing_body = missing.json()
    assert missing_body["code"] == "invalid_input"
    assert "布置日期不能为空" in missing_body["detail"]
    assert _count_rows("SELECT COUNT(*) AS total FROM assignments") == before

    reversed_dates = _post_assignment(
        client,
        admin_headers,
        student_id=student["id"],
        recognition_ids=[page["id"]],
        assigned_date="2027-01-05",
        due_date="2027-01-04",
    )
    assert reversed_dates.status_code == 422
    assert "截止日期不能早于布置日期" in reversed_dates.json()["detail"]

    blank_due = _post_assignment(
        client,
        admin_headers,
        student_id=student["id"],
        recognition_ids=[page["id"]],
        title="未设截止日期",
        due_date="   ",
    )
    assert blank_due.status_code == 201, blank_due.text
    assert blank_due.json()["due_date"] is None

    created = _post_assignment(
        client,
        admin_headers,
        student_id=student["id"],
        recognition_ids=[page["id"]],
        title="规范日期",
        assigned_date=" 2026-12-29 ",
        due_date=" 2027-01-05 ",
    )
    assert created.status_code == 201, created.text
    created_body = created.json()
    assignment_id = created_body["id"]
    assert created_body["assigned_date"] == "2026-12-29"
    assert created_body["due_date"] == "2027-01-05"
    row = _fetch_row(
        "SELECT assigned_date, due_date FROM assignments WHERE id = ?", (assignment_id,)
    )
    assert row is not None
    assert (row["assigned_date"], row["due_date"]) == ("2026-12-29", "2027-01-05")

    same_day = _post_assignment(
        client,
        admin_headers,
        student_id=student["id"],
        recognition_ids=[page["id"]],
        title="当天截止",
        assigned_date="2027-02-01",
        due_date="2027-02-01",
    )
    assert same_day.status_code == 201, same_day.text
    assert same_day.json()["due_date"] == "2027-02-01"

    listed = client.get(
        "/api/assignments",
        params={"date_from": "2026-12-29", "date_to": "2026-12-29"},
        headers=admin_headers,
    )
    assert listed.status_code == 200
    listed_items = listed.json()["items"]
    assert [item["assigned_date"] for item in listed_items] == ["2026-12-29", "2026-12-29"]
    assert any(item["id"] == assignment_id for item in listed_items)
    detail = client.get(f"/api/assignments/{assignment_id}", headers=admin_headers)
    assert detail.status_code == 200
    assert detail.json()["assigned_date"] == "2026-12-29"
    assert detail.json()["due_date"] == "2027-01-05"

    bad_update = client.patch(
        f"/api/assignments/{assignment_id}",
        json={"assigned_date": "20261230"},
        headers=admin_headers,
    )
    assert bad_update.status_code == 422
    assert bad_update.json()["code"] == "invalid_input"
    assert "布置日期" in bad_update.json()["detail"]
    assert bad_update.json()["hint"]
    bad_order = client.patch(
        f"/api/assignments/{assignment_id}",
        json={"due_date": "2026-12-28"},
        headers=admin_headers,
    )
    assert bad_order.status_code == 422
    assert "截止日期不能早于布置日期" in bad_order.json()["detail"]
    updated = client.patch(
        f"/api/assignments/{assignment_id}",
        json={"due_date": "2026-12-29"},
        headers=admin_headers,
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["assigned_date"] == "2026-12-29"
    assert updated.json()["due_date"] == "2026-12-29"

    # 历史非规范日期在读取与更新比较时也按规范值处理。
    with db.db_session() as connection:
        connection.execute(
            "UPDATE assignments SET assigned_date = ?, due_date = ? WHERE id = ?",
            ("20260105", "20270105", assignment_id),
        )
        connection.commit()
    legacy_detail = client.get(f"/api/assignments/{assignment_id}", headers=admin_headers)
    assert legacy_detail.status_code == 200
    assert legacy_detail.json()["assigned_date"] == "2026-01-05"
    assert legacy_detail.json()["due_date"] == "2027-01-05"
    legacy_list = client.get("/api/assignments", headers=admin_headers).json()["items"]
    legacy_item = next(item for item in legacy_list if item["id"] == assignment_id)
    assert (legacy_item["assigned_date"], legacy_item["due_date"]) == ("2026-01-05", "2027-01-05")
    compared = client.patch(
        f"/api/assignments/{assignment_id}",
        json={"due_date": "2026-01-04"},
        headers=admin_headers,
    )
    assert compared.status_code == 422
    assert "截止日期不能早于布置日期" in compared.json()["detail"]


def test_grading_error_line_numbers_require_valid_recognition_line(
    client: TestClient,
    admin_headers: dict[str, str],
    fake_pipeline: dict[str, Any],
) -> None:
    """错点行号必须带识别页，且落在该识别记录转写结果的实际行号内。"""
    student = _create_student(client, admin_headers, name="错点学生", student_no="2026003")
    first = _upload_recognition(client, admin_headers, student_id=student["id"], title="第一页")
    second = _upload_recognition(client, admin_headers, student_id=student["id"], title="第二页")
    third = _upload_recognition(client, admin_headers, student_id=student["id"], title="第三页")
    assignment = _post_assignment(
        client,
        admin_headers,
        student_id=student["id"],
        recognition_ids=[first["id"], second["id"], third["id"]],
    )
    assert assignment.status_code == 201, assignment.text
    errors_url = f"/api/assignments/{assignment.json()['id']}/errors"

    orphan = client.post(
        errors_url, json={"error_type": "missed", "line_no": 1}, headers=admin_headers
    )
    assert orphan.status_code == 422
    orphan_body = orphan.json()
    assert orphan_body["code"] == "invalid_input"
    assert "行号" in orphan_body["detail"]
    assert "识别页" in orphan_body["detail"]
    assert orphan_body["hint"]

    out_of_range = client.post(
        errors_url,
        json={"error_type": "missed", "recognition_id": first["id"], "line_no": 3},
        headers=admin_headers,
    )
    assert out_of_range.status_code == 422
    out_body = out_of_range.json()
    assert out_body["code"] == "invalid_input"
    assert "行号 3" in out_body["detail"]
    assert "超出" in out_body["detail"]
    assert "1、2" in out_body["hint"]

    valid = client.post(
        errors_url,
        json={
            "error_type": "missed",
            "recognition_id": first["id"],
            "line_no": 2,
            "expected": "鸟",
            "actual": "乌",
        },
        headers=admin_headers,
    )
    assert valid.status_code == 201, valid.text
    valid_body = valid.json()
    assert valid_body["recognition_id"] == first["id"]
    assert valid_body["line_no"] == 2

    for raw_result in (
        None,
        "not-json",
        '{"lines": null}',
        '{"lines": [{"text": "缺少行号"}]}',
        '{"lines": []}',
    ):
        with db.db_session() as connection:
            connection.execute(
                "UPDATE recognitions SET result_json = ? WHERE id = ?",
                (raw_result, second["id"]),
            )
            connection.commit()
        no_lines = client.post(
            errors_url,
            json={"error_type": "missed", "recognition_id": second["id"], "line_no": 1},
            headers=admin_headers,
        )
        assert no_lines.status_code == 422, raw_result
        no_lines_body = no_lines.json()
        assert no_lines_body["code"] == "invalid_input"
        assert "转写行号" in no_lines_body["detail"]
        assert "识别页" in no_lines_body["detail"]
        assert no_lines_body["hint"]

    page_level = client.post(
        errors_url,
        json={"error_type": "missing", "recognition_id": second["id"], "note": "整页漏交"},
        headers=admin_headers,
    )
    assert page_level.status_code == 201, page_level.text
    assert page_level.json()["line_no"] is None
    assert page_level.json()["recognition_id"] == second["id"]

    error_id = valid_body["id"]
    error_url = f"{errors_url}/{error_id}"
    drop_page = client.patch(error_url, json={"recognition_id": None}, headers=admin_headers)
    assert drop_page.status_code == 422
    assert drop_page.json()["code"] == "invalid_input"
    assert "行号" in drop_page.json()["detail"]
    assert drop_page.json()["hint"]

    moved_line = client.patch(error_url, json={"line_no": 3}, headers=admin_headers)
    assert moved_line.status_code == 422
    assert moved_line.json()["code"] == "invalid_input"
    assert "行号 3" in moved_line.json()["detail"]
    assert moved_line.json()["hint"]

    moved_page = client.patch(
        error_url,
        json={"recognition_id": third["id"], "line_no": 3},
        headers=admin_headers,
    )
    assert moved_page.status_code == 422
    assert "超出" in moved_page.json()["detail"]
    assert "1、2" in moved_page.json()["hint"]

    unchanged = client.get(
        f"/api/assignments/{assignment.json()['id']}", headers=admin_headers
    ).json()["errors"]
    assert len(unchanged) == 2
    stored = next(error for error in unchanged if error["id"] == error_id)
    assert stored["recognition_id"] == first["id"]
    assert stored["line_no"] == 2

    moved = client.patch(error_url, json={"recognition_id": third["id"]}, headers=admin_headers)
    assert moved.status_code == 200, moved.text
    assert moved.json()["recognition_id"] == third["id"]
    assert moved.json()["line_no"] == 2

    cleared = client.patch(
        error_url, json={"recognition_id": None, "line_no": None}, headers=admin_headers
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["recognition_id"] is None
    assert cleared.json()["line_no"] is None


def test_threshold_range_shared_between_settings_and_upload(
    client: TestClient,
    admin_headers: dict[str, str],
    fake_pipeline: dict[str, Any],
) -> None:
    """识别阈值在设置、上传与重识别中统一使用 [0.0001, 1] 区间。"""
    assert model_info.THRESHOLD_MIN == 0.0001
    assert model_info.THRESHOLD_MAX == 1.0

    lowered = client.put(
        "/api/system/model/threshold", json={"threshold": 0.0001}, headers=admin_headers
    )
    assert lowered.status_code == 200, lowered.text
    threshold = lowered.json()["threshold"]
    assert threshold["override"] == 0.0001
    assert threshold["effective"] == 0.0001
    assert threshold["is_overridden"] is True

    with_setting = _upload_recognition(client, admin_headers, title="使用设置下界")
    assert with_setting["threshold"] == 0.0001
    assert fake_pipeline["calls"][-1]["threshold"] == 0.0001

    with_upper = _upload_recognition(client, admin_headers, title="使用显式上界", threshold="1")
    assert with_upper["threshold"] == 1.0
    assert fake_pipeline["calls"][-1]["threshold"] == 1.0

    for bad in (0.00009, 0, -0.1, 1.0001, 2):
        response = client.put(
            "/api/system/model/threshold", json={"threshold": bad}, headers=admin_headers
        )
        assert response.status_code == 422, (bad, response.text)
    unchanged = client.get("/api/system/model", headers=admin_headers)
    assert unchanged.status_code == 200
    assert unchanged.json()["threshold"]["override"] == 0.0001

    reset = client.put(
        "/api/system/model/threshold", json={"threshold": None}, headers=admin_headers
    )
    assert reset.status_code == 200, reset.text
    reset_threshold = reset.json()["threshold"]
    assert reset_threshold["override"] is None
    assert reset_threshold["is_overridden"] is False
    selected = reset_threshold["selected"]
    assert reset_threshold["effective"] == selected

    with_default = _upload_recognition(client, admin_headers, title="使用模型卡默认")
    assert with_default["threshold"] == selected
    assert fake_pipeline["calls"][-1]["threshold"] == selected

    before = client.get("/api/recognitions", headers=admin_headers).json()["total"]
    for raw in ("0.00009", "0", "-0.1", "1.0001", "2"):
        response = client.post(
            "/api/recognitions",
            headers=admin_headers,
            files={"file": ("bad-threshold.jpg", b"fake-jpeg-bytes", "image/jpeg")},
            data={"title": "越界阈值", "use_textbook": "false", "threshold": raw},
        )
        assert response.status_code == 422, (raw, response.text)
        body = response.json()
        assert body["code"] == "invalid_input"
        assert "0.0001" in body["detail"] and "1" in body["detail"]
        assert body["hint"]
    after = client.get("/api/recognitions", headers=admin_headers).json()["total"]
    assert after == before

    with db.db_session() as connection:
        for bad in (0.00009, 0.0, -1.0, 1.0001, float("nan"), float("inf")):
            with pytest.raises(InvalidInputError) as excinfo:
                model_info.resolve_threshold(connection, bad)
            assert "0.0001" in excinfo.value.message
            assert excinfo.value.hint
        assert model_info.resolve_threshold(connection, 0.0001) == (0.0001, "request")
        assert model_info.resolve_threshold(connection, 1.0) == (1.0, "request")
    with pytest.raises(InvalidInputError):
        model_info.set_threshold(0.00009)

    source = _upload_recognition(client, admin_headers, title="重识别底图")
    rerun_ok = client.post(
        f"/api/recognitions/{source['id']}/rerun",
        json={"threshold": 0.0001, "use_textbook": False},
        headers=admin_headers,
    )
    assert rerun_ok.status_code == 201, rerun_ok.text
    assert rerun_ok.json()["threshold"] == 0.0001
    assert fake_pipeline["calls"][-1]["threshold"] == 0.0001

    rerun_upper = client.post(
        f"/api/recognitions/{source['id']}/rerun",
        json={"threshold": 1.0, "use_textbook": False},
        headers=admin_headers,
    )
    assert rerun_upper.status_code == 201, rerun_upper.text
    assert rerun_upper.json()["threshold"] == 1.0
    assert fake_pipeline["calls"][-1]["threshold"] == 1.0

    for bad in (0.00009, 0, 1.0001):
        rerun_bad = client.post(
            f"/api/recognitions/{source['id']}/rerun",
            json={"threshold": bad, "use_textbook": False},
            headers=admin_headers,
        )
        assert rerun_bad.status_code == 422, (bad, rerun_bad.text)


def test_grading_read_has_no_side_effect_and_first_write_creates_row(
    client: TestClient,
    admin_headers: dict[str, str],
    fake_pipeline: dict[str, Any],
) -> None:
    """读取批改不写库；首次批改写入或开始批改时才创建评分记录。"""
    student = _create_student(client, admin_headers, name="批改学生", student_no="2026004")
    first_page = _upload_recognition(client, admin_headers, student_id=student["id"], title="页一")
    second_page = _upload_recognition(client, admin_headers, student_id=student["id"], title="页二")
    first = _post_assignment(
        client,
        admin_headers,
        student_id=student["id"],
        recognition_ids=[first_page["id"]],
        title="批改作业一",
    )
    assert first.status_code == 201, first.text
    second = _post_assignment(
        client,
        admin_headers,
        student_id=student["id"],
        recognition_ids=[second_page["id"]],
        title="批改作业二",
        assigned_date="2026-12-30",
    )
    assert second.status_code == 201, second.text
    first_id = first.json()["id"]
    second_id = second.json()["id"]
    with db.db_session() as connection:
        connection.execute(
            "DELETE FROM gradings WHERE assignment_id IN (?, ?)", (first_id, second_id)
        )
        connection.commit()
    count_sql = "SELECT COUNT(*) AS total FROM gradings WHERE assignment_id = ?"
    assert _count_rows(count_sql, (first_id,)) == 0
    assert _count_rows(count_sql, (second_id,)) == 0

    listed = client.get("/api/assignments", headers=admin_headers)
    assert listed.status_code == 200
    item = next(entry for entry in listed.json()["items"] if entry["id"] == first_id)
    assert item["grading"]["grading_status"] == "ungraded"
    detail = client.get(f"/api/assignments/{first_id}", headers=admin_headers)
    assert detail.status_code == 200
    assert detail.json()["grading"]["grading_status"] == "ungraded"
    assert detail.json()["grading"]["updated_at"] is None
    assert _count_rows(count_sql, (first_id,)) == 0

    graded = client.patch(
        f"/api/assignments/{first_id}/grading",
        json={"grade": "良好", "score": 88},
        headers=admin_headers,
    )
    assert graded.status_code == 200, graded.text
    grading = graded.json()["grading"]
    assert grading["grade"] == "良好"
    assert grading["score"] == 88
    assert grading["grading_status"] == "graded"
    assert _count_rows(count_sql, (first_id,)) == 1

    error_response = client.post(
        f"/api/assignments/{second_id}/errors",
        json={"error_type": "missing", "note": "整页缺失"},
        headers=admin_headers,
    )
    assert error_response.status_code == 201, error_response.text
    second_detail = client.get(f"/api/assignments/{second_id}", headers=admin_headers)
    assert second_detail.status_code == 200
    assert second_detail.json()["grading"]["grading_status"] == "in_progress"
    assert _count_rows(count_sql, (second_id,)) == 1


def test_display_name_is_trimmed_and_rejects_whitespace(
    client: TestClient,
    admin_headers: dict[str, str],
) -> None:
    """账号姓名与学生姓名去除首尾空白后必须非空，合法值保存规范文本。"""
    for raw_name in ("   ", "\u3000 \t"):
        rejected = client.post(
            "/api/users",
            json={"username": "space_user", "display_name": raw_name, "role": "teacher"},
            headers=admin_headers,
        )
        assert rejected.status_code == 422
        body = rejected.json()
        assert body["code"] == "invalid_input"
        assert body["detail"] == "姓名不能为空"
        assert body["hint"]
    users = client.get("/api/users", headers=admin_headers).json()["items"]
    assert all(user["username"] != "space_user" for user in users)

    created = client.post(
        "/api/users",
        json={"username": "teacher_trim", "display_name": "  王老师  ", "role": "teacher"},
        headers=admin_headers,
    )
    assert created.status_code == 201, created.text
    teacher = created.json()["user"]
    assert teacher["display_name"] == "王老师"

    bad_update = client.patch(
        f"/api/users/{teacher['id']}", json={"display_name": "   "}, headers=admin_headers
    )
    assert bad_update.status_code == 422
    assert bad_update.json()["code"] == "invalid_input"
    assert bad_update.json()["detail"] == "姓名不能为空"
    assert bad_update.json()["hint"]
    unchanged = client.get(f"/api/users/{teacher['id']}", headers=admin_headers)
    assert unchanged.status_code == 200
    assert unchanged.json()["user"]["display_name"] == "王老师"

    fixed = client.patch(
        f"/api/users/{teacher['id']}", json={"display_name": " 李老师 "}, headers=admin_headers
    )
    assert fixed.status_code == 200, fixed.text
    assert fixed.json()["user"]["display_name"] == "李老师"

    rejected_student = client.post(
        "/api/students",
        json={"name": "   ", "class_name": "三年级一班"},
        headers=admin_headers,
    )
    assert rejected_student.status_code == 422
    student_body = rejected_student.json()
    assert student_body["code"] == "invalid_input"
    assert "学生姓名不能为空" in student_body["detail"]

    student = _create_student(
        client, admin_headers, name=" 小 明 ", class_name="三年级二班", student_no="2026005"
    )
    assert student["name"] == "小 明"
    bad_student_update = client.patch(
        f"/api/students/{student['id']}", json={"name": "   "}, headers=admin_headers
    )
    assert bad_student_update.status_code == 422
    assert "学生姓名不能为空" in bad_student_update.json()["detail"]
    student_detail = client.get(f"/api/students/{student['id']}", headers=admin_headers)
    assert student_detail.status_code == 200
    assert student_detail.json()["name"] == "小 明"
