from __future__ import annotations

import sqlite3
from typing import Any

from repositories.connection import db_session


class GoalMonthLockedError(Exception):
    """Lançada ao tentar alterar o aporte de um mês já marcado como guardado."""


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
            g.is_emergency_fund,
            g.priority,
            gm.planned_amount AS month_override,
            COALESCE(gm.is_contributed, 0) AS is_contributed,
            COALESCE(
                (
                    SELECT SUM(COALESCE(gm2.planned_amount, g.monthly_planned))
                    FROM goal_months gm2
                    WHERE gm2.goal_id = g.id AND gm2.is_contributed = 1 AND gm2.month <= ?
                ),
                0.0
            ) AS contributed_total
        FROM goals g
        LEFT JOIN goal_months gm
            ON gm.goal_id = g.id AND gm.month = ?
        ORDER BY g.id ASC
        """,
        (month, month),
    ).fetchall()

    goals: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        item["is_contributed"] = bool(item["is_contributed"])
        item["is_emergency_fund"] = bool(item.get("is_emergency_fund"))
        item["priority"] = int(item.get("priority") or 0)
        item["has_month_override"] = item["month_override"] is not None
        item["monthly_this_month"] = round(
            float(item["month_override"]) if item["month_override"] is not None else float(item["monthly_planned"]),
            2,
        )
        item["current_saved"] = round(float(item["saved_amount"]) + float(item["contributed_total"]), 2)
        goals.append(item)
    return goals


def fetch_all_goals_raw(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT * FROM goals ORDER BY id ASC").fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        item["is_emergency_fund"] = bool(item.get("is_emergency_fund"))
        item["priority"] = int(item.get("priority") or 0)
        out.append(item)
    return out


def fetch_goal_months_in_range(
    conn: sqlite3.Connection,
    start_month: str,
    end_month: str,
) -> dict[tuple[int, str], dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT goal_id, month, planned_amount, is_contributed
        FROM goal_months
        WHERE month >= ? AND month <= ?
        """,
        (start_month, end_month),
    ).fetchall()
    out: dict[tuple[int, str], dict[str, Any]] = {}
    for r in rows:
        item = dict(r)
        item["is_contributed"] = bool(item["is_contributed"])
        out[(int(item["goal_id"]), str(item["month"]))] = item
    return out


def fetch_goal(conn: sqlite3.Connection, goal_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM goals WHERE id = ?", (goal_id,)).fetchone()
    if not row:
        return None
    item = dict(row)
    item["is_emergency_fund"] = bool(item.get("is_emergency_fund"))
    item["priority"] = int(item.get("priority") or 0)
    return item


def create_goal(
    *,
    title: str,
    target_amount: float,
    saved_amount: float,
    monthly_planned: float,
    owner: str,
    due_month: str | None,
    notes: str,
    is_emergency_fund: bool = False,
    priority: int = 0,
) -> int:
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO goals (
                title, target_amount, saved_amount, monthly_planned,
                owner, due_month, notes, is_emergency_fund, priority
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                title,
                round(target_amount, 2),
                round(saved_amount, 2),
                round(monthly_planned, 2),
                owner,
                due_month or None,
                notes,
                1 if is_emergency_fund else 0,
                int(priority),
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
    is_emergency_fund: bool = False,
    priority: int = 0,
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
                notes = ?,
                is_emergency_fund = ?,
                priority = ?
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
                1 if is_emergency_fund else 0,
                int(priority),
                goal_id,
            ),
        )
        return cur.rowcount > 0


def set_goal_month_amount(goal_id: int, month: str, amount: float) -> bool:
    with db_session() as conn:
        exists = conn.execute("SELECT 1 FROM goals WHERE id = ?", (goal_id,)).fetchone()
        if not exists:
            return False
        existing_gm = conn.execute(
            "SELECT is_contributed FROM goal_months WHERE goal_id = ? AND month = ?",
            (goal_id, month),
        ).fetchone()
        if existing_gm and existing_gm["is_contributed"]:
            raise GoalMonthLockedError(
                "Este mês já está marcado como guardado. Desmarque antes de alterar o valor."
            )
        conn.execute(
            """
            INSERT INTO goal_months (goal_id, month, planned_amount, is_contributed)
            VALUES (?, ?, ?, 0)
            ON CONFLICT(goal_id, month) DO UPDATE SET planned_amount = excluded.planned_amount
            """,
            (goal_id, month, round(amount, 2)),
        )
        return True


def clear_goal_month_override(goal_id: int, month: str) -> bool:
    with db_session() as conn:
        existing_gm = conn.execute(
            "SELECT is_contributed FROM goal_months WHERE goal_id = ? AND month = ?",
            (goal_id, month),
        ).fetchone()
        if not existing_gm:
            return False
        if existing_gm["is_contributed"]:
            raise GoalMonthLockedError(
                "Este mês já está marcado como guardado. Desmarque antes de restaurar o valor padrão."
            )
        conn.execute(
            "DELETE FROM goal_months WHERE goal_id = ? AND month = ? AND is_contributed = 0",
            (goal_id, month),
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
