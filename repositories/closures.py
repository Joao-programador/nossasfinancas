from __future__ import annotations

import json
import sqlite3
from typing import Any

from repositories.connection import db_session
from services.formatting import MONTH_RE, money_decimal

VALID_MOODS = ("light", "balanced", "tight", "stressed")


def _hydrate_closure(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if not row:
        return None
    item = dict(row)
    item["is_locked"] = bool(item.get("is_locked"))
    item["total_income"] = float(money_decimal(item.get("total_income")))
    item["total_expenses"] = float(money_decimal(item.get("total_expenses")))
    item["total_goals"] = float(money_decimal(item.get("total_goals")))
    item["free_balance"] = float(money_decimal(item.get("free_balance")))
    item["focus_next_month"] = item.get("focus_next_month") or ""
    item["reflection_note"] = item.get("reflection_note") or ""
    item["approved_treat"] = item.get("approved_treat") or ""
    raw_snap = item.get("snapshot_json") or "{}"
    try:
        parsed = json.loads(raw_snap)
        item["snapshot"] = parsed if isinstance(parsed, dict) else {}
    except (TypeError, ValueError):
        item["snapshot"] = {}
    return item


def _clean_mood(value: str | None) -> str | None:
    if value in VALID_MOODS:
        return value
    return None


def close_month(
    month: str,
    *,
    mood_p1: str | None = None,
    mood_p2: str | None = None,
    focus_next_month: str = "",
    reflection_note: str = "",
    approved_treat: str = "",
    total_income: float = 0.0,
    total_expenses: float = 0.0,
    total_goals: float = 0.0,
    free_balance: float = 0.0,
    snapshot_dict: dict[str, Any] | None = None,
) -> None:
    clean_month = (month or "").strip()
    if not MONTH_RE.match(clean_month):
        raise ValueError("Mês inválido para fechamento.")
    snap_json = json.dumps(snapshot_dict or {}, ensure_ascii=False)
    with db_session() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO month_closures (
                month, closed_at, mood_p1, mood_p2,
                focus_next_month, reflection_note, approved_treat,
                total_income, total_expenses, total_goals, free_balance,
                snapshot_json, is_locked
            )
            VALUES (?, CURRENT_TIMESTAMP, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
            """,
            (
                clean_month,
                _clean_mood(mood_p1),
                _clean_mood(mood_p2),
                (focus_next_month or "").strip()[:200],
                (reflection_note or "").strip()[:800],
                (approved_treat or "").strip()[:160],
                float(money_decimal(total_income)),
                float(money_decimal(total_expenses)),
                float(money_decimal(total_goals)),
                float(money_decimal(free_balance)),
                snap_json,
            ),
        )


def reopen_month(month: str) -> bool:
    clean_month = (month or "").strip()
    with db_session() as conn:
        cur = conn.execute(
            "UPDATE month_closures SET is_locked = 0 WHERE month = ?",
            (clean_month,),
        )
        return cur.rowcount > 0


def fetch_closure(conn: sqlite3.Connection, month: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM month_closures WHERE month = ?",
        (month,),
    ).fetchone()
    return _hydrate_closure(row)


def fetch_all_closures(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM month_closures ORDER BY month DESC"
    ).fetchall()
    return [item for r in rows if (item := _hydrate_closure(r)) is not None]
