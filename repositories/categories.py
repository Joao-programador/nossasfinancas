from __future__ import annotations

import sqlite3
from typing import Any

from core.config import DEFAULT_EXPENSE_CATEGORIES, DEFAULT_INCOME_CATEGORIES
from repositories.connection import db_session


def ensure_category(conn: sqlite3.Connection, name: str) -> int:
    clean = name.strip()
    if not clean:
        raise ValueError("Nome de categoria vazio.")
    row = conn.execute("SELECT id FROM categories WHERE LOWER(name) = LOWER(?)", (clean,)).fetchone()
    if row:
        return int(row["id"])
    cur = conn.execute(
        "INSERT INTO categories (name, macro_id, target_pct) VALUES (?, NULL, 0.0)",
        (clean,),
    )
    return int(cur.lastrowid)


def fetch_macros(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM macro_categories ORDER BY sort_order ASC, id ASC"
    ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        item["includes_goals"] = bool(item["includes_goals"])
        item["is_essential"] = bool(item.get("is_essential"))
        out.append(item)
    return out


def fetch_categories(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT
            c.id,
            c.name,
            c.macro_id,
            c.target_pct,
            c.allow_rollover,
            m.name AS macro_name,
            m.color_key AS macro_color
        FROM categories c
        LEFT JOIN macro_categories m ON m.id = c.macro_id
        ORDER BY c.name COLLATE NOCASE
        """
    ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        item["allow_rollover"] = bool(item.get("allow_rollover"))
        out.append(item)
    return out


def fetch_category_budgets(conn: sqlite3.Connection) -> dict[str, float]:
    rows = conn.execute(
        "SELECT name, target_pct FROM categories WHERE target_pct > 0 ORDER BY name COLLATE NOCASE"
    ).fetchall()
    return {r["name"]: float(r["target_pct"]) for r in rows}


def sum_category_targets_excluding(
    conn: sqlite3.Connection,
    *,
    exclude_cat_id: int | None = None,
    exclude_name: str | None = None,
) -> float:
    rows = conn.execute("SELECT id, name, target_pct FROM categories WHERE target_pct > 0").fetchall()
    total = 0.0
    excl_lower = exclude_name.strip().lower() if exclude_name else None
    for r in rows:
        if exclude_cat_id is not None and int(r["id"]) == exclude_cat_id:
            continue
        if excl_lower and r["name"].strip().lower() == excl_lower:
            continue
        total += float(r["target_pct"])
    return round(total, 1)


def sum_macro_targets_excluding(conn: sqlite3.Connection, *, exclude_macro_id: int | None = None) -> float:
    if exclude_macro_id is not None:
        val = conn.execute(
            "SELECT COALESCE(SUM(target_pct), 0.0) FROM macro_categories WHERE id != ?",
            (exclude_macro_id,),
        ).fetchone()[0]
    else:
        val = conn.execute("SELECT COALESCE(SUM(target_pct), 0.0) FROM macro_categories").fetchone()[0]
    return round(float(val), 1)


def save_budgets(budgets: dict[str, float], goals_target_pct: float) -> None:
    with db_session() as conn:
        conn.execute("UPDATE categories SET target_pct = 0.0")
        for cat, pct in budgets.items():
            clean_cat = cat.strip()
            if clean_cat and pct > 0:
                rounded = round(float(pct), 1)
                row = conn.execute(
                    "SELECT id FROM categories WHERE LOWER(name) = LOWER(?)",
                    (clean_cat,),
                ).fetchone()
                if row:
                    conn.execute(
                        "UPDATE categories SET target_pct = ? WHERE id = ?",
                        (rounded, row["id"]),
                    )
                else:
                    conn.execute(
                        "INSERT INTO categories (name, macro_id, target_pct) VALUES (?, NULL, ?)",
                        (clean_cat, rounded),
                    )
        conn.execute(
            """
            UPDATE settings
            SET goals_target_pct = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = 1
            """,
            (round(float(goals_target_pct), 1),),
        )


def set_single_budget(category: str, target_pct: float) -> None:
    clean_cat = category.strip()
    if not clean_cat:
        return
    rounded = round(max(0.0, float(target_pct)), 1)
    with db_session() as conn:
        row = conn.execute(
            "SELECT id FROM categories WHERE LOWER(name) = LOWER(?)",
            (clean_cat,),
        ).fetchone()
        if row:
            conn.execute("UPDATE categories SET target_pct = ? WHERE id = ?", (rounded, row["id"]))
        else:
            conn.execute(
                "INSERT INTO categories (name, macro_id, target_pct) VALUES (?, NULL, ?)",
                (clean_cat, rounded),
            )


def set_goals_target_pct(target_pct: float) -> None:
    with db_session() as conn:
        conn.execute(
            """
            UPDATE settings
            SET goals_target_pct = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = 1
            """,
            (round(float(target_pct), 1),),
        )


def count_all_entries_by_category(conn: sqlite3.Connection) -> dict[str, int]:
    rows = conn.execute(
        "SELECT LOWER(category) AS k, COUNT(*) AS cnt FROM entries WHERE kind = 'expense' GROUP BY LOWER(category)"
    ).fetchall()
    return {r["k"]: int(r["cnt"]) for r in rows}


def create_macro(
    name: str,
    target_pct: float,
    color_key: str,
    includes_goals: bool,
    is_essential: bool = False,
) -> int:
    with db_session() as conn:
        max_order = conn.execute("SELECT COALESCE(MAX(sort_order), 0) FROM macro_categories").fetchone()[0]
        cur = conn.execute(
            """
            INSERT INTO macro_categories (name, target_pct, color_key, includes_goals, is_essential, sort_order)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                name.strip(),
                round(float(target_pct), 1),
                color_key,
                1 if includes_goals else 0,
                1 if is_essential else 0,
                int(max_order) + 1,
            ),
        )
        return int(cur.lastrowid)


def update_macro(
    macro_id: int,
    *,
    name: str,
    target_pct: float,
    color_key: str,
    includes_goals: bool,
    is_essential: bool = False,
) -> bool:
    with db_session() as conn:
        cur = conn.execute(
            """
            UPDATE macro_categories
            SET name = ?, target_pct = ?, color_key = ?, includes_goals = ?, is_essential = ?
            WHERE id = ?
            """,
            (
                name.strip(),
                round(float(target_pct), 1),
                color_key,
                1 if includes_goals else 0,
                1 if is_essential else 0,
                macro_id,
            ),
        )
        return cur.rowcount > 0


def move_macro(macro_id: int, direction: str) -> bool:
    with db_session() as conn:
        rows = conn.execute(
            "SELECT id, sort_order FROM macro_categories ORDER BY sort_order ASC, id ASC"
        ).fetchall()
        ids = [int(r["id"]) for r in rows]
        if macro_id not in ids:
            return False
        idx = ids.index(macro_id)
        swap_idx = idx - 1 if direction == "up" else idx + 1
        if swap_idx < 0 or swap_idx >= len(ids):
            return False
        ids[idx], ids[swap_idx] = ids[swap_idx], ids[idx]
        for new_order, mid in enumerate(ids, start=1):
            conn.execute("UPDATE macro_categories SET sort_order = ? WHERE id = ?", (new_order, mid))
        return True


def delete_macro(macro_id: int) -> bool:
    with db_session() as conn:
        cur = conn.execute("DELETE FROM macro_categories WHERE id = ?", (macro_id,))
        return cur.rowcount > 0


def create_category(
    name: str,
    macro_id: int | None,
    target_pct: float,
    allow_rollover: bool = False,
) -> int:
    rounded = round(max(0.0, float(target_pct)), 1)
    clean = name.strip()
    with db_session() as conn:
        cur = conn.execute(
            "INSERT INTO categories (name, macro_id, target_pct, allow_rollover) VALUES (?, ?, ?, ?)",
            (clean, macro_id, rounded, 1 if allow_rollover else 0),
        )
        return int(cur.lastrowid)


def update_category(
    cat_id: int,
    *,
    name: str,
    macro_id: int | None,
    target_pct: float,
    allow_rollover: bool = False,
) -> bool:
    clean = name.strip()
    rounded = round(max(0.0, float(target_pct)), 1)
    with db_session() as conn:
        old = conn.execute("SELECT name FROM categories WHERE id = ?", (cat_id,)).fetchone()
        if not old:
            return False
        old_name = old["name"]
        conn.execute(
            "UPDATE categories SET name = ?, macro_id = ?, target_pct = ?, allow_rollover = ? WHERE id = ?",
            (clean, macro_id, rounded, 1 if allow_rollover else 0, cat_id),
        )
        if old_name != clean:
            conn.execute(
                "UPDATE entries SET category = ? WHERE kind = 'expense' AND LOWER(category) = LOWER(?)",
                (clean, old_name),
            )
        return True


def delete_category(cat_id: int, move_to_name: str | None = None) -> tuple[bool, int]:
    with db_session() as conn:
        old = conn.execute("SELECT name FROM categories WHERE id = ?", (cat_id,)).fetchone()
        if not old:
            return False, 0
        old_name = old["name"]
        cnt = conn.execute(
            "SELECT COUNT(*) FROM entries WHERE kind = 'expense' AND LOWER(category) = LOWER(?)",
            (old_name,),
        ).fetchone()[0]
        if cnt > 0:
            target = (move_to_name or "").strip()
            if not target or target.lower() == old_name.lower():
                return False, int(cnt)
            target_id = ensure_category(conn, target)
            conn.execute(
                "UPDATE entries SET category = ?, category_id = ? WHERE kind = 'expense' AND LOWER(category) = LOWER(?)",
                (target, target_id, old_name),
            )
        conn.execute("DELETE FROM categories WHERE id = ?", (cat_id,))
        return True, 0


def list_all_budget_categories(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute("SELECT name FROM categories ORDER BY name COLLATE NOCASE").fetchall()
    return [r["name"] for r in rows]


def list_all_categories(conn: sqlite3.Connection, kind: str) -> list[str]:
    if kind == "expense":
        rows = conn.execute("SELECT name FROM categories ORDER BY name COLLATE NOCASE").fetchall()
        merged: list[str] = [r["name"] for r in rows]
        seen = {c.lower() for c in merged}
        for r in conn.execute(
            "SELECT DISTINCT category FROM entries WHERE kind = 'expense' ORDER BY category COLLATE NOCASE"
        ).fetchall():
            cat = r["category"].strip()
            if cat and cat.lower() not in seen:
                merged.append(cat)
                seen.add(cat.lower())
        return merged or list(DEFAULT_EXPENSE_CATEGORIES)

    defaults = DEFAULT_INCOME_CATEGORIES
    rows = conn.execute(
        "SELECT DISTINCT category FROM entries WHERE kind = ? ORDER BY category COLLATE NOCASE",
        (kind,),
    ).fetchall()
    merged = list(defaults)
    seen = {c.lower() for c in defaults}
    for r in rows:
        cat = r["category"].strip()
        if cat and cat.lower() not in seen:
            merged.append(cat)
            seen.add(cat.lower())
    return merged
