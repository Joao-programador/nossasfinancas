from __future__ import annotations

import calendar
import sqlite3
from typing import Any

from repositories.connection import db_session, normalize_search_text


def table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def _month_bounds(month: str) -> tuple[str, str]:
    year, mon = map(int, month.split("-"))
    last_day = calendar.monthrange(year, mon)[1]
    return f"{year:04d}-{mon:02d}-01", f"{year:04d}-{mon:02d}-{last_day:02d}"


# =========================================================
# AGENDA EVENTS (Compromissos)
# =========================================================


def fetch_events_for_month(conn: sqlite3.Connection, month: str) -> list[dict[str, Any]]:
    start_iso, end_iso = _month_bounds(month)
    return fetch_events_in_range(conn, start_iso, end_iso)


def fetch_events_in_range(
    conn: sqlite3.Connection, start_iso: str, end_iso: str
) -> list[dict[str, Any]]:
    if not table_exists(conn, "agenda_events"):
        return []
    rows = conn.execute(
        """
        SELECT id, title, event_date, event_time, owner, category, location,
               linked_trip_id, linked_date_idea_id, notes, created_at
        FROM agenda_events
        WHERE event_date >= ? AND event_date <= ?
        ORDER BY event_date ASC,
                 CASE WHEN TRIM(event_time) = '' THEN 1 ELSE 0 END ASC,
                 event_time ASC,
                 id ASC
        """,
        (start_iso, end_iso),
    ).fetchall()
    return [dict(r) for r in rows]


def fetch_event(conn: sqlite3.Connection, event_id: int) -> dict[str, Any] | None:
    if not table_exists(conn, "agenda_events"):
        return None
    row = conn.execute(
        "SELECT * FROM agenda_events WHERE id = ?",
        (int(event_id),),
    ).fetchone()
    return dict(row) if row else None


def create_event(
    *,
    title: str,
    event_date: str,
    event_time: str = "",
    owner: str = "couple",
    category: str = "personal",
    location: str = "",
    linked_trip_id: int | None = None,
    linked_date_idea_id: int | None = None,
    notes: str = "",
) -> int:
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO agenda_events (
                title, event_date, event_time, owner, category, location,
                linked_trip_id, linked_date_idea_id, notes
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                title,
                event_date,
                event_time,
                owner,
                category,
                location,
                linked_trip_id,
                linked_date_idea_id,
                notes,
            ),
        )
        return int(cur.lastrowid)


def update_event(
    event_id: int,
    *,
    title: str,
    event_date: str,
    event_time: str = "",
    owner: str = "couple",
    category: str = "personal",
    location: str = "",
    notes: str = "",
) -> bool:
    with db_session() as conn:
        cur = conn.execute(
            """
            UPDATE agenda_events
            SET title = ?, event_date = ?, event_time = ?, owner = ?,
                category = ?, location = ?, notes = ?
            WHERE id = ?
            """,
            (title, event_date, event_time, owner, category, location, notes, int(event_id)),
        )
        return cur.rowcount > 0


def delete_event(event_id: int) -> bool:
    with db_session() as conn:
        cur = conn.execute("DELETE FROM agenda_events WHERE id = ?", (int(event_id),))
        return cur.rowcount > 0


# =========================================================
# IMPORTANT DATES (Datas Importantes & Documentos)
# =========================================================


def fetch_important_dates(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    if not table_exists(conn, "important_dates"):
        return []
    rows = conn.execute(
        """
        SELECT id, title, date_mmdd, origin_year, kind, owner,
               remind_days_before, is_annual, exact_year, gift_budget, notes
        FROM important_dates
        ORDER BY date_mmdd ASC, title COLLATE NOCASE ASC
        """
    ).fetchall()
    return [dict(r) for r in rows]


def fetch_important_date(conn: sqlite3.Connection, date_id: int) -> dict[str, Any] | None:
    if not table_exists(conn, "important_dates"):
        return None
    row = conn.execute(
        "SELECT * FROM important_dates WHERE id = ?",
        (int(date_id),),
    ).fetchone()
    return dict(row) if row else None


def create_important_date(
    *,
    title: str,
    date_mmdd: str,
    origin_year: int | None = None,
    kind: str = "birthday",
    owner: str = "couple",
    remind_days_before: int = 15,
    is_annual: bool = True,
    exact_year: int | None = None,
    gift_budget: float | None = None,
    notes: str = "",
) -> int:
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO important_dates (
                title, date_mmdd, origin_year, kind, owner,
                remind_days_before, is_annual, exact_year, gift_budget, notes
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                title,
                date_mmdd,
                origin_year,
                kind,
                owner,
                int(remind_days_before),
                1 if is_annual else 0,
                exact_year,
                gift_budget,
                notes,
            ),
        )
        return int(cur.lastrowid)


def update_important_date(
    date_id: int,
    *,
    title: str,
    date_mmdd: str,
    origin_year: int | None = None,
    kind: str = "birthday",
    owner: str = "couple",
    remind_days_before: int = 15,
    is_annual: bool = True,
    exact_year: int | None = None,
    gift_budget: float | None = None,
    notes: str = "",
) -> bool:
    with db_session() as conn:
        cur = conn.execute(
            """
            UPDATE important_dates
            SET title = ?, date_mmdd = ?, origin_year = ?, kind = ?, owner = ?,
                remind_days_before = ?, is_annual = ?, exact_year = ?, gift_budget = ?, notes = ?
            WHERE id = ?
            """,
            (
                title,
                date_mmdd,
                origin_year,
                kind,
                owner,
                int(remind_days_before),
                1 if is_annual else 0,
                exact_year,
                gift_budget,
                notes,
                int(date_id),
            ),
        )
        return cur.rowcount > 0


def delete_important_date(date_id: int) -> bool:
    with db_session() as conn:
        cur = conn.execute("DELETE FROM important_dates WHERE id = ?", (int(date_id),))
        return cur.rowcount > 0


def fetch_linked_gift_date_ids(conn: sqlite3.Connection) -> set[int]:
    if not table_exists(conn, "shopping_items"):
        return set()
    rows = conn.execute(
        """
        SELECT DISTINCT linked_date_id
        FROM shopping_items
        WHERE linked_date_id IS NOT NULL AND status = 'pending'
        """
    ).fetchall()
    return {int(r["linked_date_id"]) for r in rows if r["linked_date_id"] is not None}


def create_gift_shopping_item(
    conn: sqlite3.Connection,
    *,
    title: str,
    linked_date_id: int,
    estimated_price: float | None = None,
    owner: str = "couple",
    notes: str = "",
) -> tuple[int, bool]:
    if not table_exists(conn, "shopping_items"):
        raise RuntimeError("Tabela shopping_items indisponivel.")
    existing = conn.execute(
        """
        SELECT id FROM shopping_items
        WHERE linked_date_id = ? AND status = 'pending'
        LIMIT 1
        """,
        (int(linked_date_id),),
    ).fetchone()
    if existing:
        return int(existing["id"]), False
    cur = conn.execute(
        """
        INSERT INTO shopping_items (
            title, group_kind, owner, urgency, estimated_price,
            size_or_spec, store_or_ref, status, linked_date_id, notes
        )
        VALUES (?, 'Presentes', ?, 'now', ?, '', '', 'pending', ?, ?)
        """,
        (title, owner, estimated_price, int(linked_date_id), notes),
    )
    return int(cur.lastrowid), True


# =========================================================
# COUPLE REMINDERS (Lembretes)
# =========================================================


def fetch_reminders(conn: sqlite3.Connection, status: str = "active") -> list[dict[str, Any]]:
    if not table_exists(conn, "couple_reminders"):
        return []
    if status == "pinned":
        where = "WHERE is_done = 0 AND is_pinned = 1"
    elif status == "done":
        where = "WHERE is_done = 1"
    elif status == "all":
        where = ""
    else:
        where = "WHERE is_done = 0"
    rows = conn.execute(
        f"""
        SELECT id, text, owner, due_date, is_pinned, is_done, priority, created_at, done_at
        FROM couple_reminders
        {where}
        ORDER BY is_done ASC,
                 is_pinned DESC,
                 CASE WHEN priority = 'high' THEN 0 ELSE 1 END ASC,
                 CASE WHEN due_date IS NULL OR TRIM(due_date) = '' THEN 1 ELSE 0 END ASC,
                 due_date ASC,
                 id DESC
        """
    ).fetchall()
    return [dict(r) for r in rows]


def fetch_reminder(conn: sqlite3.Connection, reminder_id: int) -> dict[str, Any] | None:
    if not table_exists(conn, "couple_reminders"):
        return None
    row = conn.execute(
        "SELECT * FROM couple_reminders WHERE id = ?",
        (int(reminder_id),),
    ).fetchone()
    return dict(row) if row else None


def create_reminder(
    *,
    text: str,
    owner: str = "couple",
    due_date: str | None = None,
    is_pinned: bool = False,
    priority: str = "normal",
) -> int:
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO couple_reminders (text, owner, due_date, is_pinned, is_done, priority)
            VALUES (?, ?, ?, ?, 0, ?)
            """,
            (text, owner, due_date, 1 if is_pinned else 0, priority),
        )
        return int(cur.lastrowid)


def update_reminder(
    reminder_id: int,
    *,
    text: str,
    owner: str = "couple",
    due_date: str | None = None,
    priority: str = "normal",
) -> bool:
    with db_session() as conn:
        cur = conn.execute(
            """
            UPDATE couple_reminders
            SET text = ?, owner = ?, due_date = ?, priority = ?
            WHERE id = ?
            """,
            (text, owner, due_date, priority, int(reminder_id)),
        )
        return cur.rowcount > 0


def toggle_reminder_done(reminder_id: int) -> bool | None:
    with db_session() as conn:
        row = conn.execute(
            "SELECT is_done FROM couple_reminders WHERE id = ?",
            (int(reminder_id),),
        ).fetchone()
        if not row:
            return None
        new_val = 0 if row["is_done"] else 1
        conn.execute(
            """
            UPDATE couple_reminders
            SET is_done = ?,
                done_at = CASE WHEN ? = 1 THEN CURRENT_TIMESTAMP ELSE NULL END
            WHERE id = ?
            """,
            (new_val, new_val, int(reminder_id)),
        )
        return bool(new_val)


def toggle_reminder_pin(reminder_id: int) -> bool | None:
    with db_session() as conn:
        row = conn.execute(
            "SELECT is_pinned FROM couple_reminders WHERE id = ?",
            (int(reminder_id),),
        ).fetchone()
        if not row:
            return None
        new_val = 0 if row["is_pinned"] else 1
        conn.execute(
            "UPDATE couple_reminders SET is_pinned = ? WHERE id = ?",
            (new_val, int(reminder_id)),
        )
        return bool(new_val)


def delete_reminder(reminder_id: int) -> bool:
    with db_session() as conn:
        cur = conn.execute("DELETE FROM couple_reminders WHERE id = ?", (int(reminder_id),))
        return cur.rowcount > 0


# =========================================================
# COUPLE AGREEMENTS & DREAMS (Combinados & Sonhos)
# =========================================================


def fetch_agreements(conn: sqlite3.Connection, kind: str | None = None) -> list[dict[str, Any]]:
    if not table_exists(conn, "couple_agreements"):
        return []
    if kind in ("agreement", "year_dream", "bucket_list"):
        rows = conn.execute(
            """
            SELECT id, kind, title, details, target_year, is_done, created_at
            FROM couple_agreements
            WHERE kind = ?
            ORDER BY is_done ASC, target_year ASC, id DESC
            """,
            (kind,),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT id, kind, title, details, target_year, is_done, created_at
            FROM couple_agreements
            ORDER BY kind ASC, is_done ASC, target_year ASC, id DESC
            """
        ).fetchall()
    return [dict(r) for r in rows]


def fetch_agreement(conn: sqlite3.Connection, agreement_id: int) -> dict[str, Any] | None:
    if not table_exists(conn, "couple_agreements"):
        return None
    row = conn.execute(
        "SELECT * FROM couple_agreements WHERE id = ?",
        (int(agreement_id),),
    ).fetchone()
    return dict(row) if row else None


def create_agreement(
    *,
    kind: str = "agreement",
    title: str,
    details: str = "",
    target_year: int | None = None,
) -> int:
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO couple_agreements (kind, title, details, target_year, is_done)
            VALUES (?, ?, ?, ?, 0)
            """,
            (kind, title, details, target_year),
        )
        return int(cur.lastrowid)


def toggle_agreement_done(agreement_id: int) -> tuple[bool | None, dict[str, Any] | None]:
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM couple_agreements WHERE id = ?",
            (int(agreement_id),),
        ).fetchone()
        if not row:
            return None, None
        new_val = 0 if row["is_done"] else 1
        conn.execute(
            "UPDATE couple_agreements SET is_done = ? WHERE id = ?",
            (new_val, int(agreement_id)),
        )
        item = dict(row)
        item["is_done"] = new_val
        return bool(new_val), item


def delete_agreement(agreement_id: int) -> bool:
    with db_session() as conn:
        cur = conn.execute("DELETE FROM couple_agreements WHERE id = ?", (int(agreement_id),))
        return cur.rowcount > 0


# =========================================================
# COUPLE MILESTONES (Marcos do Casal)
# =========================================================


def fetch_milestones(conn: sqlite3.Connection, limit: int = 50) -> list[dict[str, Any]]:
    if not table_exists(conn, "couple_milestones"):
        return []
    rows = conn.execute(
        """
        SELECT id, month, title, description, kind, metric_value, created_at
        FROM couple_milestones
        ORDER BY month DESC, id DESC
        LIMIT ?
        """,
        (int(limit),),
    ).fetchall()
    return [dict(r) for r in rows]


def fetch_milestone(conn: sqlite3.Connection, milestone_id: int) -> dict[str, Any] | None:
    if not table_exists(conn, "couple_milestones"):
        return None
    row = conn.execute(
        "SELECT * FROM couple_milestones WHERE id = ?",
        (int(milestone_id),),
    ).fetchone()
    return dict(row) if row else None


def create_milestone(
    *,
    month: str,
    title: str,
    description: str = "",
    kind: str = "manual",
    metric_value: float | None = None,
) -> int:
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO couple_milestones (month, title, description, kind, metric_value)
            VALUES (?, ?, ?, ?, ?)
            """,
            (month, title, description, kind, metric_value),
        )
        return int(cur.lastrowid)


def delete_milestone(milestone_id: int) -> bool:
    with db_session() as conn:
        cur = conn.execute("DELETE FROM couple_milestones WHERE id = ?", (int(milestone_id),))
        return cur.rowcount > 0


# =========================================================
# OPTIONAL CROSS-MODULE READS (Casa, Mercado, Cardapio)
# =========================================================


def fetch_house_items_in_range(
    conn: sqlite3.Connection, start_iso: str, end_iso: str
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []

    if table_exists(conn, "house_tasks"):
        rows = conn.execute(
            """
            SELECT id, title, room, current_assignee, next_due_date, effort_minutes
            FROM house_tasks
            WHERE is_active = 1
              AND next_due_date IS NOT NULL
              AND TRIM(next_due_date) != ''
              AND next_due_date >= ? AND next_due_date <= ?
            ORDER BY next_due_date ASC, title COLLATE NOCASE ASC
            """,
            (start_iso, end_iso),
        ).fetchall()
        for r in rows:
            items.append(
                {
                    "source": "task",
                    "source_label": "Tarefa",
                    "id": int(r["id"]),
                    "title": str(r["title"]),
                    "room": str(r["room"] or "Geral"),
                    "date": str(r["next_due_date"]),
                    "owner": str(r["current_assignee"] or "couple"),
                    "effort_minutes": int(r["effort_minutes"] or 0),
                    "estimated_cost": None,
                    "url": "/casa?tab=tarefas",
                }
            )

    if table_exists(conn, "house_repairs"):
        rows = conn.execute(
            """
            SELECT id, title, room, urgency, status, scheduled_date, estimated_cost
            FROM house_repairs
            WHERE status != 'done'
              AND scheduled_date IS NOT NULL
              AND TRIM(scheduled_date) != ''
              AND scheduled_date >= ? AND scheduled_date <= ?
            ORDER BY scheduled_date ASC, id ASC
            """,
            (start_iso, end_iso),
        ).fetchall()
        for r in rows:
            items.append(
                {
                    "source": "repair",
                    "source_label": "Conserto",
                    "id": int(r["id"]),
                    "title": str(r["title"]),
                    "room": str(r["room"] or "Geral"),
                    "date": str(r["scheduled_date"]),
                    "owner": "couple",
                    "effort_minutes": 0,
                    "estimated_cost": float(r["estimated_cost"]) if r["estimated_cost"] is not None else None,
                    "url": "/casa?tab=consertos",
                }
            )

    if table_exists(conn, "maintenance_plans"):
        rows = conn.execute(
            """
            SELECT id, title, room, next_due_date, estimated_cost
            FROM maintenance_plans
            WHERE is_active = 1
              AND next_due_date IS NOT NULL
              AND TRIM(next_due_date) != ''
              AND next_due_date >= ? AND next_due_date <= ?
            ORDER BY next_due_date ASC, title COLLATE NOCASE ASC
            """,
            (start_iso, end_iso),
        ).fetchall()
        for r in rows:
            items.append(
                {
                    "source": "maintenance",
                    "source_label": "Preventiva",
                    "id": int(r["id"]),
                    "title": str(r["title"]),
                    "room": str(r["room"] or "Geral"),
                    "date": str(r["next_due_date"]),
                    "owner": "couple",
                    "effort_minutes": 0,
                    "estimated_cost": float(r["estimated_cost"]) if r["estimated_cost"] is not None else None,
                    "url": "/casa?tab=consertos",
                }
            )

    items.sort(key=lambda x: (x["date"], x["source"], normalize_search_text(x["title"])))
    return items


def fetch_house_items_for_month(conn: sqlite3.Connection, month: str) -> list[dict[str, Any]]:
    start_iso, end_iso = _month_bounds(month)
    return fetch_house_items_in_range(conn, start_iso, end_iso)


def fetch_grocery_preview(conn: sqlite3.Connection, limit: int = 8) -> dict[str, Any]:
    if not table_exists(conn, "grocery_items"):
        return {"items": [], "pending_count": 0, "in_cart_count": 0}
    total_pending = int(
        conn.execute("SELECT COUNT(*) FROM grocery_items WHERE in_cart = 0").fetchone()[0]
    )
    total_cart = int(
        conn.execute("SELECT COUNT(*) FROM grocery_items WHERE in_cart = 1").fetchone()[0]
    )
    rows = conn.execute(
        """
        SELECT id, name, aisle, quantity_label, estimated_price
        FROM grocery_items
        WHERE in_cart = 0
        ORDER BY aisle COLLATE NOCASE ASC, name COLLATE NOCASE ASC
        LIMIT ?
        """,
        (int(limit),),
    ).fetchall()
    return {
        "items": [dict(r) for r in rows],
        "pending_count": total_pending,
        "in_cart_count": total_cart,
    }


def fetch_weekly_menu_preview(conn: sqlite3.Connection, week_start_iso: str) -> list[dict[str, Any]]:
    if not table_exists(conn, "weekly_menu"):
        return []
    has_recipes = table_exists(conn, "recipes")
    if has_recipes:
        rows = conn.execute(
            """
            SELECT m.weekday_num, m.meal_slot, m.custom_meal, r.title AS recipe_title
            FROM weekly_menu m
            LEFT JOIN recipes r ON r.id = m.recipe_id
            WHERE m.week_start_date = ?
            ORDER BY m.weekday_num ASC, m.meal_slot ASC
            """,
            (week_start_iso,),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT weekday_num, meal_slot, custom_meal, '' AS recipe_title
            FROM weekly_menu
            WHERE week_start_date = ?
            ORDER BY weekday_num ASC, meal_slot ASC
            """,
            (week_start_iso,),
        ).fetchall()
    return [dict(r) for r in rows]
