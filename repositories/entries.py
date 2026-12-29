from __future__ import annotations

import sqlite3
from typing import Any

from repositories.categories import ensure_category
from repositories.connection import db_session, normalize_search_text
from services.formatting import effective_day, month_diff, shift_month


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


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
            e.category_id,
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
            e.split_override_p1_pct,
            e.purchase_date,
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


def fetch_entries_in_range(conn: sqlite3.Connection, start_month: str, end_month: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT
            e.id,
            e.kind,
            e.title,
            e.category,
            e.category_id,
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
            e.split_override_p1_pct,
            e.purchase_date
        FROM entries e
        WHERE (
            (e.is_recurring = 0 AND e.start_month >= ? AND e.start_month <= ?)
            OR (
                e.is_recurring = 1
                AND e.start_month <= ?
                AND (e.end_month IS NULL OR e.end_month >= ?)
            )
        )
        ORDER BY e.due_day ASC, e.id ASC
        """,
        (start_month, end_month, end_month, start_month),
    ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        item["is_recurring"] = bool(item["is_recurring"])
        item["payment_method"] = item.get("payment_method") or "normal"
        item["card_name"] = item.get("card_name") or ""
        out.append(item)
    return out


def fetch_entry_months_in_range(
    conn: sqlite3.Connection,
    start_month: str,
    end_month: str,
) -> dict[tuple[int, str], dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT entry_id, month, is_done, is_skipped, actual_amount, paid_by
        FROM entry_months
        WHERE month >= ? AND month <= ?
        """,
        (start_month, end_month),
    ).fetchall()
    out: dict[tuple[int, str], dict[str, Any]] = {}
    for r in rows:
        item = dict(r)
        item["is_done"] = bool(item["is_done"])
        item["is_skipped"] = bool(item["is_skipped"])
        out[(int(item["entry_id"]), str(item["month"]))] = item
    return out


def search_entries(conn: sqlite3.Connection, query: str, limit: int = 30) -> list[dict[str, Any]]:
    norm_q = normalize_search_text(query)
    pattern = f"%{_escape_like(norm_q)}%"
    rows = conn.execute(
        """
        SELECT *
        FROM entries
        WHERE norm_text(title) LIKE ? ESCAPE '\\'
           OR norm_text(category) LIKE ? ESCAPE '\\'
           OR norm_text(notes) LIKE ? ESCAPE '\\'
           OR norm_text(card_name) LIKE ? ESCAPE '\\'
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
    split_override_p1_pct: float | None = None,
    purchase_date: str | None = None,
    mark_done: bool = False,
) -> int:
    final_recurring = True if (installment_total and installment_total >= 2) else is_recurring
    final_end = end_month or None
    if installment_total and installment_total >= 2:
        final_end = shift_month(start_month, installment_total - 1)
    clean_paid_by = default_paid_by if default_paid_by in ("p1", "p2", "couple") else None
    clean_split_override = (
        round(float(split_override_p1_pct), 2) if split_override_p1_pct is not None else None
    )
    clean_purchase_date = (purchase_date or "").strip() or None
    with db_session() as conn:
        cat_id = ensure_category(conn, category) if (kind == "expense" and category.strip()) else None
        cur = conn.execute(
            """
            INSERT INTO entries (
                kind, title, category, category_id, owner, amount, due_day,
                is_recurring, start_month, end_month, notes,
                payment_method, card_name, installment_total, default_paid_by,
                split_override_p1_pct, purchase_date
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                kind,
                title,
                category,
                cat_id,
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
                clean_paid_by,
                clean_split_override,
                clean_purchase_date,
            ),
        )
        new_id = int(cur.lastrowid)
        if mark_done:
            conn.execute(
                """
                INSERT INTO entry_months (entry_id, month, is_done, is_skipped, paid_by)
                VALUES (?, ?, 1, 0, ?)
                ON CONFLICT(entry_id, month) DO UPDATE
                SET is_done = 1, is_skipped = 0, paid_by = COALESCE(excluded.paid_by, entry_months.paid_by)
                """,
                (new_id, start_month, clean_paid_by),
            )
        return new_id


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
    split_override_p1_pct: float | None = None,
    purchase_date: str | None = None,
    update_month_fields: bool = False,
    month_context: str | None = None,
    month_actual_amount: float | None = None,
    month_paid_by: str | None = None,
) -> bool:
    final_recurring = True if (installment_total and installment_total >= 2) else is_recurring
    final_end = end_month or None
    if installment_total and installment_total >= 2:
        final_end = shift_month(start_month, installment_total - 1)
    elif final_end and final_end < start_month:
        final_end = None
    clean_paid_by = default_paid_by if default_paid_by in ("p1", "p2", "couple") else None
    clean_split_override = (
        round(float(split_override_p1_pct), 2) if split_override_p1_pct is not None else None
    )
    clean_purchase_date = (purchase_date or "").strip() or None

    with db_session() as conn:
        cat_id = ensure_category(conn, category) if (kind == "expense" and category.strip()) else None
        cur = conn.execute(
            """
            UPDATE entries
            SET kind = ?,
                title = ?,
                category = ?,
                category_id = ?,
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
                default_paid_by = ?,
                split_override_p1_pct = ?,
                purchase_date = ?
            WHERE id = ?
            """,
            (
                kind,
                title,
                category,
                cat_id,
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
                clean_paid_by,
                clean_split_override,
                clean_purchase_date,
                entry_id,
            ),
        )
        updated = cur.rowcount > 0
        if updated and update_month_fields and month_context:
            clean_month_paid_by = month_paid_by if month_paid_by in ("p1", "p2", "couple") else None
            clean_actual = round(float(month_actual_amount), 2) if month_actual_amount is not None else None
            existing_em = conn.execute(
                "SELECT 1 FROM entry_months WHERE entry_id = ? AND month = ?",
                (entry_id, month_context),
            ).fetchone()
            if existing_em:
                conn.execute(
                    """
                    UPDATE entry_months
                    SET actual_amount = ?, paid_by = ?
                    WHERE entry_id = ? AND month = ?
                    """,
                    (clean_actual, clean_month_paid_by, entry_id, month_context),
                )
            elif clean_actual is not None or (month_paid_by not in (None, "") and clean_month_paid_by is not None):
                conn.execute(
                    """
                    INSERT INTO entry_months (entry_id, month, is_done, is_skipped, actual_amount, paid_by)
                    VALUES (?, ?, 0, 0, ?, ?)
                    """,
                    (entry_id, month_context, clean_actual, clean_month_paid_by),
                )
        return updated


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
                ON CONFLICT(entry_id, month) DO UPDATE SET is_done = 0, is_skipped = 1
                """,
                (entry_id, month),
            )
            return True

        if scope == "from_month" and entry["is_recurring"] and entry["start_month"] < month:
            prev_month = shift_month(month, -1)
            conn.execute(
                "UPDATE entries SET end_month = ?, installment_total = NULL WHERE id = ?",
                (prev_month, entry_id),
            )
            return True

        cur = conn.execute("DELETE FROM entries WHERE id = ?", (entry_id,))
        return cur.rowcount > 0
