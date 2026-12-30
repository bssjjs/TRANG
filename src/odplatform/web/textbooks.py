"""盲文参考表与教材库：内置对照表、示例课文、收藏和转写候选词句。

参考表由 ``odplatform.braille.tables`` 的规则生成，同一码位可能有多种角色时合并展示，
并明确标注“已确认 / 初步 / 需结合语境 / 需数字符引导 / 未确认”；标点、字母等规则
的来源写进 note，不把初步映射伪装成定论。
"""

import re
import sqlite3
from pathlib import Path
from typing import Any

from odplatform.braille import tables
from odplatform.web import db
from odplatform.web.errors import InvalidInputError, NotFoundError
from odplatform.web.schemas import TextbookCreate, TextbookUpdate

BUILTIN_TEXTBOOKS: tuple[dict[str, str], ...] = (
    {
        "title": "静夜思（示例课文）",
        "description": "公版古诗，示例课文；可用于收藏并在转写时提供候选词句。",
        "source": "公版古诗，李白《静夜思》，据《全唐诗》通行本整理，示例课文",
        "content": "静夜思\n床前明月光，疑是地上霜。\n举头望明月，低头思故乡。",
    },
    {
        "title": "春晓（示例课文）",
        "description": "公版古诗，示例课文；可用于收藏并在转写时提供候选词句。",
        "source": "公版古诗，孟浩然《春晓》，据《全唐诗》通行本整理，示例课文",
        "content": "春晓\n春眠不觉晓，处处闻啼鸟。\n夜来风雨声，花落知多少。",
    },
    {
        "title": "登鹳雀楼（示例课文）",
        "description": "公版古诗，示例课文；可用于收藏并在转写时提供候选词句。",
        "source": "公版古诗，王之涣《登鹳雀楼》，据《全唐诗》通行本整理，示例课文",
        "content": "登鹳雀楼\n白日依山尽，黄河入海流。\n欲穷千里目，更上一层楼。",
    },
)

_TONE_NAMES = {1: "阴平（一声）", 2: "阳平（二声）", 3: "上声（三声）", 4: "去声（四声）"}

_SOURCE_URLS = {
    tables.SOURCE_G1: tables.SOURCE_G1_URL,
    tables.SOURCE_CBS: tables.SOURCE_CBS_URL,
}


def _format_sources(sources: list[str]) -> str:
    """把来源名称去重并附上公开链接，写成参考表 note 中的来源说明。"""
    formatted: list[str] = []
    for source in sources:
        url = _SOURCE_URLS.get(source)
        text = f"{source}（{url}）" if url else source
        if text not in formatted:
            formatted.append(text)
    return "来源：" + "；".join(formatted)


def _format_cells(cells: tuple[tuple[int, ...], ...]) -> str:
    """把多格标点的点位序列写成 (5)+(2,3) 这样的说明。"""
    return "+".join("(" + ",".join(str(dot) for dot in pattern) + ")" for pattern in cells)


def _merge_reference(
    entries: dict[str, dict[str, Any]],
    pattern: tuple[int, ...],
    *,
    category: str,
    meaning: str,
    status: str,
    note: str = "",
    source: str = "",
    auto_transcribe: bool = False,
) -> None:
    """把一个码位的角色合并进按 bNN 编号索引的参考表条目。"""
    code = tables.label_from_pattern(pattern)
    item = entries.setdefault(
        code,
        {
            "code": code,
            "mask": tables.mask_from_pattern(pattern),
            "dots": "、".join(str(dot) for dot in sorted(pattern)),
            "categories": [],
            "meanings": [],
            "statuses": [],
            "notes": [],
            "sources": [],
            "auto": False,
        },
    )
    for key, value in (
        ("categories", category),
        ("meanings", meaning),
        ("statuses", status),
    ):
        if value and value not in item[key]:
            item[key].append(value)
    if note and note not in item["notes"]:
        item["notes"].append(note)
    for part in (part.strip() for part in source.split("；")):
        if part and part not in item["sources"]:
            item["sources"].append(part)
    item["auto"] = item["auto"] or auto_transcribe


def build_reference_rows() -> list[dict[str, Any]]:
    """从现行盲文规则表生成 63 个码位的完整参考条目。"""
    entries: dict[str, dict[str, Any]] = {}
    for pattern, value in tables.INITIALS.items():
        notes: list[str] = []
        if "/" in value:
            notes.append(f"{value} 共用同一码位")
        contraction = tables.INITIAL_CONTRACTIONS.get(value)
        if contraction:
            notes.append(f"单独成音节时读 {contraction}")
        _merge_reference(
            entries,
            pattern,
            category="声母",
            meaning=value,
            status="已确认",
            note="；".join(notes),
            source=tables.SOURCE_CORE,
            auto_transcribe=True,
        )
    for pattern, value in tables.FINALS.items():
        note = ""
        zero = tables.ZERO_INITIAL_SPELLING.get(value)
        if zero:
            note = f"零声母时写作 {zero}"
        _merge_reference(
            entries,
            pattern,
            category="韵母",
            meaning=value,
            status="已确认",
            note=note,
            source=tables.SOURCE_CORE,
            auto_transcribe=True,
        )
    for pattern, tone in tables.TONE_MARKS.items():
        _merge_reference(
            entries,
            pattern,
            category="声调",
            meaning=_TONE_NAMES.get(tone, str(tone)),
            status="已确认",
            source=tables.SOURCE_CORE,
            auto_transcribe=True,
        )
    _merge_reference(
        entries,
        tables.NUMBER_SIGN,
        category="数字",
        meaning="数字符（引导后面的数字）",
        status="需数字符引导",
        source=f"{tables.SOURCE_CORE}；{tables.SOURCE_G1}",
        auto_transcribe=False,
    )
    for pattern, digit in tables.DIGITS.items():
        _merge_reference(
            entries,
            pattern,
            category="数字",
            meaning=digit,
            status="需数字符引导",
            note="仅在前方有数字符时表示数字",
            source=f"{tables.SOURCE_CORE}；{tables.SOURCE_G1}",
            auto_transcribe=False,
        )
    for rule in tables.PUNCTUATION_RULES:
        if rule.pair is not None:
            meaning = f"{rule.pair[0]} / {rule.pair[1]}（{rule.name}）"
        else:
            meaning = f"{rule.text}（{rule.name}）"
        status = "已确认" if rule.status == tables.STATUS_CONFIRMED else "初步"
        note = rule.note
        if len(rule.cells) > 1:
            combination = f"组合标点共 {len(rule.cells)} 格：{_format_cells(rule.cells)}"
            note = f"{note}；{combination}" if note else combination
        for pattern in rule.cells:
            _merge_reference(
                entries,
                pattern,
                category="标点",
                meaning=meaning,
                status=status,
                note=note,
                source=rule.source,
                auto_transcribe=rule.decode,
            )
    for pattern in sorted(tables.SILENT_MARKS):
        _merge_reference(
            entries,
            pattern,
            category="标记",
            meaning="静音/分隔标记",
            status="初步",
            note="现行盲文规范中该点位为冒号；DSBI 样本常作静默/分隔标记，自动转写时跳过、不输出字符，避免误写成冒号",
            source=f"{tables.SOURCE_G1}；{tables.SOURCE_DSBI}",
            auto_transcribe=False,
        )
    for pattern, value in tables.INITIALS.items():
        contraction = tables.INITIAL_CONTRACTIONS.get(value)
        if contraction:
            _merge_reference(
                entries,
                pattern,
                category="缩写",
                meaning=f"{value} → {contraction}（{_contraction_word(contraction)}）",
                status="需结合语境",
                note="省略韵母或声调时需结合词库与上下文消歧",
                source=tables.SOURCE_CORE,
                auto_transcribe=True,
            )
    for rule in tables.LATIN_RULES:
        category = "字母符号" if rule.is_sign else "字母"
        meaning = rule.meaning if rule.is_sign else f"拉丁字母 {rule.meaning}"
        status = "已确认" if rule.status == tables.STATUS_CONFIRMED else "初步"
        _merge_reference(
            entries,
            rule.pattern,
            category=category,
            meaning=meaning,
            status=status,
            note=rule.note,
            source=rule.source,
            auto_transcribe=True,
        )
    for pattern in tables.UNASSIGNED_PATTERNS:
        _merge_reference(
            entries,
            pattern,
            category="未收录",
            meaning="未收录点位模式",
            status="未确认",
            note="现行盲文核心规则与 g1 表中没有可核对的单格含义，解码输出未知占位并标为可疑",
            source=tables.SOURCE_G1,
            auto_transcribe=False,
        )
    rows: list[dict[str, Any]] = []
    for item in sorted(entries.values(), key=lambda value: value["mask"]):
        notes = [*item["notes"]]
        if item["sources"]:
            notes.append(_format_sources(item["sources"]))
        rows.append(
            {
                "code": item["code"],
                "mask": item["mask"],
                "dots": item["dots"],
                "category": " / ".join(item["categories"]),
                "meaning": "；".join(item["meanings"]),
                "status": " / ".join(item["statuses"]),
                "note": "；".join(notes),
                "auto_transcribe": item["auto"],
            }
        )
    return rows


def _contraction_word(pinyin: str) -> str:
    """把缩写读音转成常见汉字示例，仅用于参考表说明。"""
    examples = {
        "bu": "不",
        "de": "的/得/地",
        "ge": "个",
        "he": "和",
        "le": "了",
        "men": "们",
        "shi": "是",
        "zhi": "之/只",
        "chi": "吃",
        "ri": "日",
        "zi": "子/字",
        "ci": "次/此",
        "si": "四/思",
    }
    return examples.get(pinyin, pinyin)


def seed_reference(connection: sqlite3.Connection) -> None:
    """写入或刷新由规则表生成的盲文参考表。"""
    rows = build_reference_rows()
    connection.executemany(
        "INSERT INTO braille_reference(code, mask, dots, category, meaning, status, note, "
        "auto_transcribe) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(code) DO UPDATE SET mask = excluded.mask, dots = excluded.dots, "
        "category = excluded.category, meaning = excluded.meaning, status = excluded.status, "
        "note = excluded.note, auto_transcribe = excluded.auto_transcribe",
        [
            (
                row["code"],
                row["mask"],
                row["dots"],
                row["category"],
                row["meaning"],
                row["status"],
                row["note"],
                1 if row["auto_transcribe"] else 0,
            )
            for row in rows
        ],
    )
    connection.commit()


def seed_builtin_textbooks(connection: sqlite3.Connection) -> None:
    """首次初始化时写入示例课文及其公开来源说明。"""
    now = db.utc_now()
    for item in BUILTIN_TEXTBOOKS:
        connection.execute(
            "INSERT INTO textbooks(title, description, content, source, is_builtin, is_active, "
            "created_by, created_at, updated_at) VALUES (?, ?, ?, ?, 1, 1, NULL, ?, ?)",
            (item["title"], item["description"], item["content"], item["source"], now, now),
        )


def extract_preferred_phrases(text: str, *, limit: int = 80) -> list[str]:
    """从教材标题/正文中提取用于转写候选加权的连续中文片段。"""
    phrases: list[str] = []
    for chunk in re.split(r"[^\u4e00-\u9fff]+", text):
        cleaned = chunk.strip()
        if 2 <= len(cleaned) <= 24 and cleaned not in phrases:
            phrases.append(cleaned)
        if len(phrases) >= limit:
            break
    return phrases


def _textbook_public(row: sqlite3.Row, *, favorite: bool) -> dict[str, Any]:
    data = dict(row)
    data["is_builtin"] = bool(data["is_builtin"])
    data["is_active"] = bool(data["is_active"])
    data["favorite"] = bool(favorite)
    return data


def _favorite_ids(connection: sqlite3.Connection, user_id: int | None) -> set[int]:
    if user_id is None:
        return set()
    rows = connection.execute(
        "SELECT textbook_id FROM textbook_favorites WHERE user_id = ?", (user_id,)
    ).fetchall()
    return {int(row["textbook_id"]) for row in rows}


def list_textbooks(
    *,
    user_id: int | None,
    q: str | None = None,
    favorite_only: bool = False,
    include_inactive: bool = False,
    db_path: Path | None = None,
) -> list[dict[str, Any]]:
    """检索教材；普通列表默认只看启用中的教材。"""
    sql = "SELECT t.* FROM textbooks t WHERE 1 = 1"
    params: list[Any] = []
    if not include_inactive:
        sql += " AND t.is_active = 1"
    if favorite_only and user_id is not None:
        sql += " AND EXISTS (SELECT 1 FROM textbook_favorites f WHERE f.textbook_id = t.id AND f.user_id = ?)"
        params.append(user_id)
    if q and q.strip():
        like = f"%{q.strip()}%"
        sql += " AND (t.title LIKE ? OR t.description LIKE ? OR t.content LIKE ?)"
        params.extend([like, like, like])
    sql += " ORDER BY t.is_builtin DESC, t.id"
    with db.db_session(db_path) as connection:
        rows = connection.execute(sql, params).fetchall()
        favorites = _favorite_ids(connection, user_id)
    return [_textbook_public(row, favorite=int(row["id"]) in favorites) for row in rows]


def get_textbook(
    textbook_id: int,
    *,
    user_id: int | None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """读取单本教材。"""
    with db.db_session(db_path) as connection:
        row = connection.execute("SELECT * FROM textbooks WHERE id = ?", (textbook_id,)).fetchone()
        favorites = _favorite_ids(connection, user_id)
    if row is None:
        raise NotFoundError("教材不存在")
    return _textbook_public(row, favorite=int(row["id"]) in favorites)


def create_textbook(
    payload: TextbookCreate, *, actor_id: int, db_path: Path | None = None
) -> dict[str, Any]:
    """创建教材（调用方负责管理员权限检查）。"""
    title = payload.title.strip()
    if not title:
        raise InvalidInputError("教材标题不能为空")
    now = db.utc_now()
    with db.db_session(db_path) as connection:
        cursor = connection.execute(
            "INSERT INTO textbooks(title, description, content, source, is_builtin, is_active, "
            "created_by, created_at, updated_at) VALUES (?, ?, ?, ?, 0, ?, ?, ?, ?)",
            (
                title,
                payload.description.strip(),
                payload.content,
                payload.source.strip(),
                1 if payload.is_active else 0,
                actor_id,
                now,
                now,
            ),
        )
        row = connection.execute(
            "SELECT * FROM textbooks WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()
    return _textbook_public(row, favorite=False)


def update_textbook(
    textbook_id: int,
    payload: TextbookUpdate,
    *,
    user_id: int | None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """修改教材的标题、简介、来源、正文或启用状态。"""
    fields = payload.model_fields_set
    with db.db_session(db_path) as connection:
        row = connection.execute("SELECT * FROM textbooks WHERE id = ?", (textbook_id,)).fetchone()
        if row is None:
            raise NotFoundError("教材不存在")
        updates = dict(row)
        if "title" in fields and payload.title is not None:
            title = payload.title.strip()
            if not title:
                raise InvalidInputError("教材标题不能为空")
            updates["title"] = title
        if "description" in fields and payload.description is not None:
            updates["description"] = payload.description.strip()
        if "source" in fields and payload.source is not None:
            updates["source"] = payload.source.strip()
        if "content" in fields and payload.content is not None:
            updates["content"] = payload.content
        if "is_active" in fields and payload.is_active is not None:
            updates["is_active"] = 1 if payload.is_active else 0
        connection.execute(
            "UPDATE textbooks SET title = ?, description = ?, content = ?, source = ?, "
            "is_active = ?, updated_at = ? WHERE id = ?",
            (
                updates["title"],
                updates["description"],
                updates["content"],
                updates["source"],
                updates["is_active"],
                db.utc_now(),
                textbook_id,
            ),
        )
        favorite = textbook_id in _favorite_ids(connection, user_id)
        updated = connection.execute(
            "SELECT * FROM textbooks WHERE id = ?", (textbook_id,)
        ).fetchone()
    return _textbook_public(updated, favorite=favorite)


def delete_textbook(textbook_id: int, *, db_path: Path | None = None) -> None:
    """删除教材；收藏关系级联删除，历史识别记录保留但不再关联它。"""
    with db.db_session(db_path) as connection:
        cursor = connection.execute("DELETE FROM textbooks WHERE id = ?", (textbook_id,))
        if cursor.rowcount == 0:
            raise NotFoundError("教材不存在")


def set_favorite(
    textbook_id: int,
    user_id: int,
    favorite: bool,
    *,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """收藏或取消收藏教材；重复收藏/取消是幂等的。"""
    with db.db_session(db_path) as connection:
        row = connection.execute("SELECT id FROM textbooks WHERE id = ?", (textbook_id,)).fetchone()
        if row is None:
            raise NotFoundError("教材不存在")
        if favorite:
            connection.execute(
                "INSERT OR IGNORE INTO textbook_favorites(user_id, textbook_id, created_at) "
                "VALUES (?, ?, ?)",
                (user_id, textbook_id, db.utc_now()),
            )
        else:
            connection.execute(
                "DELETE FROM textbook_favorites WHERE user_id = ? AND textbook_id = ?",
                (user_id, textbook_id),
            )
    return {"textbook_id": textbook_id, "favorite": favorite}


def phrases_for_recognition(
    connection: sqlite3.Connection,
    user_id: int,
    *,
    use_textbook: bool,
    textbook_id: int | None,
) -> tuple[list[str], int | None, list[int]]:
    """计算本次识别要使用的教材候选词句。

    指定 ``textbook_id`` 时只用该教材（即使未收藏）；否则使用当前用户收藏的启用教材。
    返回 ``(词句列表, 记录到识别结果里的教材编号, 来源教材编号列表)``。
    """
    if not use_textbook:
        return [], None, []
    rows: list[sqlite3.Row]
    if textbook_id is not None:
        row = connection.execute("SELECT * FROM textbooks WHERE id = ?", (textbook_id,)).fetchone()
        if row is None:
            raise NotFoundError("所选教材不存在")
        if not row["is_active"]:
            raise InvalidInputError(
                "所选教材已停用",
                hint="请在教材库中启用该教材，或取消指定教材后使用收藏教材",
            )
        rows = [row]
    else:
        rows = connection.execute(
            "SELECT t.* FROM textbooks t JOIN textbook_favorites f ON f.textbook_id = t.id "
            "WHERE f.user_id = ? AND t.is_active = 1 ORDER BY t.id",
            (user_id,),
        ).fetchall()
    phrases: list[str] = []
    for row in rows:
        for phrase in extract_preferred_phrases(f"{row['title']}\n{row['content']}"):
            if phrase not in phrases:
                phrases.append(phrase)
    used_ids = [int(row["id"]) for row in rows]
    recorded_id = textbook_id if textbook_id is not None else None
    return phrases[:120], recorded_id, used_ids


def list_reference(
    *,
    category: str | None = None,
    q: str | None = None,
    db_path: Path | None = None,
) -> list[dict[str, Any]]:
    """查询盲文参考表，可按类别或关键字过滤。"""
    sql = "SELECT * FROM braille_reference WHERE 1 = 1"
    params: list[Any] = []
    if category and category.strip():
        sql += " AND category LIKE ?"
        params.append(f"%{category.strip()}%")
    if q and q.strip():
        like = f"%{q.strip()}%"
        sql += (
            " AND (code LIKE ? OR dots LIKE ? OR meaning LIKE ? OR category LIKE ? OR note LIKE ?)"
        )
        params.extend([like, like, like, like, like])
    sql += " ORDER BY mask"
    with db.db_session(db_path) as connection:
        rows = connection.execute(sql, params).fetchall()
    return [
        {
            **dict(row),
            "auto_transcribe": bool(row["auto_transcribe"]),
        }
        for row in rows
    ]


def textbook_rows_for_ids(connection: sqlite3.Connection, ids: list[int]) -> list[sqlite3.Row]:
    """按编号读取教材行，保留传入顺序，供识别流程记录来源。"""
    if not ids:
        return []
    placeholders = ",".join("?" for _ in ids)
    rows = connection.execute(
        f"SELECT * FROM textbooks WHERE id IN ({placeholders})", ids
    ).fetchall()
    by_id = {int(row["id"]): row for row in rows}
    return [by_id[item] for item in ids if item in by_id]
