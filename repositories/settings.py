from __future__ import annotations

import sqlite3
from typing import Any

from repositories.connection import db_session


_SETTINGS_V3_DEFAULTS: dict[str, Any] = {
    "goals_target_pct": 0.0,
    "free_notes": "",
    "couple_income_policy": "separate",
    "default_home_tab": "today",
    "enabled_modules_json": (
        '{"today":true,"financas":true,"compras":true,"casa":true,'
        '"planos":true,"agenda":true,"cozinha":true,"pets":false,"patrimonio":true}'
    ),
    "p1_weekly_hours": 40.0,
    "p2_weekly_hours": 40.0,
    "emergency_target_months": 6,
    "cash_safety_floor": 0.0,
    "fun_money_pct": 0.0,
    "pin_hash": "",
    "pin_salt": "",
    "pin_timeout_min": 0,
    "last_auto_backup_date": "",
}


def get_settings(conn: sqlite3.Connection) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM settings WHERE id = 1").fetchone()
    if not row:
        return {
            "partner1_name": "Você",
            "partner2_name": "Namorada",
            "split_mode": "proportional",
            "custom_p1_pct": 50.0,
            **_SETTINGS_V3_DEFAULTS,
        }
    data = dict(row)
    for key, default_val in _SETTINGS_V3_DEFAULTS.items():
        if data.get(key) is None:
            data[key] = default_val
        else:
            data.setdefault(key, default_val)
    return data


def get_month_split_override(conn: sqlite3.Connection, month: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM month_settings WHERE month = ?", (month,)).fetchone()
    return dict(row) if row else None


def get_all_month_split_overrides(conn: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    rows = conn.execute("SELECT * FROM month_settings").fetchall()
    return {r["month"]: dict(r) for r in rows}


def get_effective_split(conn: sqlite3.Connection, month: str, settings: dict[str, Any] | None = None) -> dict[str, Any]:
    base = settings or get_settings(conn)
    override = get_month_split_override(conn, month)
    if override:
        return {
            "split_mode": override["split_mode"],
            "custom_p1_pct": float(override["custom_p1_pct"]),
            "is_month_override": True,
        }
    return {
        "split_mode": base["split_mode"],
        "custom_p1_pct": float(base["custom_p1_pct"]),
        "is_month_override": False,
    }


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


def set_month_split_override(month: str, split_mode: str, custom_p1_pct: float) -> None:
    with db_session() as conn:
        conn.execute(
            """
            INSERT INTO month_settings (month, split_mode, custom_p1_pct, updated_at)
            VALUES (?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(month) DO UPDATE
            SET split_mode = excluded.split_mode,
                custom_p1_pct = excluded.custom_p1_pct,
                updated_at = CURRENT_TIMESTAMP
            """,
            (month, split_mode, round(float(custom_p1_pct), 1)),
        )


def clear_month_split_override(month: str) -> bool:
    with db_session() as conn:
        cur = conn.execute("DELETE FROM month_settings WHERE month = ?", (month,))
        return cur.rowcount > 0
