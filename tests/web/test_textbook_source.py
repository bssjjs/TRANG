"""教材来源字段：全新库迁移、旧库升级、接口读写与空来源处理。"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odplatform.web import db, textbooks

SOURCE_MAX_LENGTH = 200


def _textbook_columns(connection: sqlite3.Connection) -> set[str]:
    """返回 textbooks 表的全部列名。"""
    return {str(row["name"]) for row in connection.execute("PRAGMA table_info(textbooks)")}


def _schema_versions(connection: sqlite3.Connection) -> list[int]:
    """按版本号升序返回已应用的迁移版本。"""
    rows = connection.execute("SELECT version FROM schema_migrations ORDER BY version")
    return [int(row["version"]) for row in rows]


def _expected_builtin_sources() -> dict[str, str]:
    """返回内置教材标题到公开来源文案的映射。"""
    return {item["title"]: item["source"] for item in textbooks.BUILTIN_TEXTBOOKS}


def _create_legacy_database(path: Path, *, versions: tuple[int, ...] = (1, 2)) -> None:
    """构造停在旧迁移版本、textbooks 表没有 source 列的旧库。"""
    connection = db.connect_database(path)
    try:
        connection.executescript(db.SCHEMA_V1)
        connection.execute(
            "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
        )
        connection.executemany(
            "INSERT INTO schema_migrations(version, applied_at) VALUES (?, ?)",
            [(version, "2026-12-29T00:00:00Z") for version in versions],
        )
        connection.execute(
            "INSERT INTO settings(key, value, updated_at) VALUES (?, ?, ?)",
            ("textbooks_seeded", "1", "2026-12-29T00:00:00Z"),
        )
        now = "2026-12-29T00:00:00Z"
        for item in textbooks.BUILTIN_TEXTBOOKS:
            connection.execute(
                "INSERT INTO textbooks(title, description, content, is_builtin, is_active, "
                "created_by, created_at, updated_at) VALUES (?, ?, ?, 1, 1, NULL, ?, ?)",
                (item["title"], item["description"], item["content"], now, now),
            )
        connection.execute(
            "INSERT INTO textbooks(title, description, content, is_builtin, is_active, "
            "created_by, created_at, updated_at) VALUES (?, ?, ?, 0, 1, NULL, ?, ?)",
            ("旧版自编教材", "旧库中已有的自编教材", "旧正文内容", now, now),
        )
        connection.commit()
    finally:
        connection.close()


def test_fresh_database_includes_source_and_builtin_sources(tmp_path: Path) -> None:
    """全新库迁移到版本 3，内置三篇教材带有公开来源文案。"""
    path = tmp_path / "fresh.db"
    db.initialize_database(path)

    connection = db.connect_database(path)
    try:
        columns = _textbook_columns(connection)
        versions = _schema_versions(connection)
        rows = connection.execute(
            "SELECT title, description, content, source, is_builtin FROM textbooks ORDER BY id"
        ).fetchall()
    finally:
        connection.close()

    assert "source" in columns
    assert versions == [1, 2, 3]
    assert [row["title"] for row in rows] == [item["title"] for item in textbooks.BUILTIN_TEXTBOOKS]
    for row, item in zip(rows, textbooks.BUILTIN_TEXTBOOKS, strict=True):
        assert row["is_builtin"] == 1
        assert row["description"] == item["description"]
        assert row["content"] == item["content"]
        assert row["source"] == item["source"]
        assert "公版古诗" in row["source"]
        assert "《全唐诗》" in row["source"]


@pytest.mark.parametrize("versions", [(1,), (1, 2)])
def test_legacy_database_migration_adds_source_and_backfills_builtins(
    tmp_path: Path, versions: tuple[int, ...]
) -> None:
    """旧库升级后新增 source 列，回填内置来源，保留旧自编教材及空来源。"""
    path = tmp_path / "legacy.db"
    _create_legacy_database(path, versions=versions)
    db.initialize_database(path)

    connection = db.connect_database(path)
    try:
        columns = _textbook_columns(connection)
        schema_versions = _schema_versions(connection)
        builtin_rows = connection.execute(
            "SELECT title, source FROM textbooks WHERE is_builtin = 1 ORDER BY id"
        ).fetchall()
        custom = connection.execute(
            "SELECT title, description, content, source, is_builtin FROM textbooks WHERE title = ?",
            ("旧版自编教材",),
        ).fetchone()
        total = int(connection.execute("SELECT COUNT(*) FROM textbooks").fetchone()[0])
    finally:
        connection.close()

    assert "source" in columns
    assert schema_versions == [1, 2, 3]
    assert total == len(textbooks.BUILTIN_TEXTBOOKS) + 1
    assert {row["title"]: row["source"] for row in builtin_rows} == _expected_builtin_sources()
    assert custom is not None
    assert custom["description"] == "旧库中已有的自编教材"
    assert custom["content"] == "旧正文内容"
    assert custom["source"] == ""
    assert custom["is_builtin"] == 0


def test_initialize_database_is_idempotent_for_source(tmp_path: Path) -> None:
    """重复初始化不重复加列、不回填自编来源、不重复写入内置教材。"""
    path = tmp_path / "legacy.db"
    _create_legacy_database(path)
    db.initialize_database(path)
    db.initialize_database(path)

    connection = db.connect_database(path)
    try:
        columns = _textbook_columns(connection)
        schema_versions = _schema_versions(connection)
        builtin_count = int(
            connection.execute("SELECT COUNT(*) FROM textbooks WHERE is_builtin = 1").fetchone()[0]
        )
        custom = connection.execute(
            "SELECT source FROM textbooks WHERE title = ?", ("旧版自编教材",)
        ).fetchone()
        migration_count = int(
            connection.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0]
        )
    finally:
        connection.close()

    assert "source" in columns
    assert schema_versions == [1, 2, 3]
    assert migration_count == 3
    assert builtin_count == len(textbooks.BUILTIN_TEXTBOOKS)
    assert custom is not None
    assert custom["source"] == ""


def test_migration_3_skips_existing_source_column(tmp_path: Path) -> None:
    """旧库已存在 source 列但未记录版本 3 时，迁移只回填内置来源而不重复加列。"""
    path = tmp_path / "partial.db"
    _create_legacy_database(path)
    connection = db.connect_database(path)
    try:
        connection.execute("ALTER TABLE textbooks ADD COLUMN source TEXT NOT NULL DEFAULT ''")
        connection.execute(
            "UPDATE textbooks SET source = ? WHERE title = ?",
            ("管理员手填来源", "旧版自编教材"),
        )
        connection.commit()
    finally:
        connection.close()

    db.initialize_database(path)

    connection = db.connect_database(path)
    try:
        columns = _textbook_columns(connection)
        schema_versions = _schema_versions(connection)
        builtin_rows = connection.execute(
            "SELECT title, source FROM textbooks WHERE is_builtin = 1 ORDER BY id"
        ).fetchall()
        custom = connection.execute(
            "SELECT source FROM textbooks WHERE title = ?", ("旧版自编教材",)
        ).fetchone()
    finally:
        connection.close()

    assert "source" in columns
    assert schema_versions == [1, 2, 3]
    assert {row["title"]: row["source"] for row in builtin_rows} == _expected_builtin_sources()
    assert custom is not None
    assert custom["source"] == "管理员手填来源"


def test_textbook_api_create_edit_detail_and_list_source(
    client: TestClient,
    admin_headers: dict[str, str],
    teacher: dict[str, Any],
) -> None:
    """管理员创建/编辑来源后，详情与列表均返回；教师可读到内置与自编来源。"""
    teacher_headers = teacher["headers"]

    builtin_list = client.get("/api/textbooks", headers=teacher_headers)
    assert builtin_list.status_code == 200, builtin_list.text
    builtin_items = builtin_list.json()["items"]
    assert {item["source"] for item in builtin_items} == set(_expected_builtin_sources().values())

    builtin_detail = client.get(f"/api/textbooks/{builtin_items[0]['id']}", headers=teacher_headers)
    assert builtin_detail.status_code == 200
    assert builtin_detail.json()["source"] == builtin_items[0]["source"]

    created = client.post(
        "/api/textbooks",
        json={
            "title": "公开出版教材摘录",
            "description": "用于教材来源测试",
            "source": "某出版社《盲文语文》三年级上册，公开课文摘录",
            "content": "测试正文",
        },
        headers=admin_headers,
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["source"] == "某出版社《盲文语文》三年级上册，公开课文摘录"
    textbook_id = int(body["id"])

    detail = client.get(f"/api/textbooks/{textbook_id}", headers=teacher_headers)
    assert detail.status_code == 200
    assert detail.json()["source"] == "某出版社《盲文语文》三年级上册，公开课文摘录"

    listed = client.get("/api/textbooks", params={"q": "公开出版"}, headers=teacher_headers)
    assert listed.status_code == 200
    assert [item["source"] for item in listed.json()["items"]] == [
        "某出版社《盲文语文》三年级上册，公开课文摘录"
    ]

    patched = client.patch(
        f"/api/textbooks/{textbook_id}",
        json={"source": "  管理员自编，结合课堂练习整理  "},
        headers=admin_headers,
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["source"] == "管理员自编，结合课堂练习整理"

    untouched = client.patch(
        f"/api/textbooks/{textbook_id}",
        json={"description": "只更新简介"},
        headers=admin_headers,
    )
    assert untouched.status_code == 200
    assert untouched.json()["description"] == "只更新简介"
    assert untouched.json()["source"] == "管理员自编，结合课堂练习整理"

    cleared = client.patch(
        f"/api/textbooks/{textbook_id}",
        json={"source": "   "},
        headers=admin_headers,
    )
    assert cleared.status_code == 200
    assert cleared.json()["source"] == ""

    listed_after_clear = client.get(
        "/api/textbooks", params={"q": "公开出版"}, headers=teacher_headers
    )
    assert listed_after_clear.status_code == 200
    assert listed_after_clear.json()["items"][0]["source"] == ""


def test_textbook_source_defaults_empty_and_validates_length(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    """不填来源时默认为空串，来源超过上限在创建与编辑时都被拒绝。"""
    created = client.post(
        "/api/textbooks",
        json={"title": "不填来源的自编教材", "content": "自编正文"},
        headers=admin_headers,
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["source"] == ""
    textbook_id = int(body["id"])

    too_long = "源" * (SOURCE_MAX_LENGTH + 1)
    rejected_create = client.post(
        "/api/textbooks",
        json={"title": "来源超长", "source": too_long},
        headers=admin_headers,
    )
    assert rejected_create.status_code == 422

    rejected_update = client.patch(
        f"/api/textbooks/{textbook_id}",
        json={"source": too_long},
        headers=admin_headers,
    )
    assert rejected_update.status_code == 422

    boundary = "源" * SOURCE_MAX_LENGTH
    accepted = client.patch(
        f"/api/textbooks/{textbook_id}",
        json={"source": boundary},
        headers=admin_headers,
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["source"] == boundary


def test_builtin_textbook_source_can_be_edited(
    client: TestClient,
    admin_headers: dict[str, str],
    teacher: dict[str, Any],
) -> None:
    """内置教材的来源可由管理员修订，并保留内置标记。"""
    listed = client.get("/api/textbooks", headers=admin_headers)
    assert listed.status_code == 200
    builtin = next(item for item in listed.json()["items"] if item["is_builtin"])
    updated_source = "公版古诗，据《全唐诗》通行本整理，管理员校订"
    patched = client.patch(
        f"/api/textbooks/{builtin['id']}",
        json={"source": updated_source},
        headers=admin_headers,
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["source"] == updated_source
    assert patched.json()["is_builtin"] is True
    detail = client.get(f"/api/textbooks/{builtin['id']}", headers=teacher["headers"])
    assert detail.status_code == 200
    assert detail.json()["source"] == updated_source
