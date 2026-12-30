"""导出分数格式化测试：辅助函数、作业导出与统计导出中的实际分数文本。"""

from __future__ import annotations

import io
import re
import zipfile
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odplatform.web import exporting
from odplatform.web.exporting import format_score


def _create_student(
    client: TestClient, headers: dict[str, str], *, name: str, class_name: str
) -> int:
    response = client.post(
        "/api/students",
        json={"name": name, "class_name": class_name},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return int(response.json()["id"])


def _upload_page(
    client: TestClient, headers: dict[str, str], *, student_id: int, title: str
) -> dict[str, Any]:
    response = client.post(
        "/api/recognitions",
        headers=headers,
        files={"file": ("page.jpg", b"fake-jpeg-bytes", "image/jpeg")},
        data={"title": title, "use_textbook": "false", "student_id": str(student_id)},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _create_assignment(
    client: TestClient,
    headers: dict[str, str],
    *,
    student_id: int,
    title: str,
    score: float | int | None = None,
) -> int:
    page = _upload_page(client, headers, student_id=student_id, title=f"{title}第一页")
    created = client.post(
        "/api/assignments",
        json={
            "title": title,
            "student_id": student_id,
            "assigned_date": "2026-12-29",
            "recognition_ids": [page["id"]],
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    assignment_id = int(created.json()["id"])
    if score is not None:
        graded = client.patch(
            f"/api/assignments/{assignment_id}/grading",
            json={"grade": "优秀", "score": score, "comment": "格式测试"},
            headers=headers,
        )
        assert graded.status_code == 200, graded.text
    return assignment_id


def _export_file(
    client: TestClient,
    headers: dict[str, str],
    url: str,
    payload: dict[str, Any],
    fmt: str,
) -> bytes:
    created = client.post(url, json=payload, headers=headers)
    assert created.status_code == 201, created.text
    export_id = created.json()["id"]
    downloaded = client.get(f"/api/exports/{export_id}/files/{fmt}", headers=headers)
    assert downloaded.status_code == 200, downloaded.text
    return downloaded.content


def _docx_xml(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return archive.read("word/document.xml").decode("utf-8")


def _docx_texts(data: bytes) -> list[str]:
    return re.findall(r"<w:t[^>]*>([^<]*)</w:t>", _docx_xml(data))


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (95, "95"),
        (95.0, "95"),
        (92.5, "92.5"),
        (92.50, "92.5"),
        (92.55, "92.55"),
        (92.0, "92"),
        (0, "0"),
        (0.0, "0"),
        (100, "100"),
        (99.999, "100"),
        (92.555, "92.56"),
        (-0.0, "0"),
        (0.001, "0"),
        ("92.50", "92.5"),
        (None, "—"),
        (float("nan"), "—"),
        (float("inf"), "—"),
        (float("-inf"), "—"),
        ("not-a-number", "—"),
    ],
)
def test_format_score_matches_frontend_rules(value: Any, expected: str) -> None:
    """分数最多保留两位小数并去掉尾零，空值、非数字与非有限数安全回退。"""
    assert format_score(value) == expected


@pytest.mark.parametrize(
    ("score", "expected", "unformatted"),
    [
        (92.555, "92.56", "92.555"),
        (92.0, "92", "92.0"),
        (0, "0", "0.0"),
    ],
)
def test_assignment_txt_and_docx_export_score_format(
    client: TestClient,
    admin_headers: dict[str, str],
    fake_pipeline: dict[str, Any],
    score: float | int,
    expected: str,
    unformatted: str,
) -> None:
    """作业 TXT 与 DOCX 的批改状态行、分数行与 DOCX 表格使用统一分数格式。"""
    student_id = _create_student(client, admin_headers, name="小明", class_name="三年级一班")
    assignment_id = _create_assignment(
        client, admin_headers, student_id=student_id, title="分数格式作业", score=score
    )
    url = f"/api/assignments/{assignment_id}/export"

    txt = _export_file(client, admin_headers, url, {"formats": ["txt"]}, "txt").decode("utf-8")
    assert txt.count(f"分数：{expected}\n") == 2
    assert f"分数：{unformatted}\n" not in txt

    docx = _export_file(client, admin_headers, url, {"formats": ["docx"]}, "docx")
    docx_xml = _docx_xml(docx)
    assert f"分数：{expected}" in docx_xml
    assert f"{expected}" in _docx_texts(docx)
    assert f"分数：{unformatted}" not in docx_xml


def test_assignment_text_without_score_uses_placeholder() -> None:
    """未评分作业导出 TXT 显示“未填写”，不输出“分数：—”。"""
    assignment: dict[str, Any] = {
        "title": "未批改作业",
        "student": {"name": "小明", "class_name": "", "student_no": ""},
        "assigned_date": "2026-12-29",
        "due_date": None,
        "summary": {
            "page_count": 0,
            "reviewed_pages": 0,
            "error_count": 0,
            "system_errors": 0,
            "student_errors": 0,
        },
        "grading": {"grading_status": "ungraded", "score": None, "grade": None, "comment": ""},
        "pages": [],
        "errors": [],
    }
    text = exporting._assignment_text(assignment)
    assert "批改状态：未批改" in text
    assert "分数：未填写\n" in text
    assert "分数：—" not in text


def test_statistics_txt_and_docx_export_average_score_format(
    client: TestClient, admin_headers: dict[str, str], fake_pipeline: dict[str, Any]
) -> None:
    """统计 TXT/DOCX 的平均分、班级与学生平均分、作业分数统一为最多两位小数去尾零。"""
    student_a = _create_student(client, admin_headers, name="甲", class_name="一班")
    student_b = _create_student(client, admin_headers, name="乙", class_name="二班")
    student_c = _create_student(client, admin_headers, name="丙", class_name="三班")
    _create_assignment(client, admin_headers, student_id=student_a, title="甲作业", score=92.555)
    _create_assignment(client, admin_headers, student_id=student_b, title="乙作业", score=92.0)
    _create_assignment(client, admin_headers, student_id=student_c, title="丙作业")

    txt = _export_file(
        client, admin_headers, "/api/statistics/export", {"format": "txt"}, "txt"
    ).decode("utf-8")
    # 总平均分：(92.555 + 92.0) / 2 = 92.2775 → 92.28。
    assert "平均分：92.28" in txt
    assert "平均分：92.555" not in txt
    assert "平均分：92.0" not in txt
    assert "一班：作业 1，已批改 1，平均分 92.56，系统识别类错点 0，学生类错点 0" in txt
    assert "二班：作业 1，已批改 1，平均分 92，系统识别类错点 0，学生类错点 0" in txt
    assert "三班：作业 1，已批改 0，平均分 —，系统识别类错点 0，学生类错点 0" in txt
    assert "一班 / 甲：作业 1，已批改 1，平均分 92.56，系统识别类错点 0，学生类错点 0" in txt
    assert "二班 / 乙：作业 1，已批改 1，平均分 92，系统识别类错点 0，学生类错点 0" in txt
    assert "三班 / 丙：作业 1，已批改 0，平均分 —，系统识别类错点 0，学生类错点 0" in txt
    assert "分数：92.56｜" in txt
    assert "分数：92｜" in txt
    assert "分数：—｜" in txt
    assert "分数：92.555" not in txt

    docx = _export_file(client, admin_headers, "/api/statistics/export", {"format": "docx"}, "docx")
    docx_texts = _docx_texts(docx)
    assert "92.28" in docx_texts
    assert "92.56" in docx_texts
    assert "92" in docx_texts
    assert "—" in docx_texts
    assert "92.555" not in _docx_xml(docx)


def test_statistics_text_without_scores_shows_placeholder() -> None:
    """没有已评分作业时统计 TXT 显示“暂无”，不尝试格式化 None。"""
    stats: dict[str, Any] = {
        "filters": {},
        "summary": {
            "assignment_count": 0,
            "graded_count": 0,
            "in_progress_count": 0,
            "ungraded_count": 0,
            "page_count": 0,
            "reviewed_page_count": 0,
            "average_score": None,
            "error_count": 0,
            "system_errors": 0,
            "student_errors": 0,
            "system_error_ratio": 0.0,
            "student_error_ratio": 0.0,
        },
        "error_types": [],
        "by_class": [],
        "by_student": [],
        "assignments": [],
    }
    text = exporting._stats_text(stats)
    assert "平均分：暂无" in text
    assert "平均分：—" not in text
