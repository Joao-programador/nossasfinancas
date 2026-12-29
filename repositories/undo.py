from __future__ import annotations

import json
import sqlite3
from typing import Any

from repositories.connection import db_session

MAX_UNDO_ITEMS = 30


def _hydrate_undo(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if not row:
        return None
    item = dict(row)
    item["is_undone"] = bool(item.get("is_undone"))
    raw_json = item.get("inverse_payload_json") or "{}"
    try:
        parsed = json.loads(raw_json)
        item["inverse_payload"] = parsed if isinstance(parsed, dict) else {}
    except (TypeError, ValueError):
        item["inverse_payload"] = {}
    return item


def push_undo(action_label: str, action_type: str, inverse_payload: dict[str, Any]) -> int:
    clean_label = (action_label or "Ação").strip()[:120]
    clean_type = (action_type or "").strip()[:60]
    payload_json = json.dumps(inverse_payload or {}, ensure_ascii=False)
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO undo_history (action_label, action_type, inverse_payload_json, is_undone)
            VALUES (?, ?, ?, 0)
            """,
            (clean_label, clean_type, payload_json),
        )
        new_id = int(cur.lastrowid)
        conn.execute(
            """
            DELETE FROM undo_history
            WHERE id NOT IN (
                SELECT id FROM undo_history ORDER BY id DESC LIMIT ?
            )
            """,
            (MAX_UNDO_ITEMS,),
        )
        return new_id


def fetch_undo(undo_id: int) -> dict[str, Any] | None:
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM undo_history WHERE id = ?",
            (int(undo_id),),
        ).fetchone()
    return _hydrate_undo(row)


def fetch_latest_undo() -> dict[str, Any] | None:
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM undo_history WHERE is_undone = 0 ORDER BY id DESC LIMIT 1"
        ).fetchone()
    return _hydrate_undo(row)


def mark_undone(undo_id: int) -> bool:
    with db_session() as conn:
        cur = conn.execute(
            "UPDATE undo_history SET is_undone = 1 WHERE id = ? AND is_undone = 0",
            (int(undo_id),),
        )
        return cur.rowcount > 0
