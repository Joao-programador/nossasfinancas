from __future__ import annotations

import sqlite3
from typing import Any

from repositories.categories import ensure_category
from repositories.connection import db_session
from services.formatting import effective_day, month_diff, shift_month


def _hydrate_entry_for_month(row: sqlite3.Row, month: str) -> dict[str, Any]:
    item = dict(row)
    item["display_day"] = effective_day(int(item["due_day"]), month)
    item["is_done"] = bool(item["is_done"])
    item["is_recurring"] = bool(item["is_recurring"])
    item["base_amount"] = float(item["amount"])
    actual_override = item.get("actual_amount")
    item["has_month_amount_override"] = actual_override is not None
    item["amount"] = round(float(actual_override) if actual_override is not None else float(item["amount"]), 2)
    item["payment_method"] = item.get("payment_method") or "normal"
    item["card_name"] = item.get("card_name") or ""
    inst_total = item.get("installment_total")
    if inst_total and int(inst_total) >= 2:
        idx = month_diff(item["start_month"], month) + 1
        item["installment_index"] = max(1, min(int(inst_total), idx))
        item["installment_total"] = int(inst_total)
        item["installment_label"] = f"{item['installment_index']}/{item['installment_total']}"
    else:
        item["installment_index"] = None
        item["installment_total"] = None
        item["installment_label"] = ""
    paid_by_override = item.get("paid_by_override")
    item["effective_paid_by"] = paid_by_override or item.get("default_paid_by")
    return item


def fetch_entries_for_month(conn: sqlite3.Connection, month: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT
            e.id,
            e.kind,
            e.title,
            e.category,
            e.owner,
            e.amount,
            e.due_day,
            e.is_recurring,
            e.start_month,
            e.end_month,
            e.notes,
            e.payment_method,
            e.card_name,
            e.installment_total,
            e.default_paid_by,
            em.actual_amount,
            em.paid_by AS paid_by_override,
            COALESCE(em.is_done, 0) AS is_done,
            COALESCE(em.is_skipped, 0) AS is_skipped
        FROM entries e
        LEFT JOIN entry_months em
            ON em.entry_id = e.id AND em.month = ?
        WHERE (
            (e.is_recurring = 0 AND e.start_month = ?)
            OR (
                e.is_recurring = 1
                AND e.start_month <= ?
                AND (e.end_month IS NULL OR e.end_month >= ?)
            )
        )
          AND COALESCE(em.is_skipped, 0) = 0
        ORDER BY e.due_day ASC, e.id ASC
        """,
        (month, month, month, month),
    ).fetchall()
    return [_hydrate_entry_for_month(row, month) for row in rows]


def fetch_entry(conn: sqlite3.Connection, entry_id: int, month: str | None = None) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM entries WHERE id = ?", (entry_id,)).fetchone()
    if not row:
        return None
    item = dict(row)
    item["is_recurring"] = bool(item["is_recurring"])
    item["payment_method"] = item.get("payment_method") or "normal"
    item["card_name"] = item.get("card_name") or ""
    if month:
        em = conn.execute(
            "SELECT is_done, actual_amount, paid_by FROM entry_months WHERE entry_id = ? AND month = ?",
            (entry_id, month),
        ).fetchone()
        item["month_actual_amount"] = float(em["actual_amount"]) if (em and em["actual_amount"] is not None) else None
        item["month_paid_by"] = em["paid_by"] if em else None
        item["month_is_done"] = bool(em["is_done"]) if em else False
    return item


def search_entries(conn: sqlite3.Connection, query: str, limit: int = 30) -> list[dict[str, Any]]:
    pattern = f"%{query.strip()}%"
    rows = conn.execute(
        """
        SELECT *
        FROM entries
        WHERE title LIKE ? COLLATE NOCASE
           OR category LIKE ? COLLATE NOCASE
           OR notes LIKE ? COLLATE NOCASE
           OR card_name LIKE ? COLLATE NOCASE
        ORDER BY start_month DESC, due_day ASC, id DESC
        LIMIT ?
        """,
        (pattern, pattern, pattern, pattern, limit),
    ).fetchall()
    out = []
    for r in rows:
        item = dict(r)
        item["is_recurring"] = bool(item["is_recurring"])
        out.append(item)
    return out


def fetch_card_names(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute(
        "SELECT DISTINCT card_name FROM entries WHERE payment_method = 'card' AND card_name != '' ORDER BY card_name COLLATE NOCASE"
    ).fetchall()
    return [r["card_name"] for r in rows]


def create_entry(
    *,
    kind: str,
    title: str,
    category: str,
    owner: str,
    amount: float,
    due_day: int,
    is_recurring: bool,
    start_month: str,
    end_month: str | None = None,
    notes: str = "",
    payment_method: str = "normal",
    card_name: str = "",
    installment_total: int | None = None,
    default_paid_by: str | None = None,
) -> int:
    final_recurring = True if (installment_total and installment_total >= 2) else is_recurring
    final_end = end_month or None
    if installment_total and installment_total >= 2:
        final_end = shift_month(start_month, installment_total - 1)
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO entries (
                kind, title, category, owner, amount, due_day,
                is_recurring, start_month, end_month, notes,
                payment_method, card_name, installment_total, default_paid_by
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                kind,
                title,
                category,
                owner,
                round(amount, 2),
                due_day,
                1 if final_recurring else 0,
                start_month,
                final_end,
                notes,
                payment_method,
                card_name.strip(),
                installment_total if (installment_total and installment_total >= 2) else None,
                default_paid_by or None,
            ),
        )
        if kind == "expense":
            ensure_category(conn, category)
        return int(cur.lastrowid)


def update_entry(
    entry_id: int,
    *,
    kind: str,
    title: str,
    category: str,
    owner: str,
    amount: float,
    due_day: int,
    is_recurring: bool,
    start_month: str,
    end_month: str | None = None,
    notes: str = "",
    payment_method: str = "normal",
    card_name: str = "",
    installment_total: int | None = None,
    default_paid_by: str | None = None,
) -> bool:
    final_recurring = True if (installment_total and installment_total >= 2) else is_recurring
    final_end = end_month or None
    if installment_total and installment_total >= 2:
        final_end = shift_month(start_month, installment_total - 1)
    elif final_end and final_end < start_month:
        final_end = None

    with db_session() as conn:
        cur = conn.execute(
            """
            UPDATE entries
            SET kind = ?,
                title = ?,
                category = ?,
                owner = ?,
                amount = ?,
                due_day = ?,
                is_recurring = ?,
                start_month = ?,
                end_month = ?,
                notes = ?,
                payment_method = ?,
                card_name = ?,
                installment_total = ?,
                default_paid_by = ?
            WHERE id = ?
            """,
            (
                kind,
                title,
                category,
                owner,
                round(amount, 2),
                due_day,
                1 if final_recurring else 0,
                start_month,
                final_end,
                notes,
                payment_method,
                card_name.strip(),
                installment_total if (installment_total and installment_total >= 2) else None,
                default_paid_by or None,
                entry_id,
            ),
        )
        if kind == "expense":
            ensure_category(conn, category)
        return cur.rowcount > 0


def toggle_entry_done(entry_id: int, month: str, paid_by: str | None = None) -> bool | None:
    with db_session() as conn:
        entry = conn.execute(
            "SELECT owner, default_paid_by FROM entries WHERE id = ?",
            (entry_id,),
        ).fetchone()
        if not entry:
            return None
        row = conn.execute(
            "SELECT is_done, paid_by FROM entry_months WHERE entry_id = ? AND month = ?",
            (entry_id, month),
        ).fetchone()
        new_state = 0 if (row and row["is_done"]) else 1
        final_paid_by = paid_by if paid_by in ("p1", "p2", "couple") else (row["paid_by"] if row else None)
        conn.execute(
            """
            INSERT INTO entry_months (entry_id, month, is_done, is_skipped, paid_by)
            VALUES (?, ?, ?, 0, ?)
            ON CONFLICT(entry_id, month) DO UPDATE
            SET is_done = excluded.is_done,
                paid_by = COALESCE(excluded.paid_by, entry_months.paid_by)
            """,
            (entry_id, month, new_state, final_paid_by),
        )
        return bool(new_state)


def set_entry_month_amount(entry_id: int, month: str, actual_amount: float | None) -> bool:
    with db_session() as conn:
        exists = conn.execute("SELECT 1 FROM entries WHERE id = ?", (entry_id,)).fetchone()
        if not exists:
            return False
        val = round(float(actual_amount), 2) if actual_amount is not None else None
        conn.execute(
            """
            INSERT INTO entry_months (entry_id, month, is_done, is_skipped, actual_amount)
            VALUES (?, ?, 0, 0, ?)
            ON CONFLICT(entry_id, month) DO UPDATE
            SET actual_amount = excluded.actual_amount
            """,
            (entry_id, month, val),
        )
        return True


def set_entry_month_paid_by(entry_id: int, month: str, paid_by: str | None) -> bool:
    clean = paid_by if paid_by in ("p1", "p2", "couple") else None
    with db_session() as conn:
        exists = conn.execute("SELECT 1 FROM entries WHERE id = ?", (entry_id,)).fetchone()
        if not exists:
            return False
        conn.execute(
            """
            INSERT INTO entry_months (entry_id, month, is_done, is_skipped, paid_by)
            VALUES (?, ?, 0, 0, ?)
            ON CONFLICT(entry_id, month) DO UPDATE
            SET paid_by = excluded.paid_by
            """,
            (entry_id, month, clean),
        )
        return True


def delete_entry(entry_id: int, month: str, scope: str = "all") -> bool:
    with db_session() as conn:
        entry = conn.execute(
            "SELECT id, is_recurring, start_month FROM entries WHERE id = ?",
            (entry_id,),
        ).fetchone()
        if not entry:
            return False

        if scope == "this_month" and entry["is_recurring"]:
            conn.execute(
                """
                INSERT INTO entry_months (entry_id, month, is_done, is_skipped)
                VALUES (?, ?, 0, 1)
                ON CONFLICT(entry_id, month) DO UPDATE SET is_skipped = 1
                """,
                (entry_id, month),
            )
            return True

        if scope == "from_month" and entry["is_recurring"] and entry["start_month"] < month:
            prev_month = shift_month(month, -1)
            conn.execute(
                "UPDATE entries SET end_month = ? WHERE id = ?",
                (prev_month, entry_id),
            )
            return True

        cur = conn.execute("DELETE FROM entries WHERE id = ?", (entry_id,))
        return cur.rowcount > 0
