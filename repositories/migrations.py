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
    statements = [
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
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS notes_plan (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            text TEXT NOT NULL,
            kind TEXT NOT NULL DEFAULT 'cut' CHECK (kind IN ('cut', 'adjust', 'idea')),
            estimated_saving REAL,
            owner TEXT NOT NULL DEFAULT 'couple' CHECK (owner IN ('p1', 'p2', 'couple')),
            is_done INTEGER NOT NULL DEFAULT 0 CHECK (is_done IN (0, 1)),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS macro_categories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE COLLATE NOCASE,
            target_pct REAL NOT NULL DEFAULT 0.0 CHECK (target_pct >= 0.0 AND target_pct <= 100.0),
            color_key TEXT NOT NULL DEFAULT 'rose' CHECK (color_key IN ('green', 'rose', 'red')),
            includes_goals INTEGER NOT NULL DEFAULT 0 CHECK (includes_goals IN (0, 1)),
            sort_order INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS categories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE COLLATE NOCASE,
            macro_id INTEGER,
            target_pct REAL NOT NULL DEFAULT 0.0 CHECK (target_pct >= 0.0 AND target_pct <= 100.0),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (macro_id) REFERENCES macro_categories(id) ON DELETE SET NULL
        )
        """,
        """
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
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS entry_months (
            entry_id INTEGER NOT NULL,
            month TEXT NOT NULL,
            is_done INTEGER NOT NULL DEFAULT 0 CHECK (is_done IN (0, 1)),
            is_skipped INTEGER NOT NULL DEFAULT 0 CHECK (is_skipped IN (0, 1)),
            PRIMARY KEY (entry_id, month),
            FOREIGN KEY (entry_id) REFERENCES entries(id) ON DELETE CASCADE
        )
        """,
        """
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
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS goal_months (
            goal_id INTEGER NOT NULL,
            month TEXT NOT NULL,
            planned_amount REAL,
            is_contributed INTEGER NOT NULL DEFAULT 0 CHECK (is_contributed IN (0, 1)),
            PRIMARY KEY (goal_id, month),
            FOREIGN KEY (goal_id) REFERENCES goals(id) ON DELETE CASCADE
        )
        """,
        "CREATE INDEX IF NOT EXISTS idx_entries_kind_start ON entries (kind, start_month)",
        "CREATE INDEX IF NOT EXISTS idx_entry_months_month ON entry_months (month)",
        "CREATE INDEX IF NOT EXISTS idx_goal_months_month ON goal_months (month)",
    ]
    for stmt in statements:
        conn.execute(stmt)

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


def _migration_v3(conn: sqlite3.Connection) -> None:
    from repositories.categories import ensure_category

    # 1. Evolucao de settings
    settings_cols = _table_columns(conn, "settings")
    settings_additions = [
        (
            "couple_income_policy",
            "ALTER TABLE settings ADD COLUMN couple_income_policy TEXT NOT NULL DEFAULT 'separate' "
            "CHECK (couple_income_policy IN ('separate', 'offset_shared', 'split_pockets'))",
        ),
        (
            "default_home_tab",
            "ALTER TABLE settings ADD COLUMN default_home_tab TEXT NOT NULL DEFAULT 'today' "
            "CHECK (default_home_tab IN ('today', 'financas'))",
        ),
        (
            "enabled_modules_json",
            "ALTER TABLE settings ADD COLUMN enabled_modules_json TEXT NOT NULL "
            "DEFAULT '{\"today\":true,\"financas\":true,\"compras\":true,\"casa\":true,"
            "\"planos\":true,\"agenda\":true,\"cozinha\":true,\"pets\":false,\"patrimonio\":true}'",
        ),
        ("p1_weekly_hours", "ALTER TABLE settings ADD COLUMN p1_weekly_hours REAL NOT NULL DEFAULT 40.0"),
        ("p2_weekly_hours", "ALTER TABLE settings ADD COLUMN p2_weekly_hours REAL NOT NULL DEFAULT 40.0"),
        ("emergency_target_months", "ALTER TABLE settings ADD COLUMN emergency_target_months INTEGER NOT NULL DEFAULT 6"),
        ("cash_safety_floor", "ALTER TABLE settings ADD COLUMN cash_safety_floor REAL NOT NULL DEFAULT 0.0"),
        ("fun_money_pct", "ALTER TABLE settings ADD COLUMN fun_money_pct REAL NOT NULL DEFAULT 0.0"),
        ("pin_hash", "ALTER TABLE settings ADD COLUMN pin_hash TEXT NOT NULL DEFAULT ''"),
        ("pin_salt", "ALTER TABLE settings ADD COLUMN pin_salt TEXT NOT NULL DEFAULT ''"),
        ("pin_timeout_min", "ALTER TABLE settings ADD COLUMN pin_timeout_min INTEGER NOT NULL DEFAULT 0"),
        ("last_auto_backup_date", "ALTER TABLE settings ADD COLUMN last_auto_backup_date TEXT NOT NULL DEFAULT ''"),
    ]
    for col_name, ddl in settings_additions:
        if col_name not in settings_cols:
            conn.execute(ddl)

    # 2. Evolucao de macro_categories, categories, entries, goals e notes_plan
    macro_cols = _table_columns(conn, "macro_categories")
    if "is_essential" not in macro_cols:
        conn.execute(
            "ALTER TABLE macro_categories ADD COLUMN is_essential INTEGER NOT NULL DEFAULT 0 "
            "CHECK (is_essential IN (0, 1))"
        )

    cat_cols = _table_columns(conn, "categories")
    if "allow_rollover" not in cat_cols:
        conn.execute(
            "ALTER TABLE categories ADD COLUMN allow_rollover INTEGER NOT NULL DEFAULT 0 "
            "CHECK (allow_rollover IN (0, 1))"
        )

    entry_cols = _table_columns(conn, "entries")
    if "category_id" not in entry_cols:
        conn.execute(
            "ALTER TABLE entries ADD COLUMN category_id INTEGER REFERENCES categories(id) ON DELETE SET NULL"
        )
    if "split_override_p1_pct" not in entry_cols:
        conn.execute(
            "ALTER TABLE entries ADD COLUMN split_override_p1_pct REAL "
            "CHECK (split_override_p1_pct IS NULL OR (split_override_p1_pct >= 0.0 AND split_override_p1_pct <= 100.0))"
        )
    if "purchase_date" not in entry_cols:
        conn.execute("ALTER TABLE entries ADD COLUMN purchase_date TEXT")

    goal_cols = _table_columns(conn, "goals")
    if "is_emergency_fund" not in goal_cols:
        conn.execute(
            "ALTER TABLE goals ADD COLUMN is_emergency_fund INTEGER NOT NULL DEFAULT 0 "
            "CHECK (is_emergency_fund IN (0, 1))"
        )
    if "priority" not in goal_cols:
        conn.execute("ALTER TABLE goals ADD COLUMN priority INTEGER NOT NULL DEFAULT 0")

    notes_cols = _table_columns(conn, "notes_plan")
    if "wait_until_date" not in notes_cols:
        conn.execute("DROP TABLE IF EXISTS notes_plan_v3")
        conn.execute(
            """
            CREATE TABLE notes_plan_v3 (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                text TEXT NOT NULL,
                kind TEXT NOT NULL DEFAULT 'cut' CHECK (kind IN ('cut', 'adjust', 'idea', 'wish')),
                estimated_saving REAL,
                owner TEXT NOT NULL DEFAULT 'couple' CHECK (owner IN ('p1', 'p2', 'couple')),
                is_done INTEGER NOT NULL DEFAULT 0 CHECK (is_done IN (0, 1)),
                wait_until_date TEXT,
                wish_status TEXT CHECK (wish_status IS NULL OR wish_status IN ('cooling', 'ready', 'bought', 'abandoned')),
                decided_at TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.execute(
            """
            INSERT INTO notes_plan_v3 (id, text, kind, estimated_saving, owner, is_done, created_at)
            SELECT id, text, kind, estimated_saving, owner, is_done, created_at
            FROM notes_plan
            """
        )
        conn.execute("DROP TABLE notes_plan")
        conn.execute("ALTER TABLE notes_plan_v3 RENAME TO notes_plan")

    # 3. Acerto acumulado entre meses
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS settlements (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            month TEXT NOT NULL,
            from_partner TEXT NOT NULL CHECK (from_partner IN ('p1', 'p2')),
            to_partner TEXT NOT NULL CHECK (to_partner IN ('p1', 'p2')),
            amount REAL NOT NULL CHECK (amount > 0),
            settled_date TEXT NOT NULL,
            note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CHECK (from_partner != to_partner)
        )
        """
    )

    # 4. Ritual de fechamento do mes e check-in emocional
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS month_closures (
            month TEXT PRIMARY KEY,
            closed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            mood_p1 TEXT CHECK (mood_p1 IS NULL OR mood_p1 IN ('light', 'balanced', 'tight', 'stressed')),
            mood_p2 TEXT CHECK (mood_p2 IS NULL OR mood_p2 IN ('light', 'balanced', 'tight', 'stressed')),
            focus_next_month TEXT NOT NULL DEFAULT '',
            reflection_note TEXT NOT NULL DEFAULT '',
            approved_treat TEXT NOT NULL DEFAULT '',
            total_income REAL NOT NULL DEFAULT 0.0,
            total_expenses REAL NOT NULL DEFAULT 0.0,
            total_goals REAL NOT NULL DEFAULT 0.0,
            free_balance REAL NOT NULL DEFAULT 0.0,
            snapshot_json TEXT NOT NULL DEFAULT '{}',
            is_locked INTEGER NOT NULL DEFAULT 1 CHECK (is_locked IN (0, 1))
        )
        """
    )

    # 5. Pilha de Desfazer e alertas silenciados
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS undo_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            action_label TEXT NOT NULL,
            action_type TEXT NOT NULL,
            inverse_payload_json TEXT NOT NULL,
            is_undone INTEGER NOT NULL DEFAULT 0 CHECK (is_undone IN (0, 1)),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS dismissed_alerts (
            alert_key TEXT PRIMARY KEY,
            snooze_until_month TEXT,
            dismissed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    # 6. Modelos rapidos de lancamento e tags transversais
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS entry_templates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            label TEXT NOT NULL UNIQUE COLLATE NOCASE,
            kind TEXT NOT NULL DEFAULT 'expense' CHECK (kind IN ('income', 'expense')),
            title TEXT NOT NULL,
            category TEXT NOT NULL,
            owner TEXT NOT NULL DEFAULT 'couple' CHECK (owner IN ('p1', 'p2', 'couple')),
            default_amount REAL,
            payment_method TEXT NOT NULL DEFAULT 'normal' CHECK (payment_method IN ('normal', 'card')),
            card_name TEXT NOT NULL DEFAULT '',
            default_paid_by TEXT CHECK (default_paid_by IS NULL OR default_paid_by IN ('p1', 'p2', 'couple')),
            sort_order INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS tags (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE COLLATE NOCASE,
            color_key TEXT NOT NULL DEFAULT 'rose' CHECK (color_key IN ('green', 'rose', 'red', 'amber'))
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS entry_tags (
            entry_id INTEGER NOT NULL REFERENCES entries(id) ON DELETE CASCADE,
            tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
            PRIMARY KEY (entry_id, tag_id)
        )
        """
    )

    conn.execute("CREATE INDEX IF NOT EXISTS idx_entries_recurring_range ON entries (is_recurring, start_month, end_month)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_entries_category_id ON entries (category_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_settlements_month ON settlements (month)")

    # Backfill obrigatorio de entries.category_id para despesas
    rows = conn.execute(
        "SELECT id, category FROM entries WHERE kind = 'expense' AND (category_id IS NULL)"
    ).fetchall()
    for r in rows:
        cat_name = str(r["category"] or "").strip()
        if not cat_name:
            continue
        cat_id = ensure_category(conn, cat_name)
        conn.execute("UPDATE entries SET category_id = ? WHERE id = ?", (cat_id, int(r["id"])))


def _migration_v4(conn: sqlite3.Connection) -> None:
    # Personalizacao total de titulos, rotulos, listas, papel e paleta
    st_cols = _table_columns(conn, "settings")
    if "custom_labels_json" not in st_cols:
        conn.execute("ALTER TABLE settings ADD COLUMN custom_labels_json TEXT NOT NULL DEFAULT '{}'")
    if "custom_lists_json" not in st_cols:
        conn.execute("ALTER TABLE settings ADD COLUMN custom_lists_json TEXT NOT NULL DEFAULT '{}'")
    if "paper_style" not in st_cols:
        conn.execute(
            "ALTER TABLE settings ADD COLUMN paper_style TEXT NOT NULL DEFAULT 'dots' "
            "CHECK (paper_style IN ('dots', 'lined', 'plain'))"
        )
    if "accent_palette" not in st_cols:
        conn.execute(
            "ALTER TABLE settings ADD COLUMN accent_palette TEXT NOT NULL DEFAULT 'cherry' "
            "CHECK (accent_palette IN ('cherry', 'matcha', 'peony', 'warm'))"
        )

    # FOLHA 3: COMPRAS, MERCADO, DESPENSA E MEDIDAS (aisle e group_kind livres p/ personalizacao)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS grocery_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            aisle TEXT NOT NULL DEFAULT 'Mercearia',
            quantity_label TEXT NOT NULL DEFAULT '1 un',
            estimated_price REAL,
            in_cart INTEGER NOT NULL DEFAULT 0 CHECK (in_cart IN (0, 1)),
            added_by TEXT NOT NULL DEFAULT 'couple' CHECK (added_by IN ('p1', 'p2', 'couple')),
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS grocery_price_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            item_name_norm TEXT NOT NULL,
            display_name TEXT NOT NULL,
            last_price REAL NOT NULL CHECK (last_price > 0),
            store_name TEXT NOT NULL DEFAULT '',
            recorded_date TEXT NOT NULL,
            UNIQUE (item_name_norm)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS shopping_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            group_kind TEXT NOT NULL DEFAULT 'Casa',
            owner TEXT NOT NULL DEFAULT 'couple' CHECK (owner IN ('p1', 'p2', 'couple')),
            urgency TEXT NOT NULL DEFAULT 'soon'
                CHECK (urgency IN ('now', 'soon', 'whenever', 'cooling')),
            estimated_price REAL,
            size_or_spec TEXT NOT NULL DEFAULT '',
            store_or_ref TEXT NOT NULL DEFAULT '',
            wait_until_date TEXT,
            status TEXT NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'bought', 'abandoned')),
            linked_entry_id INTEGER REFERENCES entries(id) ON DELETE SET NULL,
            linked_goal_id INTEGER REFERENCES goals(id) ON DELETE SET NULL,
            linked_date_id INTEGER,
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            bought_at TEXT
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS pantry_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE COLLATE NOCASE,
            aisle TEXT NOT NULL DEFAULT 'Mercearia',
            stock_level TEXT NOT NULL DEFAULT 'ok' CHECK (stock_level IN ('ok', 'low', 'out')),
            min_note TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS home_measurements (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            scope TEXT NOT NULL DEFAULT 'home' CHECK (scope IN ('home', 'p1', 'p2')),
            label TEXT NOT NULL,
            value_text TEXT NOT NULL,
            notes TEXT NOT NULL DEFAULT '',
            sort_order INTEGER NOT NULL DEFAULT 0
        )
        """
    )

    # FOLHA 4: CASA (TAREFAS, CONSERTOS, PREVENTIVAS, PRESTADORES, BENS E COFRE)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS house_tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            room TEXT NOT NULL DEFAULT 'Geral',
            frequency TEXT NOT NULL DEFAULT 'weekly'
                CHECK (frequency IN ('once', 'daily', 'twice_week', 'weekly', 'biweekly', 'monthly')),
            assign_mode TEXT NOT NULL DEFAULT 'rotate'
                CHECK (assign_mode IN ('p1', 'p2', 'rotate', 'anyone', 'together')),
            current_assignee TEXT NOT NULL DEFAULT 'p1' CHECK (current_assignee IN ('p1', 'p2', 'couple')),
            effort_minutes INTEGER NOT NULL DEFAULT 15 CHECK (effort_minutes BETWEEN 1 AND 480),
            next_due_date TEXT,
            last_done_date TEXT,
            last_done_by TEXT CHECK (last_done_by IS NULL OR last_done_by IN ('p1', 'p2', 'couple')),
            is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS house_task_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id INTEGER NOT NULL REFERENCES house_tasks(id) ON DELETE CASCADE,
            done_by TEXT NOT NULL CHECK (done_by IN ('p1', 'p2', 'couple')),
            done_date TEXT NOT NULL,
            effort_minutes INTEGER NOT NULL DEFAULT 15,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS house_checklists (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL UNIQUE COLLATE NOCASE,
            description TEXT NOT NULL DEFAULT '',
            items_json TEXT NOT NULL DEFAULT '[]',
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS service_providers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            specialty TEXT NOT NULL,
            phone TEXT NOT NULL DEFAULT '',
            last_price REAL,
            rating TEXT NOT NULL DEFAULT 'recommended' CHECK (rating IN ('favorite', 'recommended', 'avoid')),
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS house_repairs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            room TEXT NOT NULL DEFAULT 'Geral',
            urgency TEXT NOT NULL DEFAULT 'month' CHECK (urgency IN ('urgent', 'month', 'later')),
            status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'quoting', 'scheduled', 'done')),
            estimated_cost REAL,
            actual_cost REAL,
            scheduled_date TEXT,
            provider_id INTEGER REFERENCES service_providers(id) ON DELETE SET NULL,
            linked_entry_id INTEGER REFERENCES entries(id) ON DELETE SET NULL,
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            resolved_at TEXT
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS maintenance_plans (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            room TEXT NOT NULL DEFAULT 'Geral',
            interval_months INTEGER NOT NULL DEFAULT 6 CHECK (interval_months BETWEEN 1 AND 60),
            last_done_date TEXT,
            next_due_date TEXT,
            estimated_cost REAL,
            provider_id INTEGER REFERENCES service_providers(id) ON DELETE SET NULL,
            notes TEXT NOT NULL DEFAULT '',
            is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1))
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS home_assets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            room TEXT NOT NULL DEFAULT 'Geral',
            brand_model TEXT NOT NULL DEFAULT '',
            voltage TEXT NOT NULL DEFAULT '',
            purchase_date TEXT,
            purchase_price REAL,
            warranty_until TEXT,
            serial_or_notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS home_vault (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            section TEXT NOT NULL DEFAULT 'house'
                CHECK (section IN ('house', 'contracts', 'utilities', 'health', 'pets', 'emergency')),
            title TEXT NOT NULL,
            value_text TEXT NOT NULL DEFAULT '',
            expires_on TEXT,
            is_sensitive INTEGER NOT NULL DEFAULT 0 CHECK (is_sensitive IN (0, 1)),
            notes TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    conn.execute("CREATE INDEX IF NOT EXISTS idx_grocery_cart ON grocery_items (in_cart, aisle)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_shopping_status ON shopping_items (status, urgency)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_tasks_due ON house_tasks (is_active, next_due_date)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_task_logs_date ON house_task_logs (done_date)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_repairs_status ON house_repairs (status, urgency)")


def _migration_v5(conn: sqlite3.Connection) -> None:
    # FOLHA 5: PLANOS, PASSEIOS, VIAGENS, COZINHA E CULTURA
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS date_ideas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            cost_tier TEXT NOT NULL DEFAULT 'low' CHECK (cost_tier IN ('free', 'low', 'medium', 'special')),
            weather TEXT NOT NULL DEFAULT 'any' CHECK (weather IN ('any', 'sun', 'rain', 'home')),
            duration TEXT NOT NULL DEFAULT 'half_day' CHECK (duration IN ('quick', 'half_day', 'full_day', 'weekend')),
            neighborhood TEXT NOT NULL DEFAULT '',
            estimated_cost REAL,
            status TEXT NOT NULL DEFAULT 'idea' CHECK (status IN ('idea', 'planned', 'done')),
            planned_date TEXT,
            done_date TEXT,
            actual_cost REAL,
            would_repeat INTEGER CHECK (would_repeat IS NULL OR would_repeat IN (0, 1)),
            memory_note TEXT NOT NULL DEFAULT '',
            linked_entry_id INTEGER REFERENCES entries(id) ON DELETE SET NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS trips (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            kind TEXT NOT NULL DEFAULT 'trip' CHECK (kind IN ('trip', 'project')),
            start_date TEXT,
            end_date TEXT,
            budget_total REAL,
            currency_code TEXT NOT NULL DEFAULT 'BRL',
            fx_rate_to_brl REAL NOT NULL DEFAULT 1.0 CHECK (fx_rate_to_brl > 0),
            split_mode TEXT NOT NULL DEFAULT 'equal' CHECK (split_mode IN ('proportional', 'equal', 'custom')),
            custom_p1_pct REAL NOT NULL DEFAULT 50.0,
            tag_name TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'planning' CHECK (status IN ('planning', 'active', 'done')),
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS trip_days (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            trip_id INTEGER NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
            day_order INTEGER NOT NULL DEFAULT 1,
            day_date TEXT,
            title TEXT NOT NULL,
            details TEXT NOT NULL DEFAULT ''
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS trip_packing (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            trip_id INTEGER NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
            item_text TEXT NOT NULL,
            owner TEXT NOT NULL DEFAULT 'couple' CHECK (owner IN ('p1', 'p2', 'couple')),
            is_packed INTEGER NOT NULL DEFAULT 0 CHECK (is_packed IN (0, 1))
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS recipes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL UNIQUE COLLATE NOCASE,
            meal_kind TEXT NOT NULL DEFAULT 'dinner' CHECK (meal_kind IN ('breakfast', 'lunch', 'dinner', 'snack', 'dessert')),
            prep_minutes INTEGER NOT NULL DEFAULT 30,
            ingredients_json TEXT NOT NULL DEFAULT '[]',
            instructions TEXT NOT NULL DEFAULT '',
            is_favorite INTEGER NOT NULL DEFAULT 0 CHECK (is_favorite IN (0, 1)),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS weekly_menu (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            week_start_date TEXT NOT NULL,
            weekday_num INTEGER NOT NULL CHECK (weekday_num BETWEEN 0 AND 6),
            meal_slot TEXT NOT NULL CHECK (meal_slot IN ('lunch', 'dinner')),
            recipe_id INTEGER REFERENCES recipes(id) ON DELETE SET NULL,
            custom_meal TEXT NOT NULL DEFAULT '',
            UNIQUE (week_start_date, weekday_num, meal_slot)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS media_shelf (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            kind TEXT NOT NULL DEFAULT 'Filme',
            title TEXT NOT NULL,
            suggested_by TEXT NOT NULL DEFAULT 'couple' CHECK (suggested_by IN ('p1', 'p2', 'couple')),
            status TEXT NOT NULL DEFAULT 'want' CHECK (status IN ('want', 'doing', 'done')),
            rating_note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    # FOLHA 6: AGENDA UNIFICADA, DATAS IMPORTANTES, LEMBRETES, COMBINADOS E MARCOS
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS agenda_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            event_date TEXT NOT NULL,
            event_time TEXT NOT NULL DEFAULT '',
            owner TEXT NOT NULL DEFAULT 'couple' CHECK (owner IN ('p1', 'p2', 'couple')),
            category TEXT NOT NULL DEFAULT 'personal',
            location TEXT NOT NULL DEFAULT '',
            linked_trip_id INTEGER REFERENCES trips(id) ON DELETE SET NULL,
            linked_date_idea_id INTEGER REFERENCES date_ideas(id) ON DELETE SET NULL,
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS important_dates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            date_mmdd TEXT NOT NULL,
            origin_year INTEGER,
            kind TEXT NOT NULL DEFAULT 'birthday'
                CHECK (kind IN ('anniversary', 'birthday', 'document', 'contract', 'health', 'other')),
            owner TEXT NOT NULL DEFAULT 'couple' CHECK (owner IN ('p1', 'p2', 'couple')),
            remind_days_before INTEGER NOT NULL DEFAULT 15 CHECK (remind_days_before BETWEEN 0 AND 180),
            is_annual INTEGER NOT NULL DEFAULT 1 CHECK (is_annual IN (0, 1)),
            exact_year INTEGER,
            gift_budget REAL,
            notes TEXT NOT NULL DEFAULT ''
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS couple_reminders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            text TEXT NOT NULL,
            owner TEXT NOT NULL DEFAULT 'couple' CHECK (owner IN ('p1', 'p2', 'couple')),
            due_date TEXT,
            is_pinned INTEGER NOT NULL DEFAULT 0 CHECK (is_pinned IN (0, 1)),
            is_done INTEGER NOT NULL DEFAULT 0 CHECK (is_done IN (0, 1)),
            priority TEXT NOT NULL DEFAULT 'normal' CHECK (priority IN ('normal', 'high')),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            done_at TEXT
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS couple_agreements (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            kind TEXT NOT NULL DEFAULT 'agreement' CHECK (kind IN ('agreement', 'year_dream', 'bucket_list')),
            title TEXT NOT NULL,
            details TEXT NOT NULL DEFAULT '',
            target_year INTEGER,
            is_done INTEGER NOT NULL DEFAULT 0 CHECK (is_done IN (0, 1)),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS couple_milestones (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            month TEXT NOT NULL,
            title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            kind TEXT NOT NULL DEFAULT 'manual'
                CHECK (kind IN ('manual', 'auto', 'goal_reached', 'debt_paid', 'life_event')),
            metric_value REAL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    conn.execute("CREATE INDEX IF NOT EXISTS idx_agenda_events_date ON agenda_events (event_date)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_reminders_active ON couple_reminders (is_done, is_pinned, due_date)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_date_ideas_status ON date_ideas (status, cost_tier, weather)")


def _migration_v6(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS credit_cards (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE COLLATE NOCASE,
            owner TEXT NOT NULL DEFAULT 'couple' CHECK (owner IN ('p1', 'p2', 'couple')),
            closing_day INTEGER NOT NULL DEFAULT 15 CHECK (closing_day BETWEEN 1 AND 31),
            due_day INTEGER NOT NULL DEFAULT 22 CHECK (due_day BETWEEN 1 AND 31),
            credit_limit REAL NOT NULL DEFAULT 0.0 CHECK (credit_limit >= 0),
            color_key TEXT NOT NULL DEFAULT 'rose' CHECK (color_key IN ('green', 'rose', 'red')),
            is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS card_statements (
            card_id INTEGER NOT NULL REFERENCES credit_cards(id) ON DELETE CASCADE,
            month TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'closed', 'paid', 'partial')),
            paid_amount REAL NOT NULL DEFAULT 0.0,
            paid_at TEXT,
            PRIMARY KEY (card_id, month)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS seasonal_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            kind TEXT NOT NULL DEFAULT 'expense' CHECK (kind IN ('income', 'expense')),
            title TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT 'Outros',
            owner TEXT NOT NULL DEFAULT 'couple' CHECK (owner IN ('p1', 'p2', 'couple')),
            annual_amount REAL NOT NULL CHECK (annual_amount > 0),
            due_month_num INTEGER NOT NULL CHECK (due_month_num BETWEEN 1 AND 12),
            auto_provision INTEGER NOT NULL DEFAULT 1 CHECK (auto_provision IN (0, 1)),
            is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
            notes TEXT NOT NULL DEFAULT ''
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS import_batches (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_type TEXT NOT NULL CHECK (source_type IN ('ofx', 'csv', 'pdf')),
            filename TEXT NOT NULL,
            target_label TEXT NOT NULL DEFAULT '',
            item_count INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS import_rules (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            pattern TEXT NOT NULL,
            match_type TEXT NOT NULL DEFAULT 'contains' CHECK (match_type IN ('contains', 'startswith', 'regex')),
            category TEXT NOT NULL,
            owner TEXT NOT NULL DEFAULT 'couple' CHECK (owner IN ('p1', 'p2', 'couple')),
            payment_method TEXT NOT NULL DEFAULT 'normal' CHECK (payment_method IN ('normal', 'card')),
            card_id INTEGER REFERENCES credit_cards(id) ON DELETE SET NULL,
            default_paid_by TEXT CHECK (default_paid_by IS NULL OR default_paid_by IN ('p1', 'p2', 'couple')),
            priority INTEGER NOT NULL DEFAULT 10,
            hits_count INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS accounts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE COLLATE NOCASE,
            account_type TEXT NOT NULL DEFAULT 'checking'
                CHECK (account_type IN ('checking', 'joint', 'savings', 'cash', 'broker')),
            owner TEXT NOT NULL DEFAULT 'couple' CHECK (owner IN ('p1', 'p2', 'couple')),
            initial_balance REAL NOT NULL DEFAULT 0.0,
            initial_date TEXT NOT NULL,
            reconciled_balance REAL,
            reconciled_date TEXT,
            is_liquid INTEGER NOT NULL DEFAULT 1 CHECK (is_liquid IN (0, 1)),
            include_in_net_worth INTEGER NOT NULL DEFAULT 1 CHECK (include_in_net_worth IN (0, 1)),
            is_archived INTEGER NOT NULL DEFAULT 0 CHECK (is_archived IN (0, 1))
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS transfers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            from_account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE RESTRICT,
            to_account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE RESTRICT,
            amount REAL NOT NULL CHECK (amount > 0),
            transfer_date TEXT NOT NULL,
            month TEXT NOT NULL,
            note TEXT NOT NULL DEFAULT '',
            related_settlement_id INTEGER REFERENCES settlements(id) ON DELETE SET NULL,
            related_goal_id INTEGER REFERENCES goals(id) ON DELETE SET NULL,
            CHECK (from_account_id != to_account_id)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS debts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            owner TEXT NOT NULL DEFAULT 'couple' CHECK (owner IN ('p1', 'p2', 'couple')),
            system TEXT NOT NULL DEFAULT 'price' CHECK (system IN ('price', 'sac', 'fixed')),
            principal_initial REAL NOT NULL CHECK (principal_initial > 0),
            current_balance REAL NOT NULL CHECK (current_balance >= 0),
            annual_rate_pct REAL NOT NULL DEFAULT 0.0 CHECK (annual_rate_pct >= 0),
            remaining_months INTEGER NOT NULL DEFAULT 12 CHECK (remaining_months >= 0),
            linked_entry_id INTEGER REFERENCES entries(id) ON DELETE SET NULL,
            notes TEXT NOT NULL DEFAULT ''
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS debt_amortizations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            debt_id INTEGER NOT NULL REFERENCES debts(id) ON DELETE CASCADE,
            month TEXT NOT NULL,
            extra_amount REAL NOT NULL CHECK (extra_amount > 0),
            mode TEXT NOT NULL DEFAULT 'term' CHECK (mode IN ('term', 'installment')),
            interest_saved REAL NOT NULL DEFAULT 0.0,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS investments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE COLLATE NOCASE,
            asset_class TEXT NOT NULL DEFAULT 'fixed_income'
                CHECK (asset_class IN ('liquidity', 'fixed_income', 'stocks', 'fiis', 'pension', 'other')),
            owner TEXT NOT NULL DEFAULT 'couple' CHECK (owner IN ('p1', 'p2', 'couple')),
            target_alloc_pct REAL NOT NULL DEFAULT 0.0 CHECK (target_alloc_pct >= 0 AND target_alloc_pct <= 100),
            linked_goal_id INTEGER REFERENCES goals(id) ON DELETE SET NULL,
            rate_label TEXT NOT NULL DEFAULT '',
            notes TEXT NOT NULL DEFAULT '',
            is_archived INTEGER NOT NULL DEFAULT 0 CHECK (is_archived IN (0, 1))
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS investment_snapshots (
            investment_id INTEGER NOT NULL REFERENCES investments(id) ON DELETE CASCADE,
            month TEXT NOT NULL,
            balance REAL NOT NULL CHECK (balance >= 0),
            net_contribution REAL NOT NULL DEFAULT 0.0,
            PRIMARY KEY (investment_id, month)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS category_rollovers (
            category_id INTEGER NOT NULL REFERENCES categories(id) ON DELETE CASCADE,
            month TEXT NOT NULL,
            carried_amount REAL NOT NULL DEFAULT 0.0,
            PRIMARY KEY (category_id, month)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS attachments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            entity_type TEXT NOT NULL CHECK (entity_type IN ('entry', 'repair', 'asset', 'trip', 'vault', 'date_idea')),
            entity_id INTEGER NOT NULL,
            month TEXT,
            original_name TEXT NOT NULL,
            stored_name TEXT NOT NULL UNIQUE,
            mime_type TEXT NOT NULL,
            size_bytes INTEGER NOT NULL,
            warranty_until TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    e_cols = _table_columns(conn, "entries")
    if "card_id" not in e_cols:
        conn.execute("ALTER TABLE entries ADD COLUMN card_id INTEGER REFERENCES credit_cards(id) ON DELETE SET NULL")
    if "account_id" not in e_cols:
        conn.execute("ALTER TABLE entries ADD COLUMN account_id INTEGER REFERENCES accounts(id) ON DELETE SET NULL")
    if "import_hash" not in e_cols:
        conn.execute("ALTER TABLE entries ADD COLUMN import_hash TEXT")
    if "import_batch_id" not in e_cols:
        conn.execute("ALTER TABLE entries ADD COLUMN import_batch_id INTEGER REFERENCES import_batches(id) ON DELETE SET NULL")

    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_entries_import_hash ON entries (import_hash) WHERE import_hash IS NOT NULL"
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_entries_card_id ON entries (card_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_attachments_entity ON attachments (entity_type, entity_id)")

    # Backfill credit_cards a partir de entries.card_name
    card_rows = conn.execute(
        "SELECT DISTINCT card_name FROM entries WHERE payment_method = 'card' AND TRIM(card_name) != ''"
    ).fetchall()
    for cr in card_rows:
        cname = str(cr["card_name"]).strip()
        if not cname:
            continue
        conn.execute(
            "INSERT OR IGNORE INTO credit_cards (name, owner, closing_day, due_day, credit_limit, color_key) VALUES (?, 'couple', 15, 22, 0.0, 'rose')",
            (cname,),
        )
        found = conn.execute(
            "SELECT id FROM credit_cards WHERE LOWER(name) = LOWER(?)",
            (cname,),
        ).fetchone()
        if found:
            conn.execute(
                "UPDATE entries SET card_id = ? WHERE payment_method = 'card' AND LOWER(TRIM(card_name)) = LOWER(?)",
                (int(found["id"]), cname),
            )


MIGRATIONS = [
    (1, _migration_v1),
    (2, _migration_v2),
    (3, _migration_v3),
    (4, _migration_v4),
    (5, _migration_v5),
    (6, _migration_v6),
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
