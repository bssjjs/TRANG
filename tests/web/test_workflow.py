"""学生、教材、识别、作业批改、统计与导出的端到端接口测试。"""

from __future__ import annotations

import io
import zipfile
from typing import Any

from fastapi.testclient import TestClient


def _create_student(
    client: TestClient,
    headers: dict[str, str],
    *,
    name: str = "小明",
    class_name: str = "三年级一班",
) -> dict[str, Any]:
    response = client.post(
        "/api/students",
        json={"name": name, "class_name": class_name, "student_no": "2026001", "note": "测试学生"},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def _upload_recognition(
    client: TestClient,
    headers: dict[str, str],
    *,
    student_id: int | None = None,
    title: str = "第一页",
    threshold: float | None = None,
    filename: str = "page.jpg",
) -> dict[str, Any]:
    data: dict[str, Any] = {"title": title, "use_textbook": "false"}
    if student_id is not None:
        data["student_id"] = str(student_id)
    if threshold is not None:
        data["threshold"] = str(threshold)
    response = client.post(
        "/api/recognitions",
        headers=headers,
        files={"file": (filename, b"fake-jpeg-bytes", "image/jpeg")},
        data=data,
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_student_crud_search_and_duplicate_conflict(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    """学生可以检索、修改、删除，同班重名返回 409。"""
    student = _create_student(client, admin_headers)
    student_id = student["id"]
    assert student["name"] == "小明"
    assert student["class_name"] == "三年级一班"

    duplicate = client.post(
        "/api/students",
        json={"name": "小明", "class_name": "三年级一班"},
        headers=admin_headers,
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["code"] == "conflict"

    other_class = client.post(
        "/api/students",
        json={"name": "小明", "class_name": "三年级二班"},
        headers=admin_headers,
    )
    assert other_class.status_code == 201

    listed = client.get("/api/students", params={"q": "2026001"}, headers=admin_headers)
    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    assert listed.json()["items"][0]["id"] == student_id

    updated = client.patch(
        f"/api/students/{student_id}",
        json={"name": "小明明", "class_name": "三年级三班"},
        headers=admin_headers,
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "小明明"
    assert updated.json()["class_name"] == "三年级三班"

    deleted = client.delete(f"/api/students/{student_id}", headers=admin_headers)
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True, "id": student_id}
    assert client.get(f"/api/students/{student_id}", headers=admin_headers).status_code == 404


def test_textbook_library_permissions_and_favorites(
    client: TestClient,
    admin_headers: dict[str, str],
    teacher: dict[str, Any],
) -> None:
    """管理员维护教材，教师只读并收藏；停用教材对教师不可见。"""
    teacher_headers = teacher["headers"]

    reference = client.get("/api/textbooks/reference", headers=teacher_headers)
    assert reference.status_code == 200
    assert reference.json()["total"] > 0
    assert {"items", "total"} <= set(reference.json())

    forbidden = client.post(
        "/api/textbooks",
        json={"title": "教师不能建", "content": "内容"},
        headers=teacher_headers,
    )
    assert forbidden.status_code == 403

    created = client.post(
        "/api/textbooks",
        json={
            "title": "我爱这土地",
            "description": "示例课文",
            "content": "假如我是一只鸟，我也应该用嘶哑的喉咙歌唱。",
        },
        headers=admin_headers,
    )
    assert created.status_code == 201, created.text
    textbook = created.json()
    textbook_id = textbook["id"]
    assert textbook["title"] == "我爱这土地"

    found = client.get("/api/textbooks", params={"q": "土地"}, headers=teacher_headers)
    assert found.status_code == 200
    assert found.json()["total"] == 1

    favorite = client.post(f"/api/textbooks/{textbook_id}/favorite", headers=teacher_headers)
    assert favorite.status_code == 200
    assert favorite.json()["favorite"] is True
    favorite_only = client.get(
        "/api/textbooks", params={"favorite_only": "true"}, headers=teacher_headers
    )
    assert [item["id"] for item in favorite_only.json()["items"]] == [textbook_id]

    updated = client.patch(
        f"/api/textbooks/{textbook_id}",
        json={"is_active": False, "description": "已停用"},
        headers=admin_headers,
    )
    assert updated.status_code == 200
    assert updated.json()["is_active"] is False
    teacher_list = client.get("/api/textbooks", headers=teacher_headers).json()
    assert all(item["id"] != textbook_id for item in teacher_list["items"])
    hidden_attempt = client.get(
        "/api/textbooks", params={"include_inactive": "true"}, headers=teacher_headers
    )
    assert hidden_attempt.status_code == 403
    admin_all = client.get(
        "/api/textbooks", params={"include_inactive": "true"}, headers=admin_headers
    )
    assert any(item["id"] == textbook_id for item in admin_all.json()["items"])

    unfavorite = client.delete(f"/api/textbooks/{textbook_id}/favorite", headers=teacher_headers)
    assert unfavorite.status_code == 200
    assert unfavorite.json()["favorite"] is False

    deleted = client.delete(f"/api/textbooks/{textbook_id}", headers=admin_headers)
    assert deleted.status_code == 200
    assert client.get(f"/api/textbooks/{textbook_id}", headers=teacher_headers).status_code == 404


def test_recognition_upload_review_media_list_and_rerun(
    client: TestClient,
    admin_headers: dict[str, str],
    fake_pipeline: dict[str, Any],
) -> None:
    """上传识别返回行级结果，可改行、写备注、标记已校对、读媒体并重新识别。"""
    student = _create_student(client, admin_headers)
    result = _upload_recognition(
        client,
        admin_headers,
        student_id=student["id"],
        title="第一页",
        threshold=0.25,
    )
    assert result["status"] == "completed"
    assert result["title"] == "第一页"
    assert result["student"]["name"] == "小明"
    assert result["threshold"] == 0.25
    assert result["width"] == 640
    assert result["height"] == 480
    assert result["images"]["original"] == f"/api/recognitions/{result['id']}/media/original"
    assert result["images"]["annotated"] == f"/api/recognitions/{result['id']}/media/annotated"
    assert result["summary"] == {
        "line_count": 2,
        "suspicious_lines": 1,
        "suspicious_tokens": 1,
        "changed_lines": 0,
        "char_count": 12,
    }
    assert result["lines"][1]["suspicious"] is True
    suspicious = result["lines"][1]["suspicious_tokens"][0]
    assert suspicious["text"] == "鸟"
    assert suspicious["char_start"] == 6
    assert suspicious["char_end"] == 7
    assert suspicious["box"] == [190.0, 80.0, 210.0, 110.0]
    assert suspicious["cell_boxes"][0]["cell"] == 11
    assert len(result["lines"][1]["boxes"]) == 7
    assert result["lines"][1]["line_box"] == [10.0, 80.0, 210.0, 110.0]
    assert result["lines"][0]["suspicious_tokens"] == []
    calls = fake_pipeline["calls"]
    assert len(calls) == 1
    assert calls[0]["threshold"] == 0.25
    assert calls[0]["preferred_phrases"] == []

    recognition_id = result["id"]
    original = client.get(result["images"]["original"], headers=admin_headers)
    assert original.status_code == 200
    assert original.content == b"fake-jpeg-bytes"
    annotated = client.get(result["images"]["annotated"], headers=admin_headers)
    assert annotated.status_code == 200
    assert annotated.content == b"fake-annotated.jpg"

    updated = client.patch(
        f"/api/recognitions/{recognition_id}",
        json={
            "lines": [{"line": 2, "text": "假如我是一只小鸟"}],
            "note": "第二行末尾补了“小”字",
            "mark_reviewed": True,
        },
        headers=admin_headers,
    )
    assert updated.status_code == 200, updated.text
    body = updated.json()
    assert body["review_status"] == "reviewed"
    assert body["note"] == "第二行末尾补了“小”字"
    assert body["lines"][1]["text"] == "假如我是一只小鸟"
    assert body["lines"][1]["original"] == "假如我是一只鸟"
    assert body["lines"][1]["changed"] is True
    assert body["lines"][1]["line_box"] == [10.0, 80.0, 210.0, 110.0]
    assert body["lines"][1]["suspicious_tokens"][0]["box"] == [190.0, 80.0, 210.0, 110.0]
    assert body["summary"]["changed_lines"] == 1
    assert body["summary"]["char_count"] == 13

    listed = client.get(
        "/api/recognitions",
        params={"student_id": student["id"], "q": "第一页"},
        headers=admin_headers,
    )
    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    assert "lines" not in listed.json()["items"][0]

    rerun = client.post(
        f"/api/recognitions/{recognition_id}/rerun",
        json={"threshold": 0.35, "use_textbook": False},
        headers=admin_headers,
    )
    assert rerun.status_code == 201, rerun.text
    rerun_body = rerun.json()
    assert rerun_body["id"] != recognition_id
    assert rerun_body["title"] == "第一页（重识别）"
    assert rerun_body["threshold"] == 0.35
    assert calls[-1]["threshold"] == 0.35
    assert rerun_body["review_status"] == "auto"

    missing = client.patch(
        f"/api/recognitions/{recognition_id}",
        json={"lines": [{"line": 99, "text": "不存在"}]},
        headers=admin_headers,
    )
    assert missing.status_code == 422
    assert "不存在的行号" in missing.json()["detail"]


def test_recognition_upload_rejects_bad_files(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    """非法扩展名、损坏图片与空文件在上传阶段被拒绝。"""
    bad_ext = client.post(
        "/api/recognitions",
        headers=admin_headers,
        files={"file": ("notes.txt", b"not an image", "text/plain")},
    )
    assert bad_ext.status_code == 422
    assert bad_ext.json()["code"] == "invalid_input"

    corrupted = client.post(
        "/api/recognitions",
        headers=admin_headers,
        files={"file": ("broken.jpg", b"not really a jpeg", "image/jpeg")},
        data={"title": "损坏图片"},
    )
    assert corrupted.status_code == 422
    assert corrupted.json()["code"] == "invalid_input"

    empty = client.post(
        "/api/recognitions",
        headers=admin_headers,
        files={"file": ("empty.jpg", b"", "image/jpeg")},
    )
    assert empty.status_code == 422
    assert "为空" in empty.json()["detail"]

    assert client.get("/api/recognitions", headers=admin_headers).json()["total"] == 0


def test_assignment_grading_errors_statistics_and_exports(
    client: TestClient, admin_headers: dict[str, str], fake_pipeline: dict[str, Any]
) -> None:
    """完整链路：学生 → 识别页 → 作业 → 批改 → 错点 → 统计 → 导出与下载。"""
    student = _create_student(client, admin_headers)
    student_id = student["id"]
    page1 = _upload_recognition(client, admin_headers, student_id=student_id, title="作业第一页")
    page2 = _upload_recognition(client, admin_headers, student_id=student_id, title="作业第二页")

    created = client.post(
        "/api/assignments",
        json={
            "title": "第一课作业",
            "student_id": student_id,
            "assigned_date": "2026-12-29",
            "due_date": "2027-01-05",
            "note": "课堂练习",
            "recognition_ids": [page2["id"], page1["id"]],
        },
        headers=admin_headers,
    )
    assert created.status_code == 201, created.text
    assignment = created.json()
    assignment_id = assignment["id"]
    assert [page["id"] for page in assignment["pages"]] == [page2["id"], page1["id"]]
    assert assignment["grading"]["grading_status"] == "ungraded"
    assert assignment["summary"]["page_count"] == 2

    meta = client.get("/api/assignments/meta/errors", headers=admin_headers)
    assert meta.status_code == 200
    assert meta.json()["error_type_groups"]
    assert meta.json()["grades"] == ["优秀", "良好", "合格", "待改进"]
    assert meta.json()["grading_statuses"] == ["ungraded", "in_progress", "graded"]

    graded = client.patch(
        f"/api/assignments/{assignment_id}/grading",
        json={"grade": "优秀", "score": 95, "comment": "转写较准确"},
        headers=admin_headers,
    )
    assert graded.status_code == 200, graded.text
    assert graded.json()["grading"]["grading_status"] == "graded"
    assert graded.json()["grading"]["grade"] == "优秀"
    assert graded.json()["grading"]["score"] == 95.0

    first_error = client.post(
        f"/api/assignments/{assignment_id}/errors",
        json={
            "error_type": "missed",
            "recognition_id": page1["id"],
            "line_no": 1,
            "expected": "我爱这土地",
            "actual": "我爱这土也",
            "note": "漏识别",
        },
        headers=admin_headers,
    )
    assert first_error.status_code == 201, first_error.text
    error_body = first_error.json()
    assert error_body["category"] == "system"
    assert error_body["error_label"]
    error_id = error_body["id"]

    second_error = client.post(
        f"/api/assignments/{assignment_id}/errors",
        json={
            "error_type": "missing",
            "expected": "第二页内容",
            "actual": "未提交",
            "note": "缺交一页",
        },
        headers=admin_headers,
    )
    assert second_error.status_code == 201, second_error.text
    assert second_error.json()["category"] == "student"
    assert second_error.json()["recognition_id"] is None

    patched_error = client.patch(
        f"/api/assignments/{assignment_id}/errors/{error_id}",
        json={"note": "漏识别，已在课堂上讲解", "expected": "我爱这土地"},
        headers=admin_headers,
    )
    assert patched_error.status_code == 200, patched_error.text
    assert patched_error.json()["note"] == "漏识别，已在课堂上讲解"

    detail = client.get(f"/api/assignments/{assignment_id}", headers=admin_headers)
    assert detail.status_code == 200
    detail_body = detail.json()
    assert detail_body["summary"]["error_count"] == 2
    assert detail_body["summary"]["system_errors"] == 1
    assert detail_body["summary"]["student_errors"] == 1
    assert detail_body["grading"]["grading_status"] == "graded"

    stats = client.get(
        "/api/statistics",
        params={"student_id": student_id, "date_from": "2026-12-01"},
        headers=admin_headers,
    )
    assert stats.status_code == 200, stats.text
    stats_body = stats.json()
    assert stats_body["summary"]["assignment_count"] == 1
    assert stats_body["summary"]["graded_count"] == 1
    assert stats_body["summary"]["average_score"] == 95.0
    assert stats_body["summary"]["error_count"] == 2
    assert stats_body["summary"]["system_errors"] == 1
    assert stats_body["summary"]["student_errors"] == 1
    assert stats_body["summary"]["system_error_ratio"] == 0.5
    assert stats_body["filters"]["student_id"] == student_id

    exported = client.post(
        f"/api/assignments/{assignment_id}/export",
        json={"formats": ["txt", "docx", "images"]},
        headers=admin_headers,
    )
    assert exported.status_code == 201, exported.text
    export_body = exported.json()
    assert export_body["formats"] == ["txt", "docx", "images"]
    assert {item["format"] for item in export_body["files"]} == {"txt", "docx", "images"}
    export_id = export_body["id"]

    txt = client.get(f"/api/exports/{export_id}/files/txt", headers=admin_headers)
    assert txt.status_code == 200
    text = txt.content.decode("utf-8")
    assert "第一课作业" in text
    assert "小明" in text
    assert "优秀" in text
    assert "漏识别" in text

    docx = client.get(f"/api/exports/{export_id}/files/docx", headers=admin_headers)
    assert docx.status_code == 200
    assert docx.content.startswith(b"PK")
    with zipfile.ZipFile(io.BytesIO(docx.content)) as archive:
        assert "word/document.xml" in archive.namelist()
        document_xml = archive.read("word/document.xml").decode("utf-8")
    assert "第一课作业" in document_xml
    assert "小明" in document_xml

    images = client.get(f"/api/exports/{export_id}/files/images", headers=admin_headers)
    assert images.status_code == 200
    with zipfile.ZipFile(io.BytesIO(images.content)) as archive:
        names = archive.namelist()
    assert any(name.endswith("annotated.jpg") for name in names)
    assert len(names) == 2

    stats_export = client.post(
        "/api/statistics/export",
        json={"format": "txt"},
        headers=admin_headers,
    )
    assert stats_export.status_code == 201, stats_export.text
    stats_export_body = stats_export.json()
    assert stats_export_body["kind"] == "stats"
    assert stats_export_body["formats"] == ["txt"]
    stats_txt = client.get(
        f"/api/exports/{stats_export_body['id']}/files/txt", headers=admin_headers
    )
    assert stats_txt.status_code == 200
    assert "批改统计报告" in stats_txt.content.decode("utf-8")

    stats_docx = client.post(
        "/api/statistics/export",
        json={"format": "docx"},
        headers=admin_headers,
    )
    assert stats_docx.status_code == 201
    stats_docx_file = client.get(
        f"/api/exports/{stats_docx.json()['id']}/files/docx", headers=admin_headers
    )
    assert stats_docx_file.status_code == 200
    assert stats_docx_file.content.startswith(b"PK")

    delete_err = client.delete(
        f"/api/assignments/{assignment_id}/errors/{error_id}", headers=admin_headers
    )
    assert delete_err.status_code == 200
    assert delete_err.json()["deleted"] is True

    delete_assignment = client.delete(f"/api/assignments/{assignment_id}", headers=admin_headers)
    assert delete_assignment.status_code == 200
    assert delete_assignment.json()["deleted"] is True
    assert client.get(f"/api/assignments/{assignment_id}", headers=admin_headers).status_code == 404
    assert client.get(f"/api/recognitions/{page1['id']}", headers=admin_headers).status_code == 200


def test_assignment_validation_errors_and_filters(
    client: TestClient, admin_headers: dict[str, str], fake_pipeline: dict[str, Any]
) -> None:
    """作业校验跨页归属、日期与重复页面，并支持按批改状态筛选。"""
    student_a = _create_student(client, admin_headers, name="甲", class_name="一班")
    student_b = _create_student(client, admin_headers, name="乙", class_name="二班")
    page_a = _upload_recognition(client, admin_headers, student_id=student_a["id"], title="甲页")
    page_b = _upload_recognition(client, admin_headers, student_id=student_b["id"], title="乙页")

    wrong_student = client.post(
        "/api/assignments",
        json={
            "title": "跨学生页面",
            "student_id": student_a["id"],
            "assigned_date": "2026-12-29",
            "recognition_ids": [page_b["id"]],
        },
        headers=admin_headers,
    )
    assert wrong_student.status_code == 422
    assert wrong_student.json()["code"] == "invalid_input"

    bad_date = client.post(
        "/api/assignments",
        json={
            "title": "日期倒置",
            "student_id": student_a["id"],
            "assigned_date": "2026-12-29",
            "due_date": "2026-12-01",
            "recognition_ids": [page_a["id"]],
        },
        headers=admin_headers,
    )
    assert bad_date.status_code == 422

    duplicate_pages = client.post(
        "/api/assignments",
        json={
            "title": "重复页",
            "student_id": student_a["id"],
            "assigned_date": "2026-12-29",
            "recognition_ids": [page_a["id"], page_a["id"]],
        },
        headers=admin_headers,
    )
    assert duplicate_pages.status_code == 422

    created = client.post(
        "/api/assignments",
        json={
            "title": "一班作业",
            "student_id": student_a["id"],
            "assigned_date": "2026-12-29",
            "recognition_ids": [page_a["id"]],
        },
        headers=admin_headers,
    )
    assert created.status_code == 201
    assignment_id = created.json()["id"]
    assert assignment_id

    listed = client.get(
        "/api/assignments",
        params={"student_id": student_a["id"], "grading_status": "ungraded"},
        headers=admin_headers,
    )
    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    assert listed.json()["items"][0]["student"]["class_name"] == "一班"

    patched = client.patch(
        f"/api/assignments/{assignment_id}",
        json={"title": "一班作业（修订）", "note": "已修改"},
        headers=admin_headers,
    )
    assert patched.status_code == 200
    assert patched.json()["title"] == "一班作业（修订）"

    delete_student = client.delete(f"/api/students/{student_a['id']}", headers=admin_headers)
    assert delete_student.status_code == 409
    assert delete_student.json()["code"] == "conflict"
