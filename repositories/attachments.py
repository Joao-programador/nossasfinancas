from __future__ import annotations

import sqlite3
from typing import Any

from repositories.connection import db_session

VALID_ENTITY_TYPES: tuple[str, ...] = (
    "entry",
    "repair",
    "asset",
    "trip",
    "vault",
    "date_idea",
)


def create_attachment(
    entity_type: str,
    entity_id: int,
    month: str | None,
    original_name: str,
    stored_name: str,
    mime_type: str,
    size_bytes: int,
    warranty_until: str | None = None,
) -> int:
    clean_entity = str(entity_type or "").strip()
    if clean_entity not in VALID_ENTITY_TYPES:
        raise ValueError(f"entity_type invalido: {clean_entity}")
    clean_month = str(month or "").strip() or None
    clean_warranty = str(warranty_until or "").strip() or None
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO attachments (
                entity_type,
                entity_id,
                month,
                original_name,
                stored_name,
                mime_type,
                size_bytes,
                warranty_until
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                clean_entity,
                int(entity_id),
                clean_month,
                str(original_name),
                str(stored_name),
                str(mime_type),
                int(size_bytes),
                clean_warranty,
            ),
        )
        return int(cur.lastrowid)


def fetch_attachments(
    conn: sqlite3.Connection,
    entity_type: str,
    entity_id: int,
) -> list[dict[str, Any]]:
    clean_entity = str(entity_type or "").strip()
    if clean_entity not in VALID_ENTITY_TYPES:
        return []
    rows = conn.execute(
        """
        SELECT id, entity_type, entity_id, month, original_name, stored_name,
               mime_type, size_bytes, warranty_until, created_at
        FROM attachments
        WHERE entity_type = ? AND entity_id = ?
        ORDER BY id DESC
        """,
        (clean_entity, int(entity_id)),
    ).fetchall()
    return [dict(r) for r in rows]


def fetch_attachment(attachment_id: int) -> dict[str, Any] | None:
    with db_session() as conn:
        row = conn.execute(
            """
            SELECT id, entity_type, entity_id, month, original_name, stored_name,
                   mime_type, size_bytes, warranty_until, created_at
            FROM attachments
            WHERE id = ?
            """,
            (int(attachment_id),),
        ).fetchone()
        return dict(row) if row is not None else None


def delete_attachment(attachment_id: int) -> dict[str, Any] | None:
    with db_session() as conn:
        row = conn.execute(
            """
            SELECT id, entity_type, entity_id, month, original_name, stored_name,
                   mime_type, size_bytes, warranty_until, created_at
            FROM attachments
            WHERE id = ?
            """,
            (int(attachment_id),),
        ).fetchone()
        if row is None:
            return None
        conn.execute("DELETE FROM attachments WHERE id = ?", (int(attachment_id),))
        return dict(row)
