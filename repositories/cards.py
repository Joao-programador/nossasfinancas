from __future__ import annotations

import sqlite3
from typing import Any

from repositories.connection import db_session

VALID_OWNERS = ("p1", "p2", "couple")
VALID_COLOR_KEYS = ("green", "rose", "red")
VALID_STATEMENT_STATUSES = ("open", "closed", "paid", "partial")


def _clamp_day(value: int) -> int:
    return max(1, min(31, int(value)))


def list_cards(conn: sqlite3.Connection, *, active_only: bool = False) -> list[dict[str, Any]]:
    sql = "SELECT * FROM credit_cards"
    params: tuple[Any, ...] = ()
    if active_only:
        sql += " WHERE is_active = 1"
    sql += " ORDER BY is_active DESC, name COLLATE NOCASE ASC"
    rows = conn.execute(sql, params).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        item["is_active"] = bool(item["is_active"])
        item["credit_limit"] = float(item["credit_limit"] or 0.0)
        out.append(item)
    return out


def get_card(conn: sqlite3.Connection, card_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM credit_cards WHERE id = ?", (int(card_id),)).fetchone()
    if not row:
        return None
    item = dict(row)
    item["is_active"] = bool(item["is_active"])
    item["credit_limit"] = float(item["credit_limit"] or 0.0)
    return item


def create_card(
    *,
    name: str,
    owner: str = "couple",
    closing_day: int = 15,
    due_day: int = 22,
    credit_limit: float = 0.0,
    color_key: str = "rose",
    is_active: bool = True,
) -> int:
    clean_name = name.strip()[:60]
    clean_owner = owner if owner in VALID_OWNERS else "couple"
    clean_color = color_key if color_key in VALID_COLOR_KEYS else "rose"
    clean_closing = _clamp_day(closing_day)
    clean_due = _clamp_day(due_day)
    clean_limit = max(0.0, round(float(credit_limit), 2))
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO credit_cards (name, owner, closing_day, due_day, credit_limit, color_key, is_active)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                clean_name,
                clean_owner,
                clean_closing,
                clean_due,
                clean_limit,
                clean_color,
                1 if is_active else 0,
            ),
        )
        return int(cur.lastrowid)


def update_card(
    card_id: int,
    *,
    name: str,
    owner: str = "couple",
    closing_day: int = 15,
    due_day: int = 22,
    credit_limit: float = 0.0,
    color_key: str = "rose",
    is_active: bool = True,
) -> bool:
    clean_name = name.strip()[:60]
    clean_owner = owner if owner in VALID_OWNERS else "couple"
    clean_color = color_key if color_key in VALID_COLOR_KEYS else "rose"
    clean_closing = _clamp_day(closing_day)
    clean_due = _clamp_day(due_day)
    clean_limit = max(0.0, round(float(credit_limit), 2))
    with db_session() as conn:
        existing = conn.execute("SELECT name FROM credit_cards WHERE id = ?", (int(card_id),)).fetchone()
        if not existing:
            return False
        cur = conn.execute(
            """
            UPDATE credit_cards
            SET name = ?, owner = ?, closing_day = ?, due_day = ?,
                credit_limit = ?, color_key = ?, is_active = ?
            WHERE id = ?
            """,
            (
                clean_name,
                clean_owner,
                clean_closing,
                clean_due,
                clean_limit,
                clean_color,
                1 if is_active else 0,
                int(card_id),
            ),
        )
        if existing["name"] != clean_name:
            conn.execute(
                "UPDATE entries SET card_name = ? WHERE card_id = ?",
                (clean_name, int(card_id)),
            )
        return cur.rowcount > 0


def delete_card(card_id: int) -> bool:
    with db_session() as conn:
        cur = conn.execute("DELETE FROM credit_cards WHERE id = ?", (int(card_id),))
        return cur.rowcount > 0


def get_statement(conn: sqlite3.Connection, card_id: int, month: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM card_statements WHERE card_id = ? AND month = ?",
        (int(card_id), month),
    ).fetchone()
    if not row:
        return None
    item = dict(row)
    item["paid_amount"] = float(item["paid_amount"] or 0.0)
    return item


def list_statements_for_month(conn: sqlite3.Connection, month: str) -> dict[int, dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM card_statements WHERE month = ?",
        (month,),
    ).fetchall()
    out: dict[int, dict[str, Any]] = {}
    for r in rows:
        item = dict(r)
        item["paid_amount"] = float(item["paid_amount"] or 0.0)
        out[int(item["card_id"])] = item
    return out


def upsert_statement(
    conn: sqlite3.Connection,
    card_id: int,
    month: str,
    status: str,
    paid_amount: float = 0.0,
    paid_at: str | None = None,
) -> None:
    clean_status = status if status in VALID_STATEMENT_STATUSES else "open"
    clean_paid = max(0.0, round(float(paid_amount), 2))
    conn.execute(
        """
        INSERT INTO card_statements (card_id, month, status, paid_amount, paid_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(card_id, month) DO UPDATE
        SET status = excluded.status,
            paid_amount = excluded.paid_amount,
            paid_at = excluded.paid_at
        """,
        (int(card_id), month, clean_status, clean_paid, paid_at),
    )


def fetch_card_entries_for_month(
    conn: sqlite3.Connection,
    card_id: int,
    month: str,
    card_name: str | None = None,
) -> list[dict[str, Any]]:
    if card_name:
        rows = conn.execute(
            """
            SELECT
                e.*,
                em.actual_amount,
                em.paid_by AS paid_by_override,
                COALESCE(em.is_done, 0) AS is_done,
                COALESCE(em.is_skipped, 0) AS is_skipped
            FROM entries e
            LEFT JOIN entry_months em
                ON em.entry_id = e.id AND em.month = ?
            WHERE e.kind = 'expense'
              AND (
                  e.card_id = ?
                  OR (e.card_id IS NULL AND e.payment_method = 'card' AND LOWER(TRIM(e.card_name)) = LOWER(TRIM(?)))
              )
              AND (
                  (e.is_recurring = 0 AND e.start_month = ?)
                  OR (e.is_recurring = 1 AND e.start_month <= ? AND (e.end_month IS NULL OR e.end_month >= ?))
              )
              AND COALESCE(em.is_skipped, 0) = 0
            ORDER BY e.due_day ASC, e.id ASC
            """,
            (month, int(card_id), card_name, month, month, month),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT
                e.*,
                em.actual_amount,
                em.paid_by AS paid_by_override,
                COALESCE(em.is_done, 0) AS is_done,
                COALESCE(em.is_skipped, 0) AS is_skipped
            FROM entries e
            LEFT JOIN entry_months em
                ON em.entry_id = e.id AND em.month = ?
            WHERE e.kind = 'expense'
              AND e.card_id = ?
              AND (
                  (e.is_recurring = 0 AND e.start_month = ?)
                  OR (e.is_recurring = 1 AND e.start_month <= ? AND (e.end_month IS NULL OR e.end_month >= ?))
              )
              AND COALESCE(em.is_skipped, 0) = 0
            ORDER BY e.due_day ASC, e.id ASC
            """,
            (month, int(card_id), month, month, month),
        ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        item["is_done"] = bool(item["is_done"])
        item["is_recurring"] = bool(item["is_recurring"])
        item["base_amount"] = float(item["amount"])
        item["effective_amount"] = float(item["actual_amount"]) if item.get("actual_amount") is not None else float(item["amount"])
        out.append(item)
    return out


def fetch_card_entries_from_month(
    conn: sqlite3.Connection,
    card_id: int,
    from_month: str,
    card_name: str | None = None,
) -> list[dict[str, Any]]:
    if card_name:
        rows = conn.execute(
            """
            SELECT e.*
            FROM entries e
            WHERE e.kind = 'expense'
              AND (
                  e.card_id = ?
                  OR (e.card_id IS NULL AND e.payment_method = 'card' AND LOWER(TRIM(e.card_name)) = LOWER(TRIM(?)))
              )
              AND (
                  (e.is_recurring = 0 AND e.start_month >= ?)
                  OR (e.is_recurring = 1 AND (e.end_month IS NULL OR e.end_month >= ?))
              )
            ORDER BY e.start_month ASC, e.id ASC
            """,
            (int(card_id), card_name, from_month, from_month),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT e.*
            FROM entries e
            WHERE e.kind = 'expense'
              AND e.card_id = ?
              AND (
                  (e.is_recurring = 0 AND e.start_month >= ?)
                  OR (e.is_recurring = 1 AND (e.end_month IS NULL OR e.end_month >= ?))
              )
            ORDER BY e.start_month ASC, e.id ASC
            """,
            (int(card_id), from_month, from_month),
        ).fetchall()
    return [dict(r) for r in rows]


def fetch_entry_months_map_for_entries(
    conn: sqlite3.Connection,
    entry_ids: list[int],
    from_month: str,
) -> dict[tuple[int, str], dict[str, Any]]:
    if not entry_ids:
        return {}
    placeholders = ", ".join(["?"] * len(entry_ids))
    rows = conn.execute(
        f"""
        SELECT entry_id, month, is_done, is_skipped, actual_amount, paid_by
        FROM entry_months
        WHERE entry_id IN ({placeholders}) AND month >= ?
        """,
        (*[int(eid) for eid in entry_ids], from_month),
    ).fetchall()
    out: dict[tuple[int, str], dict[str, Any]] = {}
    for r in rows:
        item = dict(r)
        item["is_done"] = bool(item["is_done"])
        item["is_skipped"] = bool(item["is_skipped"])
        out[(int(item["entry_id"]), str(item["month"]))] = item
    return out
