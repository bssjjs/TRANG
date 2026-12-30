"""作业列表按布置日期区间筛选的接口测试。"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

STUDENT_A_DATES = (
    "2026-11-28",
    "2026-12-01",
    "2026-12-05",
    "2026-12-10",
    "2026-12-15",
    "2026-12-20",
    "2026-12-31",
)
STUDENT_B_DATES = ("2026-12-05", "2026-12-10", "2026-12-15")
TOTAL_ASSIGNMENTS = len(STUDENT_A_DATES) + len(STUDENT_B_DATES)


def _create_student(
    client: TestClient,
    headers: dict[str, str],
    *,
    name: str,
    class_name: str,
) -> dict[str, Any]:
    """通过接口创建学生并返回学生信息。"""
    response = client.post(
        "/api/students",
        json={
            "name": name,
            "class_name": class_name,
            "student_no": f"DATE-{name}",
            "note": "日期筛选测试",
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def _upload_recognition(
    client: TestClient,
    headers: dict[str, str],
    *,
    student_id: int,
    title: str,
) -> dict[str, Any]:
    """通过接口上传一份识别页并返回识别记录。"""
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
    recognition_id: int,
    title: str,
    assigned_date: str,
) -> dict[str, Any]:
    """通过接口创建一份作业并返回作业信息。"""
    response = client.post(
        "/api/assignments",
        json={
            "title": title,
            "student_id": student_id,
            "assigned_date": assigned_date,
            "recognition_ids": [recognition_id],
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def _update_grading(
    client: TestClient,
    headers: dict[str, str],
    assignment_id: int,
    payload: dict[str, str],
) -> None:
    """通过接口更新作业批改状态。"""
    response = client.patch(
        f"/api/assignments/{assignment_id}/grading",
        json=payload,
        headers=headers,
    )
    assert response.status_code == 200, response.text


def _list(
    client: TestClient,
    headers: dict[str, str],
    **params: Any,
) -> dict[str, Any]:
    """请求作业列表并返回分页结果。"""
    response = client.get("/api/assignments", params=params, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _dates(payload: dict[str, Any]) -> list[str]:
    """提取列表结果中的布置日期。"""
    return [item["assigned_date"] for item in payload["items"]]


def _student_ids(payload: dict[str, Any]) -> set[int]:
    """提取列表结果中的学生编号集合。"""
    return {int(item["student"]["id"]) for item in payload["items"]}


@pytest.fixture
def seeded(
    client: TestClient,
    admin_headers: dict[str, str],
    fake_pipeline: dict[str, Any],
) -> dict[str, Any]:
    """创建两位学生、两份识别页和多份布置日期不同的作业。"""
    del fake_pipeline
    student_a = _create_student(client, admin_headers, name="甲同学", class_name="高一(1)班")
    student_b = _create_student(client, admin_headers, name="乙同学", class_name="高一(2)班")
    page_a = _upload_recognition(
        client,
        admin_headers,
        student_id=student_a["id"],
        title="甲同学的作业页",
    )
    page_b = _upload_recognition(
        client,
        admin_headers,
        student_id=student_b["id"],
        title="乙同学的作业页",
    )

    assignments_a = [
        _create_assignment(
            client,
            admin_headers,
            student_id=student_a["id"],
            recognition_id=page_a["id"],
            title=f"甲的作业 {assigned_date}",
            assigned_date=assigned_date,
        )
        for assigned_date in STUDENT_A_DATES
    ]
    assignments_b = [
        _create_assignment(
            client,
            admin_headers,
            student_id=student_b["id"],
            recognition_id=page_b["id"],
            title=f"乙的作业 {assigned_date}",
            assigned_date=assigned_date,
        )
        for assigned_date in STUDENT_B_DATES
    ]
    by_date_a = {item["assigned_date"]: item for item in assignments_a}
    by_date_b = {item["assigned_date"]: item for item in assignments_b}
    _update_grading(
        client, admin_headers, by_date_a["2026-12-10"]["id"], {"grading_status": "in_progress"}
    )
    _update_grading(client, admin_headers, by_date_a["2026-12-15"]["id"], {"grade": "优秀"})
    _update_grading(
        client, admin_headers, by_date_b["2026-12-10"]["id"], {"grading_status": "in_progress"}
    )
    _update_grading(client, admin_headers, by_date_b["2026-12-15"]["id"], {"grade": "良好"})
    return {
        "student_a": student_a,
        "student_b": student_b,
        "assignments": [*assignments_a, *assignments_b],
    }


def test_date_range_filter_includes_both_endpoints(
    client: TestClient,
    admin_headers: dict[str, str],
    seeded: dict[str, Any],
) -> None:
    """布置日期闭区间筛选包含起止两端，并排除区间外的作业。"""
    a_id = seeded["student_a"]["id"]
    b_id = seeded["student_b"]["id"]

    payload = _list(client, admin_headers, date_from="2026-12-05", date_to="2026-12-15")
    assert payload["total"] == 6
    assert len(payload["items"]) == 6
    assert sorted(_dates(payload)) == [
        "2026-12-05",
        "2026-12-05",
        "2026-12-10",
        "2026-12-10",
        "2026-12-15",
        "2026-12-15",
    ]
    assert _student_ids(payload) == {a_id, b_id}

    upper_only = _list(client, admin_headers, date_from="2026-12-05", date_to="2026-12-10")
    assert upper_only["total"] == 4
    assert sorted(_dates(upper_only)) == [
        "2026-12-05",
        "2026-12-05",
        "2026-12-10",
        "2026-12-10",
    ]

    lower_only = _list(client, admin_headers, date_from="2026-12-10", date_to="2026-12-15")
    assert lower_only["total"] == 4
    assert sorted(_dates(lower_only)) == [
        "2026-12-10",
        "2026-12-10",
        "2026-12-15",
        "2026-12-15",
    ]

    inner = _list(client, admin_headers, date_from="2026-12-06", date_to="2026-12-14")
    assert inner["total"] == 2
    assert _dates(inner) == ["2026-12-10", "2026-12-10"]

    single_day = _list(client, admin_headers, date_from="2026-12-20", date_to="2026-12-20")
    assert single_day["total"] == 1
    assert _dates(single_day) == ["2026-12-20"]
    assert _student_ids(single_day) == {a_id}

    whole_year = _list(client, admin_headers, date_from="2026-01-01", date_to="2026-12-31")
    assert whole_year["total"] == TOTAL_ASSIGNMENTS

    empty_range = _list(client, admin_headers, date_from="2025-01-01", date_to="2025-12-31")
    assert empty_range["total"] == 0
    assert empty_range["items"] == []
    assert empty_range["limit"] > 0
    assert empty_range["offset"] == 0


def test_date_filter_accepts_one_sided_bounds(
    client: TestClient,
    admin_headers: dict[str, str],
    seeded: dict[str, Any],
) -> None:
    """只传布置日期起点或终点时，分别按不设下界或不设上界筛选。"""
    a_id = seeded["student_a"]["id"]

    from_twentieth = _list(client, admin_headers, date_from="2026-12-20")
    assert from_twentieth["total"] == 2
    assert sorted(_dates(from_twentieth)) == ["2026-12-20", "2026-12-31"]
    assert _student_ids(from_twentieth) == {a_id}

    from_fifteenth = _list(client, admin_headers, date_from="2026-12-15")
    assert from_fifteenth["total"] == 4
    assert sorted(_dates(from_fifteenth)) == [
        "2026-12-15",
        "2026-12-15",
        "2026-12-20",
        "2026-12-31",
    ]

    from_earliest = _list(client, admin_headers, date_from="2026-11-28")
    assert from_earliest["total"] == TOTAL_ASSIGNMENTS

    from_future = _list(client, admin_headers, date_from="2027-01-01")
    assert from_future["total"] == 0
    assert from_future["items"] == []

    to_fifth = _list(client, admin_headers, date_to="2026-12-05")
    assert to_fifth["total"] == 4
    assert sorted(_dates(to_fifth)) == [
        "2026-11-28",
        "2026-12-01",
        "2026-12-05",
        "2026-12-05",
    ]

    to_first = _list(client, admin_headers, date_to="2026-12-01")
    assert to_first["total"] == 2
    assert sorted(_dates(to_first)) == ["2026-11-28", "2026-12-01"]

    to_latest = _list(client, admin_headers, date_to="2026-12-31")
    assert to_latest["total"] == TOTAL_ASSIGNMENTS

    to_past = _list(client, admin_headers, date_to="2026-11-01")
    assert to_past["total"] == 0
    assert to_past["items"] == []

    without_dates = _list(client, admin_headers)
    assert without_dates["total"] == TOTAL_ASSIGNMENTS


def test_date_filter_combines_with_student_status_and_keyword(
    client: TestClient,
    admin_headers: dict[str, str],
    seeded: dict[str, Any],
) -> None:
    """布置日期区间可与学生、批改状态和关键词筛选组合使用。"""
    a_id = seeded["student_a"]["id"]
    b_id = seeded["student_b"]["id"]

    student_a_only = _list(client, admin_headers, student_id=a_id)
    assert student_a_only["total"] == len(STUDENT_A_DATES)
    assert _student_ids(student_a_only) == {a_id}

    student_a_in_range = _list(
        client,
        admin_headers,
        student_id=a_id,
        date_from="2026-12-05",
        date_to="2026-12-15",
    )
    assert student_a_in_range["total"] == 3
    assert sorted(_dates(student_a_in_range)) == ["2026-12-05", "2026-12-10", "2026-12-15"]
    assert _student_ids(student_a_in_range) == {a_id}

    in_progress = _list(
        client,
        admin_headers,
        student_id=a_id,
        grading_status="in_progress",
        date_from="2026-12-01",
        date_to="2026-12-20",
    )
    assert in_progress["total"] == 1
    assert _dates(in_progress) == ["2026-12-10"]
    assert in_progress["items"][0]["grading"]["grading_status"] == "in_progress"

    graded_b = _list(
        client,
        admin_headers,
        student_id=b_id,
        grading_status="graded",
        date_from="2026-12-15",
    )
    assert graded_b["total"] == 1
    assert _dates(graded_b) == ["2026-12-15"]
    assert _student_ids(graded_b) == {b_id}
    assert graded_b["items"][0]["grading"]["grading_status"] == "graded"
    assert graded_b["items"][0]["grading"]["grade"] == "良好"

    ungraded = _list(
        client,
        admin_headers,
        grading_status="ungraded",
        date_from="2026-12-05",
        date_to="2026-12-15",
    )
    assert ungraded["total"] == 2
    assert _dates(ungraded) == ["2026-12-05", "2026-12-05"]
    assert all(item["grading"]["grading_status"] == "ungraded" for item in ungraded["items"])

    graded_too_early = _list(
        client,
        admin_headers,
        grading_status="graded",
        date_to="2026-12-10",
    )
    assert graded_too_early["total"] == 0
    assert graded_too_early["items"] == []

    keyword = _list(
        client,
        admin_headers,
        q="乙同学",
        date_from="2026-12-10",
        date_to="2026-12-15",
    )
    assert keyword["total"] == 2
    assert sorted(_dates(keyword)) == ["2026-12-10", "2026-12-15"]
    assert _student_ids(keyword) == {b_id}


def test_date_filter_ignores_blank_values(
    client: TestClient,
    admin_headers: dict[str, str],
    seeded: dict[str, Any],
) -> None:
    """空字符串和纯空白视为未传该端日期，其余筛选条件照常生效。"""
    without_dates = _list(client, admin_headers)
    expected_ids = [item["id"] for item in without_dates["items"]]
    assert without_dates["total"] == TOTAL_ASSIGNMENTS

    both_empty = _list(client, admin_headers, date_from="", date_to="")
    assert both_empty["total"] == TOTAL_ASSIGNMENTS
    assert [item["id"] for item in both_empty["items"]] == expected_ids

    both_blank = _list(client, admin_headers, date_from="   ", date_to="  ")
    assert both_blank["total"] == TOTAL_ASSIGNMENTS
    assert [item["id"] for item in both_blank["items"]] == expected_ids

    from_empty_to_set = _list(client, admin_headers, date_from="", date_to="2026-12-01")
    assert from_empty_to_set["total"] == 2
    assert sorted(_dates(from_empty_to_set)) == ["2026-11-28", "2026-12-01"]

    from_set_to_empty = _list(client, admin_headers, date_from="2026-12-20", date_to="")
    assert from_set_to_empty["total"] == 2
    assert sorted(_dates(from_set_to_empty)) == ["2026-12-20", "2026-12-31"]

    padded = _list(
        client,
        admin_headers,
        date_from=" 2026-12-05 ",
        date_to=" 2026-12-15 ",
    )
    assert padded["total"] == 6
    assert sorted(_dates(padded)) == [
        "2026-12-05",
        "2026-12-05",
        "2026-12-10",
        "2026-12-10",
        "2026-12-15",
        "2026-12-15",
    ]

    student_a = seeded["student_a"]["id"]
    combined_blank = _list(
        client,
        admin_headers,
        student_id=student_a,
        date_from="",
        date_to="2026-12-05",
    )
    assert combined_blank["total"] == 3
    assert sorted(_dates(combined_blank)) == ["2026-11-28", "2026-12-01", "2026-12-05"]
    assert _student_ids(combined_blank) == {student_a}


@pytest.mark.parametrize(
    "value",
    [
        "2026/12/01",
        "20261201",
        "2026-2-3",
        "2026-12-1",
        "2026-12",
        "2026-12-01T00:00:00",
        "2026-12-01 08:00:00",
        "abc",
        "2026-12-01' OR '1'='1",
        "2026-12-01; DROP TABLE assignments;--",
    ],
)
def test_date_filter_rejects_malformed_dates(
    client: TestClient,
    admin_headers: dict[str, str],
    seeded: dict[str, Any],
    value: str,
) -> None:
    """布置日期不符合 YYYY-MM-DD 格式时返回 400 中文错误，且不执行筛选或破坏数据。"""
    for field in ("date_from", "date_to"):
        response = client.get("/api/assignments", params={field: value}, headers=admin_headers)
        assert response.status_code == 400, (field, value, response.text)
        assert response.headers["content-type"].startswith("application/json")
        body = response.json()
        assert body["code"] == "invalid_input"
        assert "日期" in body["detail"]
        assert "YYYY-MM-DD" in body["detail"]
        assert "YYYY-MM-DD" in body.get("hint", "")

    assert _list(client, admin_headers)["total"] == TOTAL_ASSIGNMENTS


@pytest.mark.parametrize(
    "value",
    [
        "2026-02-30",
        "2026-13-01",
        "2026-00-10",
        "2026-04-31",
        "2025-02-29",
        "2026-12-32",
    ],
)
def test_date_filter_rejects_nonexistent_calendar_dates(
    client: TestClient,
    admin_headers: dict[str, str],
    seeded: dict[str, Any],
    value: str,
) -> None:
    """格式正确但日历上不存在的日期返回 400，不会当作合法日期放行。"""
    for field in ("date_from", "date_to"):
        response = client.get("/api/assignments", params={field: value}, headers=admin_headers)
        assert response.status_code == 400, (field, value, response.text)
        body = response.json()
        assert body["code"] == "invalid_input"
        assert "不是有效的" in body["detail"]
        assert "YYYY-MM-DD" in body["detail"]
        assert body.get("hint")

    response = client.get(
        "/api/assignments",
        params={"date_from": "2026-12-01", "date_to": value},
        headers=admin_headers,
    )
    assert response.status_code == 400, response.text
    assert response.json()["code"] == "invalid_input"

    assert _list(client, admin_headers)["total"] == TOTAL_ASSIGNMENTS


def test_date_filter_accepts_real_leap_day(
    client: TestClient,
    admin_headers: dict[str, str],
    seeded: dict[str, Any],
) -> None:
    """真实存在的闰年 2 月 29 日可以通过校验收到的 200，不会因为没有作业而报错。"""
    del seeded
    response = client.get(
        "/api/assignments",
        params={"date_from": "2024-02-29", "date_to": "2024-02-29"},
        headers=admin_headers,
    )
    assert response.status_code == 200, response.text
    assert response.json()["total"] == 0
    assert response.json()["items"] == []


def test_date_filter_rejects_reversed_range(
    client: TestClient,
    admin_headers: dict[str, str],
    seeded: dict[str, Any],
) -> None:
    """开始日期晚于结束日期时返回 400 中文错误，即使该区间内没有作业也不放行。"""
    student_a = seeded["student_a"]["id"]
    cases = (
        {"date_from": "2026-12-15", "date_to": "2026-12-05"},
        {"date_from": "2026-12-31", "date_to": "2026-01-01"},
        {"date_from": "2026-12-06", "date_to": "2026-12-05"},
        {"student_id": student_a, "date_from": "2026-12-20", "date_to": "2026-12-10"},
    )
    for params in cases:
        response = client.get("/api/assignments", params=params, headers=admin_headers)
        assert response.status_code == 400, (params, response.text)
        body = response.json()
        assert body["code"] == "invalid_input"
        assert "开始日期不能晚于结束日期" in body["detail"]
        assert "date_from" in body.get("hint", "")
        assert "date_to" in body.get("hint", "")

    assert _list(client, admin_headers)["total"] == TOTAL_ASSIGNMENTS


def test_date_filter_keeps_total_and_pagination_consistent(
    client: TestClient,
    admin_headers: dict[str, str],
    seeded: dict[str, Any],
) -> None:
    """带日期区间筛选时，每一页的 total 与总数一致，分页不重不漏。"""
    a_id = seeded["student_a"]["id"]
    base_params: dict[str, Any] = {
        "student_id": a_id,
        "date_from": "2026-12-01",
        "date_to": "2026-12-20",
    }
    full = _list(client, admin_headers, **base_params)
    assert full["total"] == 5
    assert _dates(full) == [
        "2026-12-20",
        "2026-12-15",
        "2026-12-10",
        "2026-12-05",
        "2026-12-01",
    ]
    assert _student_ids(full) == {a_id}
    full_ids = [item["id"] for item in full["items"]]

    offsets = (0, 2, 4, 6)
    pages = [
        _list(client, admin_headers, **base_params, limit=2, offset=offset) for offset in offsets
    ]
    assert [page["total"] for page in pages] == [5, 5, 5, 5]
    assert [len(page["items"]) for page in pages] == [2, 2, 1, 0]
    assert [page["limit"] for page in pages] == [2, 2, 2, 2]
    assert [page["offset"] for page in pages] == [0, 2, 4, 6]
    assert [_dates(page) for page in pages] == [
        ["2026-12-20", "2026-12-15"],
        ["2026-12-10", "2026-12-05"],
        ["2026-12-01"],
        [],
    ]
    collected = [item["id"] for page in pages for item in page["items"]]
    assert collected == full_ids
    assert len(set(collected)) == 5
    assert all(
        item["assigned_date"] not in {"2026-11-28", "2026-12-31"}
        for page in pages
        for item in page["items"]
    )

    combo_params = {**base_params, "grading_status": "ungraded"}
    combo_full = _list(client, admin_headers, **combo_params)
    assert combo_full["total"] == 3
    assert _dates(combo_full) == ["2026-12-20", "2026-12-05", "2026-12-01"]
    combo_page1 = _list(client, admin_headers, **combo_params, limit=2, offset=0)
    combo_page2 = _list(client, admin_headers, **combo_params, limit=2, offset=2)
    assert combo_page1["total"] == 3
    assert combo_page2["total"] == 3
    assert _dates(combo_page1) == ["2026-12-20", "2026-12-05"]
    assert _dates(combo_page2) == ["2026-12-01"]
    assert [item["id"] for item in combo_page1["items"]] + [
        item["id"] for item in combo_page2["items"]
    ] == [item["id"] for item in combo_full["items"]]

    single_day_page1 = _list(
        client,
        admin_headers,
        date_from="2026-12-10",
        date_to="2026-12-10",
        limit=1,
        offset=0,
    )
    single_day_page2 = _list(
        client,
        admin_headers,
        date_from="2026-12-10",
        date_to="2026-12-10",
        limit=1,
        offset=1,
    )
    assert single_day_page1["total"] == 2
    assert single_day_page2["total"] == 2
    assert len(single_day_page1["items"]) == 1
    assert len(single_day_page2["items"]) == 1
    assert single_day_page1["items"][0]["id"] != single_day_page2["items"][0]["id"]
    assert _dates(single_day_page1) == ["2026-12-10"]
    assert _dates(single_day_page2) == ["2026-12-10"]
