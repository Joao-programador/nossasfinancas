from __future__ import annotations

import sqlite3
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from core.config import MONTH_NAMES, MONTH_NAMES_SHORT
from repositories.connection import db_session
from services.formatting import money_decimal

VALID_KINDS = ("income", "expense")
VALID_OWNERS = ("p1", "p2", "couple")


def _clamp_month_num(value: int) -> int:
    return max(1, min(12, int(value)))


def _hydrate_event(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    item["auto_provision"] = bool(item["auto_provision"])
    item["is_active"] = bool(item["is_active"])
    month_num = _clamp_month_num(int(item["due_month_num"]))
    item["due_month_num"] = month_num
    item["due_month_name"] = MONTH_NAMES[month_num]
    item["due_month_short"] = MONTH_NAMES_SHORT[month_num]
    annual = money_decimal(item["annual_amount"])
    item["annual_amount"] = float(annual)
    monthly = (annual / Decimal("12")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    item["monthly_provision"] = float(monthly) if item["kind"] == "expense" else 0.0
    return item


def list_seasonal_events(
    conn: sqlite3.Connection,
    *,
    active_only: bool = False,
    kind: str | None = None,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if active_only:
        clauses.append("is_active = 1")
    if kind in VALID_KINDS:
        clauses.append("kind = ?")
        params.append(kind)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = conn.execute(
        f"SELECT * FROM seasonal_events {where} ORDER BY due_month_num ASC, kind ASC, title COLLATE NOCASE ASC",
        params,
    ).fetchall()
    return [_hydrate_event(r) for r in rows]


def get_seasonal_event(conn: sqlite3.Connection, event_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM seasonal_events WHERE id = ?", (int(event_id),)).fetchone()
    if not row:
        return None
    return _hydrate_event(row)


def create_seasonal_event(
    *,
    kind: str,
    title: str,
    category: str = "Outros",
    owner: str = "couple",
    annual_amount: float | Decimal,
    due_month_num: int,
    auto_provision: bool = True,
    is_active: bool = True,
    notes: str = "",
) -> int:
    clean_kind = kind if kind in VALID_KINDS else "expense"
    clean_title = title.strip()[:80]
    clean_category = (category or "Outros").strip()[:40]
    clean_owner = owner if owner in VALID_OWNERS else "couple"
    clean_amount = float(money_decimal(annual_amount))
    clean_month = _clamp_month_num(due_month_num)
    clean_notes = (notes or "").strip()[:240]
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO seasonal_events (
                kind, title, category, owner, annual_amount,
                due_month_num, auto_provision, is_active, notes
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                clean_kind,
                clean_title,
                clean_category,
                clean_owner,
                clean_amount,
                clean_month,
                1 if auto_provision else 0,
                1 if is_active else 0,
                clean_notes,
            ),
        )
        return int(cur.lastrowid)


def update_seasonal_event(
    event_id: int,
    *,
    kind: str,
    title: str,
    category: str = "Outros",
    owner: str = "couple",
    annual_amount: float | Decimal,
    due_month_num: int,
    auto_provision: bool = True,
    is_active: bool = True,
    notes: str = "",
) -> bool:
    clean_kind = kind if kind in VALID_KINDS else "expense"
    clean_title = title.strip()[:80]
    clean_category = (category or "Outros").strip()[:40]
    clean_owner = owner if owner in VALID_OWNERS else "couple"
    clean_amount = float(money_decimal(annual_amount))
    clean_month = _clamp_month_num(due_month_num)
    clean_notes = (notes or "").strip()[:240]
    with db_session() as conn:
        cur = conn.execute(
            """
            UPDATE seasonal_events
            SET kind = ?, title = ?, category = ?, owner = ?, annual_amount = ?,
                due_month_num = ?, auto_provision = ?, is_active = ?, notes = ?
            WHERE id = ?
            """,
            (
                clean_kind,
                clean_title,
                clean_category,
                clean_owner,
                clean_amount,
                clean_month,
                1 if auto_provision else 0,
                1 if is_active else 0,
                clean_notes,
                int(event_id),
            ),
        )
        return cur.rowcount > 0


def delete_seasonal_event(event_id: int) -> bool:
    with db_session() as conn:
        cur = conn.execute("DELETE FROM seasonal_events WHERE id = ?", (int(event_id),))
        return cur.rowcount > 0


def compute_seasonal_summary(conn: sqlite3.Connection) -> dict[str, Any]:
    all_events = list_seasonal_events(conn, active_only=False)
    expense_events = [ev for ev in all_events if ev["kind"] == "expense" and ev["is_active"]]
    income_events = [ev for ev in all_events if ev["kind"] == "income" and ev["is_active"]]

    monthly_provision_dec = Decimal("0.00")
    total_annual_expense_dec = Decimal("0.00")
    for ev in expense_events:
        annual_dec = money_decimal(ev["annual_amount"])
        total_annual_expense_dec += annual_dec
        if ev["auto_provision"]:
            monthly_part = (annual_dec / Decimal("12")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            monthly_provision_dec += monthly_part

    total_annual_income_dec = sum(
        (money_decimal(ev["annual_amount"]) for ev in income_events),
        Decimal("0.00"),
    )

    return {
        "events": all_events,
        "expense_events": expense_events,
        "income_events": income_events,
        "total_monthly_provision": float(monthly_provision_dec),
        "total_annual_expenses": float(total_annual_expense_dec),
        "total_annual_income": float(total_annual_income_dec),
        "net_annual_seasonal": float(total_annual_income_dec - total_annual_expense_dec),
    }
