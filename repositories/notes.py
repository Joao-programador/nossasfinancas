from __future__ import annotations

import sqlite3
from typing import Any

from repositories.connection import db_session


def fetch_notes(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM notes_plan ORDER BY is_done ASC, id DESC"
    ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        item["is_done"] = bool(item["is_done"])
        out.append(item)
    return out


def fetch_note(conn: sqlite3.Connection, note_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM notes_plan WHERE id = ?", (note_id,)).fetchone()
    if not row:
        return None
    item = dict(row)
    item["is_done"] = bool(item["is_done"])
    return item


def create_note(
    text: str,
    kind: str,
    estimated_saving: float | None,
    owner: str,
    *,
    wait_until_date: str | None = None,
    wish_status: str | None = None,
    decided_at: str | None = None,
) -> int:
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO notes_plan (
                text, kind, estimated_saving, owner, is_done,
                wait_until_date, wish_status, decided_at
            )
            VALUES (?, ?, ?, ?, 0, ?, ?, ?)
            """,
            (
                text,
                kind,
                round(estimated_saving, 2) if estimated_saving is not None else None,
                owner,
                (wait_until_date or "").strip() or None,
                wish_status or None,
                decided_at or None,
            ),
        )
        return int(cur.lastrowid)


def update_note(
    note_id: int,
    *,
    text: str,
    kind: str,
    estimated_saving: float | None,
    owner: str,
    wait_until_date: str | None = None,
    wish_status: str | None = None,
    decided_at: str | None = None,
) -> bool:
    with db_session() as conn:
        cur = conn.execute(
            """
            UPDATE notes_plan
            SET text = ?, kind = ?, estimated_saving = ?, owner = ?,
                wait_until_date = ?, wish_status = ?, decided_at = ?
            WHERE id = ?
            """,
            (
                text,
                kind,
                round(estimated_saving, 2) if estimated_saving is not None else None,
                owner,
                (wait_until_date or "").strip() or None,
                wish_status or None,
                decided_at or None,
                note_id,
            ),
        )
        return cur.rowcount > 0


def toggle_note_done(note_id: int) -> bool | None:
    with db_session() as conn:
        row = conn.execute("SELECT is_done FROM notes_plan WHERE id = ?", (note_id,)).fetchone()
        if not row:
            return None
        new_val = 0 if row["is_done"] else 1
        conn.execute("UPDATE notes_plan SET is_done = ? WHERE id = ?", (new_val, note_id))
        return bool(new_val)


def delete_note(note_id: int) -> bool:
    with db_session() as conn:
        cur = conn.execute("DELETE FROM notes_plan WHERE id = ?", (note_id,))
        return cur.rowcount > 0


def save_free_notes(text: str) -> None:
    with db_session() as conn:
        conn.execute(
            "UPDATE settings SET free_notes = ?, updated_at = CURRENT_TIMESTAMP WHERE id = 1",
            (text,),
        )
