from __future__ import annotations

import json
import sqlite3
from typing import Any

from repositories.connection import db_session, normalize_search_text


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def ensure_tag(conn: sqlite3.Connection, tag_name: str, color_key: str = "rose") -> int | None:
    clean = str(tag_name or "").strip()[:40]
    if not clean:
        return None
    safe_color = color_key if color_key in ("green", "rose", "red", "amber") else "rose"
    conn.execute(
        "INSERT OR IGNORE INTO tags (name, color_key) VALUES (?, ?)",
        (clean, safe_color),
    )
    row = conn.execute(
        "SELECT id FROM tags WHERE LOWER(name) = LOWER(?)",
        (clean,),
    ).fetchone()
    return int(row["id"]) if row else None


# ---------------------------------------------------------------------------
# Passeios & Dates (date_ideas)
# ---------------------------------------------------------------------------


def list_date_ideas(
    conn: sqlite3.Connection,
    *,
    cost_tier: str = "",
    weather: str = "",
    status: str = "",
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if cost_tier in ("free", "low", "medium", "special"):
        clauses.append("cost_tier = ?")
        params.append(cost_tier)
    if weather in ("any", "sun", "rain", "home"):
        clauses.append("(weather = ? OR weather = 'any')")
        params.append(weather)
    if status in ("idea", "planned", "done"):
        clauses.append("status = ?")
        params.append(status)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = conn.execute(
        f"""
        SELECT *
        FROM date_ideas
        {where_sql}
        ORDER BY
            CASE status WHEN 'planned' THEN 0 WHEN 'idea' THEN 1 ELSE 2 END,
            COALESCE(done_date, planned_date, created_at) DESC,
            id DESC
        """,
        params,
    ).fetchall()
    return [dict(r) for r in rows]


def get_date_idea(conn: sqlite3.Connection, idea_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM date_ideas WHERE id = ?", (idea_id,)).fetchone()
    return dict(row) if row else None


def create_date_idea(
    *,
    title: str,
    cost_tier: str = "low",
    weather: str = "any",
    duration: str = "half_day",
    neighborhood: str = "",
    estimated_cost: float | None = None,
    memory_note: str = "",
) -> int:
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO date_ideas (
                title, cost_tier, weather, duration, neighborhood,
                estimated_cost, status, memory_note
            )
            VALUES (?, ?, ?, ?, ?, ?, 'idea', ?)
            """,
            (title, cost_tier, weather, duration, neighborhood, estimated_cost, memory_note),
        )
        return int(cur.lastrowid)


def update_date_idea(
    idea_id: int,
    *,
    title: str,
    cost_tier: str,
    weather: str,
    duration: str,
    neighborhood: str,
    estimated_cost: float | None,
    memory_note: str,
) -> bool:
    with db_session() as conn:
        cur = conn.execute(
            """
            UPDATE date_ideas
            SET title = ?,
                cost_tier = ?,
                weather = ?,
                duration = ?,
                neighborhood = ?,
                estimated_cost = ?,
                memory_note = ?
            WHERE id = ?
            """,
            (title, cost_tier, weather, duration, neighborhood, estimated_cost, memory_note, idea_id),
        )
        return cur.rowcount > 0


def delete_date_idea(idea_id: int) -> bool:
    with db_session() as conn:
        cur = conn.execute("DELETE FROM date_ideas WHERE id = ?", (idea_id,))
        return cur.rowcount > 0


def schedule_date_idea(
    idea_id: int,
    *,
    planned_date: str,
    event_time: str = "",
    location: str = "",
) -> int | None:
    with db_session() as conn:
        idea = get_date_idea(conn, idea_id)
        if not idea:
            return None
        loc = location.strip() or str(idea.get("neighborhood") or "").strip()
        notes = str(idea.get("memory_note") or "").strip()
        cur = conn.execute(
            """
            INSERT INTO agenda_events (
                title, event_date, event_time, owner, category,
                location, linked_date_idea_id, notes
            )
            VALUES (?, ?, ?, 'couple', 'date', ?, ?, ?)
            """,
            (str(idea["title"]), planned_date, event_time.strip(), loc, idea_id, notes),
        )
        conn.execute(
            """
            UPDATE date_ideas
            SET status = 'planned',
                planned_date = ?
            WHERE id = ?
            """,
            (planned_date, idea_id),
        )
        return int(cur.lastrowid)


def mark_date_idea_done(
    idea_id: int,
    *,
    done_date: str,
    would_repeat: int | None,
    actual_cost: float | None,
    memory_note: str,
) -> bool:
    with db_session() as conn:
        cur = conn.execute(
            """
            UPDATE date_ideas
            SET status = 'done',
                done_date = ?,
                would_repeat = ?,
                actual_cost = ?,
                memory_note = ?
            WHERE id = ?
            """,
            (done_date, would_repeat, actual_cost, memory_note, idea_id),
        )
        return cur.rowcount > 0


# ---------------------------------------------------------------------------
# Viagens & Projetos (trips, trip_days, trip_packing)
# ---------------------------------------------------------------------------


def list_trips(
    conn: sqlite3.Connection,
    *,
    kind: str = "",
    status: str = "",
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if kind in ("trip", "project"):
        clauses.append("t.kind = ?")
        params.append(kind)
    if status in ("planning", "active", "done"):
        clauses.append("t.status = ?")
        params.append(status)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = conn.execute(
        f"""
        SELECT
            t.*,
            (SELECT COUNT(*) FROM trip_days td WHERE td.trip_id = t.id) AS days_count,
            (SELECT COUNT(*) FROM trip_packing tp WHERE tp.trip_id = t.id) AS packing_total,
            (SELECT COUNT(*) FROM trip_packing tp WHERE tp.trip_id = t.id AND tp.is_packed = 1) AS packing_done
        FROM trips t
        {where_sql}
        ORDER BY
            CASE t.status WHEN 'active' THEN 0 WHEN 'planning' THEN 1 ELSE 2 END,
            COALESCE(t.start_date, '9999-12-31') ASC,
            t.id DESC
        """,
        params,
    ).fetchall()
    return [dict(r) for r in rows]


def get_trip(conn: sqlite3.Connection, trip_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM trips WHERE id = ?", (trip_id,)).fetchone()
    return dict(row) if row else None


def create_trip(
    *,
    title: str,
    kind: str = "trip",
    start_date: str | None = None,
    end_date: str | None = None,
    budget_total: float | None = None,
    currency_code: str = "BRL",
    fx_rate_to_brl: float = 1.0,
    split_mode: str = "equal",
    custom_p1_pct: float = 50.0,
    tag_name: str = "",
    status: str = "planning",
    notes: str = "",
) -> int:
    with db_session() as conn:
        if tag_name:
            ensure_tag(conn, tag_name, "rose")
        cur = conn.execute(
            """
            INSERT INTO trips (
                title, kind, start_date, end_date, budget_total,
                currency_code, fx_rate_to_brl, split_mode, custom_p1_pct,
                tag_name, status, notes
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                title,
                kind,
                start_date,
                end_date,
                budget_total,
                currency_code,
                fx_rate_to_brl,
                split_mode,
                custom_p1_pct,
                tag_name,
                status,
                notes,
            ),
        )
        return int(cur.lastrowid)


def update_trip(
    trip_id: int,
    *,
    title: str,
    kind: str,
    start_date: str | None,
    end_date: str | None,
    budget_total: float | None,
    currency_code: str,
    fx_rate_to_brl: float,
    split_mode: str,
    custom_p1_pct: float,
    tag_name: str,
    status: str,
    notes: str,
) -> bool:
    with db_session() as conn:
        if tag_name:
            ensure_tag(conn, tag_name, "rose")
        cur = conn.execute(
            """
            UPDATE trips
            SET title = ?,
                kind = ?,
                start_date = ?,
                end_date = ?,
                budget_total = ?,
                currency_code = ?,
                fx_rate_to_brl = ?,
                split_mode = ?,
                custom_p1_pct = ?,
                tag_name = ?,
                status = ?,
                notes = ?
            WHERE id = ?
            """,
            (
                title,
                kind,
                start_date,
                end_date,
                budget_total,
                currency_code,
                fx_rate_to_brl,
                split_mode,
                custom_p1_pct,
                tag_name,
                status,
                notes,
                trip_id,
            ),
        )
        return cur.rowcount > 0


def delete_trip(trip_id: int) -> bool:
    with db_session() as conn:
        cur = conn.execute("DELETE FROM trips WHERE id = ?", (trip_id,))
        return cur.rowcount > 0


def fetch_trip_tagged_entries(conn: sqlite3.Connection, tag_name: str) -> list[dict[str, Any]]:
    clean = str(tag_name or "").strip()
    if not clean:
        return []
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
            e.start_month,
            e.is_recurring,
            e.default_paid_by,
            e.split_override_p1_pct,
            e.purchase_date,
            em.actual_amount,
            em.paid_by AS paid_by_override
        FROM entries e
        INNER JOIN entry_tags et ON et.entry_id = e.id
        INNER JOIN tags t ON t.id = et.tag_id
        LEFT JOIN entry_months em
            ON em.entry_id = e.id AND em.month = e.start_month
        WHERE LOWER(t.name) = LOWER(?)
          AND COALESCE(em.is_skipped, 0) = 0
        ORDER BY COALESCE(e.purchase_date, e.start_month) ASC, e.id ASC
        """,
        (clean,),
    ).fetchall()
    return [dict(r) for r in rows]


def fetch_monthly_income_totals(conn: sqlite3.Connection, month: str) -> tuple[float, float]:
    rows = conn.execute(
        """
        SELECT
            e.owner,
            COALESCE(em.actual_amount, e.amount) AS eff_amount
        FROM entries e
        LEFT JOIN entry_months em ON em.entry_id = e.id AND em.month = ?
        WHERE e.kind = 'income'
          AND e.owner IN ('p1', 'p2')
          AND (
              (e.is_recurring = 0 AND e.start_month = ?)
              OR (e.is_recurring = 1 AND e.start_month <= ? AND (e.end_month IS NULL OR e.end_month >= ?))
          )
          AND COALESCE(em.is_skipped, 0) = 0
        """,
        (month, month, month, month),
    ).fetchall()
    p1 = 0.0
    p2 = 0.0
    for r in rows:
        if r["owner"] == "p1":
            p1 += float(r["eff_amount"] or 0.0)
        elif r["owner"] == "p2":
            p2 += float(r["eff_amount"] or 0.0)
    return p1, p2


def list_trip_days(conn: sqlite3.Connection, trip_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT *
        FROM trip_days
        WHERE trip_id = ?
        ORDER BY day_order ASC, COALESCE(day_date, '9999-12-31') ASC, id ASC
        """,
        (trip_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def create_trip_day(
    trip_id: int,
    *,
    day_order: int,
    day_date: str | None,
    title: str,
    details: str,
) -> int:
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO trip_days (trip_id, day_order, day_date, title, details)
            VALUES (?, ?, ?, ?, ?)
            """,
            (trip_id, day_order, day_date, title, details),
        )
        return int(cur.lastrowid)


def update_trip_day(
    trip_id: int,
    day_id: int,
    *,
    day_order: int,
    day_date: str | None,
    title: str,
    details: str,
) -> bool:
    with db_session() as conn:
        cur = conn.execute(
            """
            UPDATE trip_days
            SET day_order = ?, day_date = ?, title = ?, details = ?
            WHERE id = ? AND trip_id = ?
            """,
            (day_order, day_date, title, details, day_id, trip_id),
        )
        return cur.rowcount > 0


def delete_trip_day(trip_id: int, day_id: int) -> bool:
    with db_session() as conn:
        cur = conn.execute(
            "DELETE FROM trip_days WHERE id = ? AND trip_id = ?",
            (day_id, trip_id),
        )
        return cur.rowcount > 0


def list_trip_packing(
    conn: sqlite3.Connection,
    trip_id: int,
    *,
    owner_filter: str = "",
) -> list[dict[str, Any]]:
    if owner_filter in ("p1", "p2", "couple"):
        rows = conn.execute(
            """
            SELECT *
            FROM trip_packing
            WHERE trip_id = ? AND owner = ?
            ORDER BY is_packed ASC, id ASC
            """,
            (trip_id, owner_filter),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT *
            FROM trip_packing
            WHERE trip_id = ?
            ORDER BY is_packed ASC, owner ASC, id ASC
            """,
            (trip_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def create_trip_packing(trip_id: int, *, item_text: str, owner: str = "couple") -> int:
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO trip_packing (trip_id, item_text, owner, is_packed)
            VALUES (?, ?, ?, 0)
            """,
            (trip_id, item_text, owner),
        )
        return int(cur.lastrowid)


def toggle_trip_packing(trip_id: int, item_id: int) -> bool | None:
    with db_session() as conn:
        row = conn.execute(
            "SELECT is_packed FROM trip_packing WHERE id = ? AND trip_id = ?",
            (item_id, trip_id),
        ).fetchone()
        if not row:
            return None
        new_val = 0 if int(row["is_packed"]) == 1 else 1
        conn.execute(
            "UPDATE trip_packing SET is_packed = ? WHERE id = ? AND trip_id = ?",
            (new_val, item_id, trip_id),
        )
        return bool(new_val)


def delete_trip_packing(trip_id: int, item_id: int) -> bool:
    with db_session() as conn:
        cur = conn.execute(
            "DELETE FROM trip_packing WHERE id = ? AND trip_id = ?",
            (item_id, trip_id),
        )
        return cur.rowcount > 0


# ---------------------------------------------------------------------------
# Cozinha (recipes, weekly_menu) + Ponte P4 (grocery_items)
# ---------------------------------------------------------------------------


def list_recipes(conn: sqlite3.Connection, *, meal_kind: str = "") -> list[dict[str, Any]]:
    if meal_kind in ("breakfast", "lunch", "dinner", "snack", "dessert"):
        rows = conn.execute(
            """
            SELECT *
            FROM recipes
            WHERE meal_kind = ?
            ORDER BY is_favorite DESC, title COLLATE NOCASE ASC
            """,
            (meal_kind,),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT *
            FROM recipes
            ORDER BY is_favorite DESC, title COLLATE NOCASE ASC
            """
        ).fetchall()
    return [dict(r) for r in rows]


def get_recipe(conn: sqlite3.Connection, recipe_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM recipes WHERE id = ?", (recipe_id,)).fetchone()
    return dict(row) if row else None


def create_recipe(
    *,
    title: str,
    meal_kind: str,
    prep_minutes: int,
    ingredients: list[dict[str, str]],
    instructions: str,
    is_favorite: bool = False,
) -> int:
    payload = json.dumps(ingredients, ensure_ascii=False)
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO recipes (
                title, meal_kind, prep_minutes, ingredients_json, instructions, is_favorite
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (title, meal_kind, prep_minutes, payload, instructions, 1 if is_favorite else 0),
        )
        return int(cur.lastrowid)


def update_recipe(
    recipe_id: int,
    *,
    title: str,
    meal_kind: str,
    prep_minutes: int,
    ingredients: list[dict[str, str]],
    instructions: str,
    is_favorite: bool,
) -> bool:
    payload = json.dumps(ingredients, ensure_ascii=False)
    with db_session() as conn:
        cur = conn.execute(
            """
            UPDATE recipes
            SET title = ?,
                meal_kind = ?,
                prep_minutes = ?,
                ingredients_json = ?,
                instructions = ?,
                is_favorite = ?
            WHERE id = ?
            """,
            (title, meal_kind, prep_minutes, payload, instructions, 1 if is_favorite else 0, recipe_id),
        )
        return cur.rowcount > 0


def toggle_recipe_favorite(recipe_id: int) -> bool | None:
    with db_session() as conn:
        row = conn.execute("SELECT is_favorite FROM recipes WHERE id = ?", (recipe_id,)).fetchone()
        if not row:
            return None
        new_val = 0 if int(row["is_favorite"]) == 1 else 1
        conn.execute("UPDATE recipes SET is_favorite = ? WHERE id = ?", (new_val, recipe_id))
        return bool(new_val)


def delete_recipe(recipe_id: int) -> bool:
    with db_session() as conn:
        cur = conn.execute("DELETE FROM recipes WHERE id = ?", (recipe_id,))
        return cur.rowcount > 0


def add_ingredients_to_grocery(
    ingredients: list[dict[str, str]],
    *,
    default_aisle: str = "Mercearia",
    recipe_title: str = "",
) -> dict[str, Any]:
    added: list[str] = []
    skipped: list[str] = []
    note = f"Receita: {recipe_title}" if recipe_title else ""
    with db_session() as conn:
        existing_rows = conn.execute(
            "SELECT norm_text(name) AS n FROM grocery_items WHERE in_cart = 0"
        ).fetchall()
        active_norms = {str(r["n"] or "") for r in existing_rows}

        for item in ingredients:
            name = str(item.get("name") or "").strip()[:80]
            if not name:
                continue
            norm = normalize_search_text(name)
            if not norm:
                continue
            if norm in active_norms:
                skipped.append(name)
                continue
            qty = str(item.get("qty") or "1 un").strip()[:40] or "1 un"
            aisle = str(item.get("aisle") or default_aisle).strip()[:40] or default_aisle
            conn.execute(
                """
                INSERT INTO grocery_items (name, aisle, quantity_label, in_cart, added_by, notes)
                VALUES (?, ?, ?, 0, 'couple', ?)
                """,
                (name, aisle, qty, note),
            )
            active_norms.add(norm)
            added.append(name)
    return {
        "added_count": len(added),
        "skipped_count": len(skipped),
        "added_names": added,
        "skipped_names": skipped,
    }


def list_weekly_menu(conn: sqlite3.Connection, week_start_date: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT
            wm.*,
            r.title AS recipe_title,
            r.prep_minutes AS recipe_prep_minutes
        FROM weekly_menu wm
        LEFT JOIN recipes r ON r.id = wm.recipe_id
        WHERE wm.week_start_date = ?
        ORDER BY wm.weekday_num ASC, wm.meal_slot ASC
        """,
        (week_start_date,),
    ).fetchall()
    return [dict(r) for r in rows]


def upsert_weekly_menu_slot(
    *,
    week_start_date: str,
    weekday_num: int,
    meal_slot: str,
    recipe_id: int | None,
    custom_meal: str,
) -> None:
    with db_session() as conn:
        if recipe_id is None and not custom_meal.strip():
            conn.execute(
                """
                DELETE FROM weekly_menu
                WHERE week_start_date = ? AND weekday_num = ? AND meal_slot = ?
                """,
                (week_start_date, weekday_num, meal_slot),
            )
            return
        conn.execute(
            """
            INSERT INTO weekly_menu (
                week_start_date, weekday_num, meal_slot, recipe_id, custom_meal
            )
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(week_start_date, weekday_num, meal_slot) DO UPDATE
            SET recipe_id = excluded.recipe_id,
                custom_meal = excluded.custom_meal
            """,
            (week_start_date, weekday_num, meal_slot, recipe_id, custom_meal.strip()[:100]),
        )


def clear_weekly_menu_slot(
    *,
    week_start_date: str,
    weekday_num: int,
    meal_slot: str,
) -> bool:
    with db_session() as conn:
        cur = conn.execute(
            """
            DELETE FROM weekly_menu
            WHERE week_start_date = ? AND weekday_num = ? AND meal_slot = ?
            """,
            (week_start_date, weekday_num, meal_slot),
        )
        return cur.rowcount > 0


# ---------------------------------------------------------------------------
# Estante a Dois (media_shelf)
# ---------------------------------------------------------------------------


def list_media_shelf(
    conn: sqlite3.Connection,
    *,
    kind: str = "",
    status: str = "",
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if kind.strip():
        clauses.append("LOWER(kind) = LOWER(?)")
        params.append(kind.strip())
    if status in ("want", "doing", "done"):
        clauses.append("status = ?")
        params.append(status)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = conn.execute(
        f"""
        SELECT *
        FROM media_shelf
        {where_sql}
        ORDER BY
            CASE status WHEN 'doing' THEN 0 WHEN 'want' THEN 1 ELSE 2 END,
            id DESC
        """,
        params,
    ).fetchall()
    return [dict(r) for r in rows]


def create_media_item(
    *,
    kind: str,
    title: str,
    suggested_by: str = "couple",
    status: str = "want",
    rating_note: str = "",
) -> int:
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO media_shelf (kind, title, suggested_by, status, rating_note)
            VALUES (?, ?, ?, ?, ?)
            """,
            (kind, title, suggested_by, status, rating_note),
        )
        return int(cur.lastrowid)


def update_media_item(
    item_id: int,
    *,
    kind: str,
    title: str,
    suggested_by: str,
    status: str,
    rating_note: str,
) -> bool:
    with db_session() as conn:
        cur = conn.execute(
            """
            UPDATE media_shelf
            SET kind = ?, title = ?, suggested_by = ?, status = ?, rating_note = ?
            WHERE id = ?
            """,
            (kind, title, suggested_by, status, rating_note, item_id),
        )
        return cur.rowcount > 0


def set_media_status(item_id: int, status: str) -> bool:
    with db_session() as conn:
        cur = conn.execute(
            "UPDATE media_shelf SET status = ? WHERE id = ?",
            (status, item_id),
        )
        return cur.rowcount > 0


def delete_media_item(item_id: int) -> bool:
    with db_session() as conn:
        cur = conn.execute("DELETE FROM media_shelf WHERE id = ?", (item_id,))
        return cur.rowcount > 0
