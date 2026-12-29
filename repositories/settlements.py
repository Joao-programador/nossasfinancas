from __future__ import annotations

import sqlite3
from datetime import date
from typing import Any

from repositories.connection import db_session
from services.formatting import MONTH_RE, money_decimal

VALID_PARTNERS = ("p1", "p2")


def _hydrate_settlement(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    item["amount"] = float(money_decimal(item.get("amount")))
    item["note"] = item.get("note") or ""
    return item


def create_settlement(
    month: str,
    from_partner: str,
    to_partner: str,
    amount: float,
    settled_date: str,
    note: str = "",
) -> int:
    clean_month = (month or "").strip()
    if not MONTH_RE.match(clean_month):
        raise ValueError("Mês inválido para registro de acerto.")
    if from_partner not in VALID_PARTNERS or to_partner not in VALID_PARTNERS:
        raise ValueError("Parceiros inválidos para acerto.")
    if from_partner == to_partner:
        raise ValueError("Quem paga e quem recebe devem ser pessoas diferentes.")
    amt_dec = money_decimal(amount)
    if amt_dec <= 0:
        raise ValueError("O valor do acerto deve ser maior que zero.")
    clean_date = (settled_date or "").strip() or date.today().isoformat()
    date.fromisoformat(clean_date)
    clean_note = (note or "").strip()[:160]

    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO settlements (month, from_partner, to_partner, amount, settled_date, note)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (clean_month, from_partner, to_partner, float(amt_dec), clean_date, clean_note),
        )
        return int(cur.lastrowid)


def fetch_settlement(settlement_id: int) -> dict[str, Any] | None:
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM settlements WHERE id = ?",
            (int(settlement_id),),
        ).fetchone()
    return _hydrate_settlement(row) if row else None


def delete_settlement(settlement_id: int) -> bool:
    with db_session() as conn:
        cur = conn.execute(
            "DELETE FROM settlements WHERE id = ?",
            (int(settlement_id),),
        )
        return cur.rowcount > 0


def fetch_settlements_for_month(conn: sqlite3.Connection, month: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT * FROM settlements
        WHERE month = ?
        ORDER BY settled_date DESC, id DESC
        """,
        (month,),
    ).fetchall()
    return [_hydrate_settlement(r) for r in rows]


def fetch_settlements_before_month(conn: sqlite3.Connection, month: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT * FROM settlements
        WHERE month < ?
        ORDER BY month ASC, settled_date ASC, id ASC
        """,
        (month,),
    ).fetchall()
    return [_hydrate_settlement(r) for r in rows]


def fetch_all_settlements(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM settlements ORDER BY month DESC, settled_date DESC, id DESC"
    ).fetchall()
    return [_hydrate_settlement(r) for r in rows]
