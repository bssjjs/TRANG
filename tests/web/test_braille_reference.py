"""盲文参考表测试：63 码位完整映射、分类/状态/来源合并与 Web 接口刷新。"""

from collections import Counter
from typing import Any

from fastapi.testclient import TestClient

from odplatform.braille import tables
from odplatform.web import db, textbooks

REFERENCE_FIELDS = {
    "code",
    "mask",
    "dots",
    "category",
    "meaning",
    "status",
    "note",
    "auto_transcribe",
}


def _by_code(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """按 bNN 编号索引参考表条目。"""
    return {row["code"]: row for row in rows}


def test_reference_rows_cover_sixty_three_codes_with_complete_fields() -> None:
    """参考表一行一个码位，63 个非空码位齐全且字段契约稳定。"""
    rows = textbooks.build_reference_rows()
    assert len(rows) == 63
    assert [row["mask"] for row in rows] == list(range(1, 64))
    assert len({row["code"] for row in rows}) == 63
    for row in rows:
        assert set(row) == REFERENCE_FIELDS
        assert row["code"] == f"b{row['mask']:02d}"
        pattern = tables.pattern_from_mask(row["mask"])
        assert row["dots"] == "、".join(str(dot) for dot in sorted(pattern))
        assert row["category"]
        assert row["meaning"]
        assert row["status"]
        assert row["note"]
        assert isinstance(row["auto_transcribe"], bool)


def test_reference_category_and_status_counts() -> None:
    """全表覆盖声母、韵母、声调、数字、常用标点、拉丁字母与未收录占位。"""
    rows = textbooks.build_reference_rows()
    category_rows: Counter[str] = Counter()
    status_rows: Counter[str] = Counter()
    for row in rows:
        for category in row["category"].split(" / "):
            category_rows[category.strip()] += 1
        for status in row["status"].split(" / "):
            status_rows[status.strip()] += 1
    assert category_rows == Counter(
        {
            "声母": 18,
            "韵母": 34,
            "声调": 4,
            "数字": 11,
            "标点": 9,
            "字母": 26,
            "字母符号": 2,
            "缩写": 13,
            "标记": 1,
            "未收录": 1,
        }
    )
    assert status_rows == Counter(
        {
            "已确认": 62,
            "需数字符引导": 11,
            "需结合语境": 13,
            "初步": 5,
            "未确认": 1,
        }
    )
    assert sum(1 for row in rows if row["auto_transcribe"]) == 62
    assert _by_code(rows)["b40"]["auto_transcribe"] is False


def test_reference_merges_multi_role_codes_with_sources_and_flags() -> None:
    """同码多义合并到一行，并在 meaning/note/status 中说明角色、来源与确认级别。"""
    rows = textbooks.build_reference_rows()
    by_code = _by_code(rows)
    g1_url = tables.SOURCE_G1_URL

    b40 = by_code["b40"]
    assert b40["category"] == "未收录"
    assert b40["meaning"] == "未收录点位模式"
    assert b40["status"] == "未确认"
    assert "解码输出未知占位" in b40["note"]

    b36 = by_code["b36"]
    assert "标点" in b36["category"] and "标记" in b36["category"]
    for text in ("冒号", "左书名号", "右书名号", "破折号", "静音/分隔标记"):
        assert text in b36["meaning"]
    assert "初步" in b36["status"] and "已确认" in b36["status"]
    assert "冒号" in b36["note"] and "DSBI" in b36["note"]
    assert g1_url in b36["note"]
    assert b36["auto_transcribe"] is True

    b48 = by_code["b48"]
    assert "标点" in b48["category"] and "字母符号" in b48["category"]
    assert "分号" in b48["meaning"] and "小写字母符号" in b48["meaning"]
    assert "已确认" in b48["status"] and "初步" in b48["status"]
    assert g1_url in b48["note"]
    assert b48["auto_transcribe"] is True

    b32 = by_code["b32"]
    assert "右圆括号" in b32["meaning"]
    assert "破折号" in b32["meaning"]
    assert "大写字母符号" in b32["meaning"]
    assert "已确认" in b32["status"] and "初步" in b32["status"]
    assert g1_url in b32["note"]

    b06 = by_code["b06"]
    assert "句号" in b06["meaning"]
    assert "右圆括号" in b06["meaning"]
    assert "方头括号" in b06["meaning"]
    assert "已确认" in b06["status"] and "初步" in b06["status"]

    b60 = by_code["b60"]
    assert "韵母" in b60["category"] and "数字" in b60["category"]
    assert "eng" in b60["meaning"] and "数字符" in b60["meaning"]
    assert "已确认" in b60["status"] and "需数字符引导" in b60["status"]
    assert g1_url in b60["note"]

    b01 = by_code["b01"]
    assert "声调" in b01["category"]
    assert "数字" in b01["category"]
    assert "字母" in b01["category"]
    assert "阴平" in b01["meaning"]
    assert "拉丁字母 a" in b01["meaning"]
    assert "需数字符引导" in b01["status"]

    b53 = by_code["b53"]
    assert "声母" in b53["category"]
    assert "缩写" in b53["category"]
    assert "字母" in b53["category"]
    assert "需结合语境" in b53["status"]
    assert "z → zi" in b53["meaning"]

    for row in rows:
        if "标点" in row["category"]:
            assert "来源：" in row["note"]
            assert g1_url in row["note"] or tables.SOURCE_CBS_URL in row["note"]
        if "字母" in row["category"] or "字母符号" in row["category"]:
            assert g1_url in row["note"]


def test_reference_api_returns_full_table_and_filters(
    client: TestClient,
    teacher: dict[str, Any],
) -> None:
    """教师可读取完整参考表，分类/关键字筛选与规则表生成结果一致。"""
    headers = teacher["headers"]
    direct = textbooks.build_reference_rows()
    response = client.get("/api/textbooks/reference", headers=headers)
    assert response.status_code == 200, response.text
    payload = response.json()
    assert set(payload) == {"items", "total"}
    assert payload["total"] == 63
    assert len(payload["items"]) == 63
    assert [item["mask"] for item in payload["items"]] == list(range(1, 64))
    for item in payload["items"]:
        assert set(item) == REFERENCE_FIELDS
        assert isinstance(item["auto_transcribe"], bool)
    api_rows = _by_code(payload["items"])
    direct_rows = _by_code(direct)
    for code in ("b06", "b24", "b32", "b36", "b40", "b48", "b60"):
        for field in ("mask", "dots", "category", "meaning", "status", "note", "auto_transcribe"):
            assert api_rows[code][field] == direct_rows[code][field]

    punctuation = client.get(
        "/api/textbooks/reference",
        params={"category": "标点"},
        headers=headers,
    )
    assert punctuation.status_code == 200
    punctuation_payload = punctuation.json()
    expected_codes = [row["code"] for row in direct if "标点" in row["category"]]
    assert punctuation_payload["total"] == len(expected_codes)
    assert [item["code"] for item in punctuation_payload["items"]] == expected_codes

    colon = client.get(
        "/api/textbooks/reference",
        params={"q": "冒号"},
        headers=headers,
    )
    assert colon.status_code == 200
    assert colon.json()["total"] == 1
    assert colon.json()["items"][0]["code"] == "b36"

    number_sign = client.get(
        "/api/textbooks/reference",
        params={"q": "数字符"},
        headers=headers,
    )
    assert number_sign.status_code == 200
    number_codes = {item["code"] for item in number_sign.json()["items"]}
    assert number_codes == {row["code"] for row in direct if "数字" in row["category"]}

    unassigned = client.get(
        "/api/textbooks/reference",
        params={"q": "未收录"},
        headers=headers,
    )
    assert unassigned.status_code == 200
    assert unassigned.json()["total"] == 1
    assert unassigned.json()["items"][0]["code"] == "b40"


def test_seed_reference_refreshes_existing_database_rows(
    client: TestClient,
    admin_headers: dict[str, str],
) -> None:
    """已有库中的旧内容被 upsert 刷新，缺失码位被补齐，接口返回新规则表。"""
    direct = _by_code(textbooks.build_reference_rows())
    with db.db_session() as connection:
        connection.execute(
            "UPDATE braille_reference SET meaning = ?, note = ?, status = ?, auto_transcribe = ? "
            "WHERE code = 'b36'",
            ("旧版冒号", "旧版说明", "已确认", 0),
        )
        connection.execute("DELETE FROM braille_reference WHERE code IN ('b16', 'b48')")
        connection.commit()

    with db.db_session() as connection:
        textbooks.seed_reference(connection)

    refreshed = _by_code(textbooks.list_reference())
    assert len(refreshed) == 63
    for code in ("b16", "b36", "b48"):
        for field in ("mask", "dots", "category", "meaning", "status", "note", "auto_transcribe"):
            assert refreshed[code][field] == direct[code][field]

    response = client.get("/api/textbooks/reference", headers=admin_headers)
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 63
    api_rows = _by_code(payload["items"])
    assert api_rows["b36"]["meaning"] == direct["b36"]["meaning"]
    assert api_rows["b36"]["auto_transcribe"] is True
    assert "b16" in api_rows and "b48" in api_rows
