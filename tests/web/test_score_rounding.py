"""分数与平均分十进制 half-up 舍入测试：格式化函数、统计接口与 TXT/DOCX 导出。"""

from __future__ import annotations

import io
import re
import zipfile
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odplatform.web.exporting import format_score
from odplatform.web.scores import mean_score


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
        (90.125, "90.13"),
        (1.005, "1.01"),
        (2.675, "2.68"),
        (-0.001, "0"),
        (-0.0004, "0"),
        ("90.125", "90.13"),
        ("9.0125e1", "90.13"),
        ("1e2", "100"),
        ("-0.0", "0"),
    ],
)
def test_format_score_uses_decimal_half_up(value: Any, expected: str) -> None:
    """分数按十进制 half-up 保留最多两位小数并去尾零，负零与极小负数归一为 0。"""
    assert format_score(value) == expected


@pytest.mark.parametrize(
    ("scores", "expected"),
    [
        ([90.125], 90.13),
        ([1.005], 1.01),
        ([2.675], 2.68),
        ([90.125, 1.005], 45.57),
        ([1.005, 1.005, 1.005], 1.01),
        ([92.555, 92.0], 92.28),
        ([], None),
        ([None, float("nan"), float("inf")], None),
    ],
)
def test_mean_score_uses_decimal_half_up(scores: list[Any], expected: float | None) -> None:
    """平均分按十进制精确求值并 half-up 到两位小数，没有有效分数时返回 None。"""
    assert mean_score(scores) == expected


@pytest.mark.parametrize(
    ("score", "expected", "unformatted"),
    [
        (90.125, "90.13", "90.125"),
        (1.005, "1.01", "1.005"),
        (2.675, "2.68", "2.675"),
        (99.999, "100", "99.999"),
    ],
)
def test_assignment_export_uses_decimal_half_up(
    client: TestClient,
    admin_headers: dict[str, str],
    fake_pipeline: dict[str, Any],
    score: float | int,
    expected: str,
    unformatted: str,
) -> None:
    """作业 TXT 与 DOCX 导出的分数按十进制 half-up 舍入，不保留原始未舍入文本。"""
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


def test_statistics_api_and_export_use_half_up_for_average_scores(
    client: TestClient, admin_headers: dict[str, str], fake_pipeline: dict[str, Any]
) -> None:
    """统计接口与 TXT/DOCX 导出的平均分、分数统一按十进制 half-up 舍入。"""
    student_a = _create_student(client, admin_headers, name="甲", class_name="一班")
    student_b = _create_student(client, admin_headers, name="乙", class_name="二班")
    student_c = _create_student(client, admin_headers, name="丙", class_name="三班")
    _create_assignment(client, admin_headers, student_id=student_a, title="甲作业", score=90.125)
    _create_assignment(client, admin_headers, student_id=student_b, title="乙作业", score=1.005)
    _create_assignment(client, admin_headers, student_id=student_c, title="丙作业", score=2.675)

    stats = client.get("/api/statistics", headers=admin_headers)
    assert stats.status_code == 200, stats.text
    stats_body = stats.json()
    # 总平均分：(90.125 + 1.005 + 2.675) / 3 = 31.268333… → 31.27。
    assert stats_body["summary"]["average_score"] == 31.27
    by_class = {item["class_name"]: item["average_score"] for item in stats_body["by_class"]}
    assert by_class == {"一班": 90.13, "二班": 1.01, "三班": 2.68}
    by_student = {item["name"]: item["average_score"] for item in stats_body["by_student"]}
    assert by_student == {"甲": 90.13, "乙": 1.01, "丙": 2.68}

    txt = _export_file(
        client, admin_headers, "/api/statistics/export", {"format": "txt"}, "txt"
    ).decode("utf-8")
    assert "平均分：31.27" in txt
    assert "一班：作业 1，已批改 1，平均分 90.13，系统识别类错点 0，学生类错点 0" in txt
    assert "二班：作业 1，已批改 1，平均分 1.01，系统识别类错点 0，学生类错点 0" in txt
    assert "三班：作业 1，已批改 1，平均分 2.68，系统识别类错点 0，学生类错点 0" in txt
    assert "一班 / 甲：作业 1，已批改 1，平均分 90.13，系统识别类错点 0，学生类错点 0" in txt
    assert "二班 / 乙：作业 1，已批改 1，平均分 1.01，系统识别类错点 0，学生类错点 0" in txt
    assert "三班 / 丙：作业 1，已批改 1，平均分 2.68，系统识别类错点 0，学生类错点 0" in txt
    assert "分数：90.13｜" in txt
    assert "分数：1.01｜" in txt
    assert "分数：2.68｜" in txt

    docx = _export_file(client, admin_headers, "/api/statistics/export", {"format": "docx"}, "docx")
    docx_texts = _docx_texts(docx)
    assert "31.27" in docx_texts
    assert "90.13" in docx_texts
    assert "1.01" in docx_texts
    assert "2.68" in docx_texts
    docx_xml = _docx_xml(docx)
    for unformatted in ("31.268", "90.12", "90.125", "1.005", "2.67", "2.675"):
        assert unformatted not in txt
        assert unformatted not in docx_xml
