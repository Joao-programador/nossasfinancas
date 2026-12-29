from __future__ import annotations

import logging
import sqlite3

from core.config import DEFAULT_EXPENSE_CATEGORIES
from repositories.connection import create_backup_snapshot, db_session, get_db_path

logger = logging.getLogger("nossas_financas.migrations")


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def _table_columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
    return {r["name"] for r in conn.execute(f"PRAGMA table_info({table_name})").fetchall()}


def _migration_v1(conn: sqlite3.Connection) -> None:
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

        CREATE TABLE IF NOT EXISTS macro_categories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE COLLATE NOCASE,
            target_pct REAL NOT NULL DEFAULT 0.0 CHECK (target_pct >= 0.0 AND target_pct <= 100.0),
            color_key TEXT NOT NULL DEFAULT 'rose' CHECK (color_key IN ('green', 'rose', 'red')),
            includes_goals INTEGER NOT NULL DEFAULT 0 CHECK (includes_goals IN (0, 1)),
            sort_order INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS categories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE COLLATE NOCASE,
            macro_id INTEGER,
            target_pct REAL NOT NULL DEFAULT 0.0 CHECK (target_pct >= 0.0 AND target_pct <= 100.0),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (macro_id) REFERENCES macro_categories(id) ON DELETE SET NULL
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

    cols = _table_columns(conn, "settings")
    if "goals_target_pct" not in cols:
        conn.execute("ALTER TABLE settings ADD COLUMN goals_target_pct REAL NOT NULL DEFAULT 0.0")
    if "free_notes" not in cols:
        conn.execute("ALTER TABLE settings ADD COLUMN free_notes TEXT NOT NULL DEFAULT ''")

    conn.execute(
        """
        INSERT OR IGNORE INTO settings
            (id, partner1_name, partner2_name, split_mode, custom_p1_pct, goals_target_pct, free_notes)
        VALUES (1, 'Você', 'Namorada', 'proportional', 50.0, 0.0, '')
        """
    )

    # Migra tabela legada category_budgets para categories.target_pct e remove duplicidade
    legacy_budgets: dict[str, tuple[str, float]] = {}
    if _table_exists(conn, "category_budgets"):
        for r in conn.execute("SELECT category, target_pct FROM category_budgets").fetchall():
            name = str(r["category"]).strip()
            if name:
                legacy_budgets[name.lower()] = (name, round(max(0.0, min(100.0, float(r["target_pct"]))), 1))

    existing_count = conn.execute("SELECT COUNT(*) FROM categories").fetchone()[0]
    existing_map = {
        r["name"].strip().lower(): (int(r["id"]), float(r["target_pct"]))
        for r in conn.execute("SELECT id, name, target_pct FROM categories").fetchall()
    }

    seed_names: list[str] = list(DEFAULT_EXPENSE_CATEGORIES)
    for row in conn.execute("SELECT DISTINCT category FROM entries WHERE kind = 'expense'").fetchall():
        c = str(row["category"]).strip()
        if c:
            seed_names.append(c)
    for orig_name, _ in legacy_budgets.values():
        seed_names.append(orig_name)

    for raw_name in seed_names:
        name = raw_name.strip()
        if not name:
            continue
        key = name.lower()
        if key in existing_map:
            cid, current_pct = existing_map[key]
            if current_pct <= 0 and key in legacy_budgets and legacy_budgets[key][1] > 0:
                conn.execute("UPDATE categories SET target_pct = ? WHERE id = ?", (legacy_budgets[key][1], cid))
            continue
        if existing_count > 0 and name in DEFAULT_EXPENSE_CATEGORIES and key not in legacy_budgets:
            continue
        pct = legacy_budgets[key][1] if key in legacy_budgets else 0.0
        conn.execute(
            "INSERT OR IGNORE INTO categories (name, macro_id, target_pct) VALUES (?, NULL, ?)",
            (name, pct),
        )
        existing_map[key] = (-1, pct)

    if _table_exists(conn, "category_budgets"):
        conn.execute("DROP TABLE category_budgets")


def _migration_v2(conn: sqlite3.Connection) -> None:
    # Divisao mensalizada
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS month_settings (
            month TEXT PRIMARY KEY,
            split_mode TEXT NOT NULL CHECK (split_mode IN ('proportional', 'equal', 'custom')),
            custom_p1_pct REAL NOT NULL CHECK (custom_p1_pct >= 0.0 AND custom_p1_pct <= 100.0),
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    # Cartao de credito, parcelamento e responsavel padrao pelo pagamento
    entry_cols = _table_columns(conn, "entries")
    if "payment_method" not in entry_cols:
        conn.execute(
            "ALTER TABLE entries ADD COLUMN payment_method TEXT NOT NULL DEFAULT 'normal' "
            "CHECK (payment_method IN ('normal', 'card'))"
        )
    if "card_name" not in entry_cols:
        conn.execute("ALTER TABLE entries ADD COLUMN card_name TEXT NOT NULL DEFAULT ''")
    if "installment_total" not in entry_cols:
        conn.execute("ALTER TABLE entries ADD COLUMN installment_total INTEGER")
    if "default_paid_by" not in entry_cols:
        conn.execute(
            "ALTER TABLE entries ADD COLUMN default_paid_by TEXT "
            "CHECK (default_paid_by IN ('p1', 'p2', 'couple') OR default_paid_by IS NULL)"
        )

    # Valor realizado mensal e quem pagou efetivamente (acerto entre o casal)
    em_cols = _table_columns(conn, "entry_months")
    if "actual_amount" not in em_cols:
        conn.execute("ALTER TABLE entry_months ADD COLUMN actual_amount REAL")
    if "paid_by" not in em_cols:
        conn.execute(
            "ALTER TABLE entry_months ADD COLUMN paid_by TEXT "
            "CHECK (paid_by IN ('p1', 'p2', 'couple') OR paid_by IS NULL)"
        )

    conn.execute("CREATE INDEX IF NOT EXISTS idx_entries_payment ON entries (payment_method)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_entries_owner ON entries (owner)")


MIGRATIONS = [
    (1, _migration_v1),
    (2, _migration_v2),
]


def init_db() -> None:
    db_path = get_db_path()
    existed = db_path.exists() and db_path.stat().st_size > 0
    with db_session() as conn:
        current_version = int(conn.execute("PRAGMA user_version").fetchone()[0])

    pending = [(ver, fn) for ver, fn in MIGRATIONS if ver > current_version]
    if existed and pending:
        try:
            create_backup_snapshot(label=f"pre-v{pending[-1][0]}")
        except Exception as exc:
            logger.warning("Backup automático antes da migração falhou: %s", exc)

    with db_session() as conn:
        current_version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        for ver, fn in MIGRATIONS:
            if current_version < ver:
                fn(conn)
                conn.execute(f"PRAGMA user_version = {ver}")
                current_version = ver
