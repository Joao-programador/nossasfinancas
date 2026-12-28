from __future__ import annotations

import calendar
import sqlite3
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Any, Iterator

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "financas.db"

DEFAULT_INCOME_CATEGORIES = [
    "Salário",
    "Freelance",
    "Benefício",
    "Investimentos",
    "Extra",
]

DEFAULT_EXPENSE_CATEGORIES = [
    "Moradia",
    "Mercado",
    "Contas fixas",
    "Transporte",
    "Lazer e encontros",
    "Saúde",
    "Assinaturas",
    "Outros",
]


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    conn.execute("PRAGMA synchronous = NORMAL;")
    conn.execute("PRAGMA temp_store = MEMORY;")
    conn.execute("PRAGMA cache_size = -8000;")
    return conn


@contextmanager
def db_session() -> Iterator[sqlite3.Connection]:
    conn = get_conn()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with db_session() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS settings (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                partner1_name TEXT NOT NULL DEFAULT 'Você',
                partner2_name TEXT NOT NULL DEFAULT 'Namorada',
                split_mode TEXT NOT NULL DEFAULT 'proportional'
                    CHECK (split_mode IN ('proportional', 'equal', 'custom')),
                custom_p1_pct REAL NOT NULL DEFAULT 50.0
                    CHECK (custom_p1_pct >= 0.0 AND custom_p1_pct <= 100.0),
                goals_target_pct REAL NOT NULL DEFAULT 0.0
                    CHECK (goals_target_pct >= 0.0 AND goals_target_pct <= 100.0),
                free_notes TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS notes_plan (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                text TEXT NOT NULL,
                kind TEXT NOT NULL DEFAULT 'cut' CHECK (kind IN ('cut', 'adjust', 'idea')),
                estimated_saving REAL,
                owner TEXT NOT NULL DEFAULT 'couple' CHECK (owner IN ('p1', 'p2', 'couple')),
                is_done INTEGER NOT NULL DEFAULT 0 CHECK (is_done IN (0, 1)),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS category_budgets (
                category TEXT PRIMARY KEY,
                target_pct REAL NOT NULL CHECK (target_pct >= 0.0 AND target_pct <= 100.0),
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS entries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL CHECK (kind IN ('income', 'expense')),
                title TEXT NOT NULL,
                category TEXT NOT NULL,
                owner TEXT NOT NULL CHECK (owner IN ('p1', 'p2', 'couple')),
                amount REAL NOT NULL CHECK (amount > 0),
                due_day INTEGER NOT NULL CHECK (due_day BETWEEN 1 AND 31),
                is_recurring INTEGER NOT NULL DEFAULT 1 CHECK (is_recurring IN (0, 1)),
                start_month TEXT NOT NULL,
                end_month TEXT,
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS entry_months (
                entry_id INTEGER NOT NULL,
                month TEXT NOT NULL,
                is_done INTEGER NOT NULL DEFAULT 0 CHECK (is_done IN (0, 1)),
                is_skipped INTEGER NOT NULL DEFAULT 0 CHECK (is_skipped IN (0, 1)),
                PRIMARY KEY (entry_id, month),
                FOREIGN KEY (entry_id) REFERENCES entries(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS goals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                target_amount REAL NOT NULL CHECK (target_amount > 0),
                saved_amount REAL NOT NULL DEFAULT 0.0 CHECK (saved_amount >= 0),
                monthly_planned REAL NOT NULL DEFAULT 0.0 CHECK (monthly_planned >= 0),
                owner TEXT NOT NULL DEFAULT 'couple' CHECK (owner IN ('p1', 'p2', 'couple')),
                due_month TEXT,
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS goal_months (
                goal_id INTEGER NOT NULL,
                month TEXT NOT NULL,
                planned_amount REAL,
                is_contributed INTEGER NOT NULL DEFAULT 0 CHECK (is_contributed IN (0, 1)),
                PRIMARY KEY (goal_id, month),
                FOREIGN KEY (goal_id) REFERENCES goals(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_entries_kind_start ON entries (kind, start_month);
            CREATE INDEX IF NOT EXISTS idx_entry_months_month ON entry_months (month);
            CREATE INDEX IF NOT EXISTS idx_goal_months_month ON goal_months (month);
            """
        )
        # Migracao segura para bancos existentes criados antes da coluna goals_target_pct
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(settings)").fetchall()}
        if "goals_target_pct" not in cols:
            conn.execute(
                "ALTER TABLE settings ADD COLUMN goals_target_pct REAL NOT NULL DEFAULT 0.0"
            )
        if "free_notes" not in cols:
            conn.execute(
                "ALTER TABLE settings ADD COLUMN free_notes TEXT NOT NULL DEFAULT ''"
            )
        conn.execute(
            """
            INSERT OR IGNORE INTO settings (id, partner1_name, partner2_name, split_mode, custom_p1_pct, goals_target_pct, free_notes)
            VALUES (1, 'Você', 'Namorada', 'proportional', 50.0, 0.0, '')
            """
        )


def get_settings(conn: sqlite3.Connection) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM settings WHERE id = 1").fetchone()
    if not row:
        return {
            "partner1_name": "Você",
            "partner2_name": "Namorada",
            "split_mode": "proportional",
            "custom_p1_pct": 50.0,
            "goals_target_pct": 0.0,
        }
    data = dict(row)
    data.setdefault("goals_target_pct", 0.0)
    data.setdefault("free_notes", "")
    return data


# =====================================================
# CADERNO LIVRE DE CORTES E IDEIAS
# =====================================================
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


def create_note(text: str, kind: str, estimated_saving: float | None, owner: str) -> int:
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO notes_plan (text, kind, estimated_saving, owner, is_done)
            VALUES (?, ?, ?, ?, 0)
            """,
            (text, kind, round(estimated_saving, 2) if estimated_saving is not None else None, owner),
        )
        return int(cur.lastrowid)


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


def fetch_category_budgets(conn: sqlite3.Connection) -> dict[str, float]:
    rows = conn.execute(
        "SELECT category, target_pct FROM category_budgets ORDER BY category COLLATE NOCASE"
    ).fetchall()
    return {r["category"]: float(r["target_pct"]) for r in rows}


def save_budgets(budgets: dict[str, float], goals_target_pct: float) -> None:
    with db_session() as conn:
        conn.execute("DELETE FROM category_budgets")
        for cat, pct in budgets.items():
            clean_cat = cat.strip()
            if clean_cat and pct > 0:
                conn.execute(
                    """
                    INSERT INTO category_budgets (category, target_pct, updated_at)
                    VALUES (?, ?, CURRENT_TIMESTAMP)
                    """,
                    (clean_cat, round(float(pct), 1)),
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
    with db_session() as conn:
        if target_pct <= 0:
            conn.execute("DELETE FROM category_budgets WHERE category = ?", (clean_cat,))
        else:
            conn.execute(
                """
                INSERT INTO category_budgets (category, target_pct, updated_at)
                VALUES (?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(category) DO UPDATE
                SET target_pct = excluded.target_pct, updated_at = CURRENT_TIMESTAMP
                """,
                (clean_cat, round(float(target_pct), 1)),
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


def list_all_budget_categories(conn: sqlite3.Connection) -> list[str]:
    merged: list[str] = list(DEFAULT_EXPENSE_CATEGORIES)
    seen = {c.lower() for c in merged}
    for row in conn.execute(
        """
        SELECT category FROM entries WHERE kind = 'expense'
        UNION
        SELECT category FROM category_budgets
        ORDER BY category COLLATE NOCASE
        """
    ).fetchall():
        cat = row["category"].strip()
        if cat and cat.lower() not in seen:
            merged.append(cat)
            seen.add(cat.lower())
    return merged


def update_settings(
    partner1_name: str,
    partner2_name: str,
    split_mode: str,
    custom_p1_pct: float,
) -> dict[str, Any]:
    with db_session() as conn:
        conn.execute(
            """
            UPDATE settings
            SET partner1_name = ?,
                partner2_name = ?,
                split_mode = ?,
                custom_p1_pct = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = 1
            """,
            (partner1_name, partner2_name, split_mode, custom_p1_pct),
        )
        return get_settings(conn)


def update_split_mode(split_mode: str, custom_p1_pct: float | None = None) -> dict[str, Any]:
    with db_session() as conn:
        if custom_p1_pct is not None:
            conn.execute(
                """
                UPDATE settings
                SET split_mode = ?, custom_p1_pct = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = 1
                """,
                (split_mode, custom_p1_pct),
            )
        else:
            conn.execute(
                """
                UPDATE settings
                SET split_mode = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = 1
                """,
                (split_mode,),
            )
        return get_settings(conn)


def effective_day(due_day: int, month: str) -> int:
    year, mon = map(int, month.split("-"))
    last_day = calendar.monthrange(year, mon)[1]
    return min(due_day, last_day)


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

    items: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        item["display_day"] = effective_day(item["due_day"], month)
        item["is_done"] = bool(item["is_done"])
        item["is_recurring"] = bool(item["is_recurring"])
        items.append(item)
    return items


def fetch_entry(conn: sqlite3.Connection, entry_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM entries WHERE id = ?", (entry_id,)).fetchone()
    if not row:
        return None
    item = dict(row)
    item["is_recurring"] = bool(item["is_recurring"])
    return item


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
    notes: str,
) -> int:
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO entries (kind, title, category, owner, amount, due_day, is_recurring, start_month, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                kind,
                title,
                category,
                owner,
                round(amount, 2),
                due_day,
                1 if is_recurring else 0,
                start_month,
                notes,
            ),
        )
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
    notes: str,
) -> bool:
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
                notes = ?
            WHERE id = ?
            """,
            (
                kind,
                title,
                category,
                owner,
                round(amount, 2),
                due_day,
                1 if is_recurring else 0,
                start_month,
                notes,
                entry_id,
            ),
        )
        return cur.rowcount > 0


def toggle_entry_done(entry_id: int, month: str) -> bool | None:
    with db_session() as conn:
        exists = conn.execute("SELECT 1 FROM entries WHERE id = ?", (entry_id,)).fetchone()
        if not exists:
            return None
        row = conn.execute(
            "SELECT is_done FROM entry_months WHERE entry_id = ? AND month = ?",
            (entry_id, month),
        ).fetchone()
        new_state = 0 if (row and row["is_done"]) else 1
        conn.execute(
            """
            INSERT INTO entry_months (entry_id, month, is_done, is_skipped)
            VALUES (?, ?, ?, 0)
            ON CONFLICT(entry_id, month) DO UPDATE SET is_done = excluded.is_done
            """,
            (entry_id, month, new_state),
        )
        return bool(new_state)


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


# =====================================================
# OBJETIVOS / METAS
# =====================================================
def fetch_goals_for_month(conn: sqlite3.Connection, month: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT
            g.id,
            g.title,
            g.target_amount,
            g.saved_amount,
            g.monthly_planned,
            g.owner,
            g.due_month,
            g.notes,
            gm.planned_amount AS month_override,
            COALESCE(gm.is_contributed, 0) AS is_contributed,
            COALESCE(
                (
                    SELECT SUM(COALESCE(gm2.planned_amount, g.monthly_planned))
                    FROM goal_months gm2
                    WHERE gm2.goal_id = g.id AND gm2.is_contributed = 1
                ),
                0.0
            ) AS contributed_total
        FROM goals g
        LEFT JOIN goal_months gm
            ON gm.goal_id = g.id AND gm.month = ?
        ORDER BY g.id ASC
        """,
        (month,),
    ).fetchall()

    goals: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        item["is_contributed"] = bool(item["is_contributed"])
        item["has_month_override"] = item["month_override"] is not None
        item["monthly_this_month"] = round(
            float(item["month_override"]) if item["month_override"] is not None else float(item["monthly_planned"]),
            2,
        )
        item["current_saved"] = round(float(item["saved_amount"]) + float(item["contributed_total"]), 2)
        goals.append(item)
    return goals


def fetch_goal(conn: sqlite3.Connection, goal_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM goals WHERE id = ?", (goal_id,)).fetchone()
    return dict(row) if row else None


def create_goal(
    *,
    title: str,
    target_amount: float,
    saved_amount: float,
    monthly_planned: float,
    owner: str,
    due_month: str | None,
    notes: str,
) -> int:
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO goals (title, target_amount, saved_amount, monthly_planned, owner, due_month, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                title,
                round(target_amount, 2),
                round(saved_amount, 2),
                round(monthly_planned, 2),
                owner,
                due_month or None,
                notes,
            ),
        )
        return int(cur.lastrowid)


def update_goal(
    goal_id: int,
    *,
    title: str,
    target_amount: float,
    saved_amount: float,
    monthly_planned: float,
    owner: str,
    due_month: str | None,
    notes: str,
) -> bool:
    with db_session() as conn:
        cur = conn.execute(
            """
            UPDATE goals
            SET title = ?,
                target_amount = ?,
                saved_amount = ?,
                monthly_planned = ?,
                owner = ?,
                due_month = ?,
                notes = ?
            WHERE id = ?
            """,
            (
                title,
                round(target_amount, 2),
                round(saved_amount, 2),
                round(monthly_planned, 2),
                owner,
                due_month or None,
                notes,
                goal_id,
            ),
        )
        return cur.rowcount > 0


def set_goal_month_amount(goal_id: int, month: str, amount: float) -> bool:
    with db_session() as conn:
        exists = conn.execute("SELECT 1 FROM goals WHERE id = ?", (goal_id,)).fetchone()
        if not exists:
            return False
        conn.execute(
            """
            INSERT INTO goal_months (goal_id, month, planned_amount, is_contributed)
            VALUES (?, ?, ?, 0)
            ON CONFLICT(goal_id, month) DO UPDATE SET planned_amount = excluded.planned_amount
            """,
            (goal_id, month, round(amount, 2)),
        )
        return True


def toggle_goal_contributed(goal_id: int, month: str) -> bool | None:
    with db_session() as conn:
        goal = conn.execute(
            "SELECT monthly_planned FROM goals WHERE id = ?",
            (goal_id,),
        ).fetchone()
        if not goal:
            return None
        row = conn.execute(
            "SELECT planned_amount, is_contributed FROM goal_months WHERE goal_id = ? AND month = ?",
            (goal_id, month),
        ).fetchone()
        new_state = 0 if (row and row["is_contributed"]) else 1
        snap_amount = (
            float(row["planned_amount"])
            if (row and row["planned_amount"] is not None)
            else float(goal["monthly_planned"])
        )
        conn.execute(
            """
            INSERT INTO goal_months (goal_id, month, planned_amount, is_contributed)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(goal_id, month) DO UPDATE
            SET is_contributed = excluded.is_contributed,
                planned_amount = COALESCE(goal_months.planned_amount, excluded.planned_amount)
            """,
            (goal_id, month, round(snap_amount, 2), new_state),
        )
        return bool(new_state)


def delete_goal(goal_id: int) -> bool:
    with db_session() as conn:
        cur = conn.execute("DELETE FROM goals WHERE id = ?", (goal_id,))
        return cur.rowcount > 0


def shift_month(month: str, delta: int) -> str:
    year, mon = map(int, month.split("-"))
    total = year * 12 + (mon - 1) + delta
    new_year, new_mon_idx = divmod(total, 12)
    return f"{new_year:04d}-{new_mon_idx + 1:02d}"


def current_month_str() -> str:
    today = date.today()
    return f"{today.year:04d}-{today.month:02d}"


def list_all_categories(conn: sqlite3.Connection, kind: str) -> list[str]:
    defaults = DEFAULT_INCOME_CATEGORIES if kind == "income" else DEFAULT_EXPENSE_CATEGORIES
    rows = conn.execute(
        "SELECT DISTINCT category FROM entries WHERE kind = ? ORDER BY category COLLATE NOCASE",
        (kind,),
    ).fetchall()
    merged: list[str] = list(defaults)
    seen = {c.lower() for c in defaults}
    for r in rows:
        cat = r["category"].strip()
        if cat and cat.lower() not in seen:
            merged.append(cat)
            seen.add(cat.lower())
    return merged
