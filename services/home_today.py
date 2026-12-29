from __future__ import annotations

import calendar
import sqlite3
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from core.config import MONTH_NAMES, WEEKDAYS_FULL, WEEKDAYS_SHORT
from core.customization import build_customization_context
from repositories.connection import db_session
from repositories.entries import fetch_entries_for_month
from repositories.goals import fetch_goals_for_month
from repositories.settings import get_effective_split, get_settings, parse_enabled_modules
from repositories.settlements import fetch_settlements_for_month
from services.formatting import (
    format_brl,
    money_decimal,
    owner_label,
)

IMPORTANT_DATE_KIND_LABELS: dict[str, str] = {
    "anniversary": "Aniversário",
    "birthday": "Aniversário",
    "document": "Documento",
    "contract": "Contrato",
    "health": "Saúde",
    "other": "Data especial",
}

WEEK_ITEMS_LIMIT = 8
FRIDGE_ITEMS_LIMIT = 5
TASKS_ITEMS_LIMIT = 5


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def _safe_parse_date(raw: str | None) -> date | None:
    if not raw:
        return None
    text = str(raw).strip()[:10]
    if len(text) != 10:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _weekday_short_br(d: date) -> str:
    # WEEKDAYS_SHORT comeca em Domingo (0), enquanto date.weekday() comeca em Segunda (0)
    return WEEKDAYS_SHORT[(d.weekday() + 1) % 7]


def _relative_day_label(d: date, ref_today: date) -> str:
    diff = (d - ref_today).days
    if diff == 0:
        return "Hoje"
    if diff == 1:
        return "Amanhã"
    return f"{_weekday_short_br(d)} {d.day:02d}/{d.month:02d}"


def _format_date_long_pt(d: date) -> str:
    wd = WEEKDAYS_FULL[d.weekday()]
    mon = MONTH_NAMES[d.month].lower()
    return f"{wd}, {d.day:02d} de {mon} de {d.year}"


def _greeting_for_hour(hour: int) -> str:
    if hour < 12:
        return "Bom dia"
    if hour < 18:
        return "Boa tarde"
    return "Boa noite"


def _compute_split_p1_pct(
    split_mode: str,
    custom_p1_pct: float,
    p1_income: Decimal,
    p2_income: Decimal,
) -> float:
    if split_mode == "equal":
        return 50.0
    if split_mode == "custom":
        return round(max(0.0, min(100.0, float(custom_p1_pct))), 1)
    base = p1_income + p2_income
    if base > Decimal("0.00"):
        return round(float(p1_income / base * Decimal("100")), 1)
    return 50.0


def _split_amount_decimal(total: Decimal, p1_pct: float) -> tuple[Decimal, Decimal]:
    p1_share = (total * Decimal(str(p1_pct)) / Decimal("100")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    p2_share = (total - p1_share).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return p1_share, p2_share


def _important_date_in_window(
    mmdd: str,
    is_annual: bool,
    exact_year: int | None,
    start_d: date,
    end_d: date,
) -> date | None:
    parts = (mmdd or "").strip().split("-")
    if len(parts) != 2:
        return None
    try:
        mon = int(parts[0])
        day = int(parts[1])
    except ValueError:
        return None
    if not (1 <= mon <= 12 and 1 <= day <= 31):
        return None

    candidate_years = [int(exact_year)] if (not is_annual and exact_year) else list({start_d.year, end_d.year})
    for yr in candidate_years:
        max_day = calendar.monthrange(yr, mon)[1]
        cand = date(yr, mon, min(day, max_day))
        if start_d <= cand <= end_d:
            return cand
    return None


def _build_week_items(
    conn: sqlite3.Connection,
    *,
    ref_today: date,
    end_date: date,
    month: str,
    next_month: str,
    settings: dict[str, Any],
    enabled_modules: dict[str, bool],
) -> tuple[list[dict[str, Any]], int]:
    items: list[dict[str, Any]] = []
    start_iso = ref_today.isoformat()
    end_iso = end_date.isoformat()

    if enabled_modules.get("financas", True) and _table_exists(conn, "entries"):
        months_to_check = [month] if next_month == month else [month, next_month]
        for m in months_to_check:
            yr, mo = map(int, m.split("-"))
            for e in fetch_entries_for_month(conn, m):
                if e.get("is_done"):
                    continue
                d_day = int(e["display_day"])
                d = date(yr, mo, min(d_day, calendar.monthrange(yr, mo)[1]))
                if not (ref_today <= d <= end_date):
                    continue
                is_inc = e.get("kind") == "income"
                items.append(
                    {
                        "kind": "entry",
                        "date_iso": d.isoformat(),
                        "date_label": _relative_day_label(d, ref_today),
                        "is_today": d == ref_today,
                        "title": str(e.get("title") or ""),
                        "meta": str(e.get("category") or owner_label(e.get("owner", "couple"), settings)),
                        "badge": "Entrada" if is_inc else "Conta",
                        "tone": "green" if is_inc else "red",
                        "amount": float(money_decimal(e.get("amount"))),
                        "amount_prefix": "+" if is_inc else "-",
                        "url": f"/financas?month={m}&day={d.day}",
                        "sort_rank": 1,
                    }
                )

    if enabled_modules.get("agenda", True) and _table_exists(conn, "agenda_events"):
        try:
            rows = conn.execute(
                """
                SELECT id, title, event_date, event_time, owner, location
                FROM agenda_events
                WHERE event_date >= ? AND event_date <= ?
                ORDER BY event_date ASC, event_time ASC, id ASC
                """,
                (start_iso, end_iso),
            ).fetchall()
            for r in rows:
                d = _safe_parse_date(r["event_date"])
                if not d:
                    continue
                ev_time = str(r["event_time"] or "").strip()
                ev_loc = str(r["location"] or "").strip()
                meta_parts = [owner_label(str(r["owner"] or "couple"), settings)]
                if ev_loc:
                    meta_parts.append(ev_loc)
                items.append(
                    {
                        "kind": "event",
                        "date_iso": d.isoformat(),
                        "date_label": _relative_day_label(d, ref_today),
                        "is_today": d == ref_today,
                        "title": str(r["title"] or ""),
                        "meta": " · ".join(meta_parts),
                        "badge": ev_time if ev_time else "Agenda",
                        "tone": "rose",
                        "amount": None,
                        "amount_prefix": "",
                        "url": f"/agenda?month={d.year:04d}-{d.month:02d}",
                        "sort_rank": 0,
                    }
                )
        except sqlite3.Error:
            pass

    if enabled_modules.get("agenda", True) and _table_exists(conn, "important_dates"):
        try:
            rows = conn.execute(
                """
                SELECT id, title, date_mmdd, kind, owner, is_annual, exact_year, gift_budget
                FROM important_dates
                ORDER BY id ASC
                """
            ).fetchall()
            for r in rows:
                d = _important_date_in_window(
                    str(r["date_mmdd"] or ""),
                    bool(r["is_annual"]),
                    int(r["exact_year"]) if r["exact_year"] is not None else None,
                    ref_today,
                    end_date,
                )
                if not d:
                    continue
                gift_val = (
                    float(money_decimal(r["gift_budget"]))
                    if r["gift_budget"] is not None and float(r["gift_budget"]) > 0
                    else None
                )
                kind_lbl = IMPORTANT_DATE_KIND_LABELS.get(str(r["kind"] or "other"), "Data especial")
                items.append(
                    {
                        "kind": "important_date",
                        "date_iso": d.isoformat(),
                        "date_label": _relative_day_label(d, ref_today),
                        "is_today": d == ref_today,
                        "title": str(r["title"] or ""),
                        "meta": owner_label(str(r["owner"] or "couple"), settings),
                        "badge": kind_lbl,
                        "tone": "rose",
                        "amount": gift_val,
                        "amount_prefix": "",
                        "url": "/agenda?tab=datas",
                        "sort_rank": 0,
                    }
                )
        except sqlite3.Error:
            pass

    if enabled_modules.get("casa", True) and _table_exists(conn, "maintenance_plans"):
        try:
            rows = conn.execute(
                """
                SELECT id, title, room, next_due_date, estimated_cost
                FROM maintenance_plans
                WHERE is_active = 1
                  AND next_due_date IS NOT NULL
                  AND next_due_date >= ?
                  AND next_due_date <= ?
                ORDER BY next_due_date ASC, id ASC
                """,
                (start_iso, end_iso),
            ).fetchall()
            for r in rows:
                d = _safe_parse_date(r["next_due_date"])
                if not d:
                    continue
                est_val = (
                    float(money_decimal(r["estimated_cost"]))
                    if r["estimated_cost"] is not None and float(r["estimated_cost"]) > 0
                    else None
                )
                items.append(
                    {
                        "kind": "maintenance",
                        "date_iso": d.isoformat(),
                        "date_label": _relative_day_label(d, ref_today),
                        "is_today": d == ref_today,
                        "title": str(r["title"] or ""),
                        "meta": str(r["room"] or "Casa"),
                        "badge": "Preventiva",
                        "tone": "amber",
                        "amount": est_val,
                        "amount_prefix": "",
                        "url": "/casa?tab=consertos",
                        "sort_rank": 2,
                    }
                )
        except sqlite3.Error:
            pass

    if enabled_modules.get("casa", True) and _table_exists(conn, "house_repairs"):
        try:
            rows = conn.execute(
                """
                SELECT id, title, room, urgency, scheduled_date, estimated_cost
                FROM house_repairs
                WHERE status != 'done'
                  AND scheduled_date IS NOT NULL
                  AND scheduled_date >= ?
                  AND scheduled_date <= ?
                ORDER BY scheduled_date ASC, id ASC
                """,
                (start_iso, end_iso),
            ).fetchall()
            for r in rows:
                d = _safe_parse_date(r["scheduled_date"])
                if not d:
                    continue
                est_val = (
                    float(money_decimal(r["estimated_cost"]))
                    if r["estimated_cost"] is not None and float(r["estimated_cost"]) > 0
                    else None
                )
                is_urgent = str(r["urgency"] or "") == "urgent"
                items.append(
                    {
                        "kind": "repair",
                        "date_iso": d.isoformat(),
                        "date_label": _relative_day_label(d, ref_today),
                        "is_today": d == ref_today,
                        "title": str(r["title"] or ""),
                        "meta": str(r["room"] or "Casa"),
                        "badge": "Conserto",
                        "tone": "red" if is_urgent else "amber",
                        "amount": est_val,
                        "amount_prefix": "",
                        "url": "/casa?tab=consertos",
                        "sort_rank": 1,
                    }
                )
        except sqlite3.Error:
            pass

    items.sort(key=lambda x: (x["date_iso"], x["sort_rank"], x["title"].lower()))
    return items[:WEEK_ITEMS_LIMIT], len(items)


def _build_fridge_items(
    conn: sqlite3.Connection,
    *,
    ref_today: date,
    settings: dict[str, Any],
    enabled_modules: dict[str, bool],
) -> list[dict[str, Any]]:
    if not enabled_modules.get("agenda", True) or not _table_exists(conn, "couple_reminders"):
        return []
    try:
        rows = conn.execute(
            """
            SELECT id, text, owner, due_date, priority
            FROM couple_reminders
            WHERE is_done = 0 AND is_pinned = 1
            ORDER BY CASE WHEN priority = 'high' THEN 0 ELSE 1 END ASC, id DESC
            LIMIT ?
            """,
            (FRIDGE_ITEMS_LIMIT,),
        ).fetchall()
    except sqlite3.Error:
        return []

    out: list[dict[str, Any]] = []
    for r in rows:
        due_d = _safe_parse_date(r["due_date"])
        due_label = _relative_day_label(due_d, ref_today) if due_d else ""
        is_overdue = bool(due_d and due_d < ref_today)
        if is_overdue and due_d is not None:
            due_label = f"{due_d.day:02d}/{due_d.month:02d}"
        out.append(
            {
                "id": int(r["id"]),
                "text": str(r["text"] or ""),
                "owner": str(r["owner"] or "couple"),
                "owner_label": owner_label(str(r["owner"] or "couple"), settings),
                "priority": str(r["priority"] or "normal"),
                "is_high": str(r["priority"] or "normal") == "high",
                "due_label": due_label,
                "is_overdue": is_overdue,
            }
        )
    return out


def _build_tasks_section(
    conn: sqlite3.Connection,
    *,
    ref_today: date,
    settings: dict[str, Any],
    enabled_modules: dict[str, bool],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    empty_balance = {
        "p1_minutes": 0,
        "p2_minutes": 0,
        "couple_minutes": 0,
        "total_minutes": 0,
        "p1_pct": 50,
        "p2_pct": 50,
        "has_logs": False,
    }
    if not enabled_modules.get("casa", True):
        return [], empty_balance

    tasks_list: list[dict[str, Any]] = []
    if _table_exists(conn, "house_tasks"):
        try:
            rows = conn.execute(
                """
                SELECT id, title, room, current_assignee, effort_minutes, next_due_date
                FROM house_tasks
                WHERE is_active = 1
                ORDER BY
                    CASE WHEN next_due_date IS NULL OR TRIM(next_due_date) = '' THEN 1 ELSE 0 END ASC,
                    next_due_date ASC,
                    id ASC
                LIMIT ?
                """,
                (TASKS_ITEMS_LIMIT,),
            ).fetchall()
            for r in rows:
                due_d = _safe_parse_date(r["next_due_date"])
                is_overdue = bool(due_d and due_d < ref_today)
                if is_overdue and due_d is not None:
                    due_label = f"Atrasada ({due_d.day:02d}/{due_d.month:02d})"
                elif due_d is not None:
                    due_label = _relative_day_label(due_d, ref_today)
                else:
                    due_label = "Sem data"
                tasks_list.append(
                    {
                        "id": int(r["id"]),
                        "title": str(r["title"] or ""),
                        "room": str(r["room"] or "Geral"),
                        "assignee": str(r["current_assignee"] or "couple"),
                        "assignee_label": owner_label(str(r["current_assignee"] or "couple"), settings),
                        "effort_minutes": int(r["effort_minutes"] or 0),
                        "due_label": due_label,
                        "is_overdue": is_overdue,
                        "is_today": bool(due_d and due_d == ref_today),
                    }
                )
        except sqlite3.Error:
            tasks_list = []

    p1_min = 0
    p2_min = 0
    couple_min = 0
    if _table_exists(conn, "house_task_logs"):
        week_start_iso = (ref_today - timedelta(days=6)).isoformat()
        try:
            rows = conn.execute(
                """
                SELECT done_by, COALESCE(SUM(effort_minutes), 0) AS mins
                FROM house_task_logs
                WHERE done_date >= ? AND done_date <= ?
                GROUP BY done_by
                """,
                (week_start_iso, ref_today.isoformat()),
            ).fetchall()
            for r in rows:
                who = str(r["done_by"] or "")
                mins = int(r["mins"] or 0)
                if who == "p1":
                    p1_min += mins
                elif who == "p2":
                    p2_min += mins
                elif who == "couple":
                    couple_min += mins
        except sqlite3.Error:
            pass

    total_min = p1_min + p2_min + couple_min
    p1_p2_total = p1_min + p2_min
    if p1_p2_total > 0:
        p1_pct = int(
            (Decimal(p1_min) / Decimal(p1_p2_total) * Decimal("100")).quantize(
                Decimal("1"), rounding=ROUND_HALF_UP
            )
        )
        p2_pct = max(0, 100 - p1_pct)
    else:
        p1_pct = 50
        p2_pct = 50

    balance = {
        "p1_minutes": p1_min,
        "p2_minutes": p2_min,
        "couple_minutes": couple_min,
        "total_minutes": total_min,
        "p1_pct": p1_pct,
        "p2_pct": p2_pct,
        "has_logs": total_min > 0,
    }
    return tasks_list, balance


def _build_shopping_summary(
    conn: sqlite3.Connection,
    *,
    enabled_modules: dict[str, bool],
) -> dict[str, int]:
    grocery_pending = 0
    shopping_now = 0
    repairs_urgent = 0

    if enabled_modules.get("compras", True):
        if _table_exists(conn, "grocery_items"):
            try:
                grocery_pending = int(
                    conn.execute("SELECT COUNT(*) FROM grocery_items WHERE in_cart = 0").fetchone()[0]
                )
            except sqlite3.Error:
                pass
        if _table_exists(conn, "shopping_items"):
            try:
                shopping_now = int(
                    conn.execute(
                        "SELECT COUNT(*) FROM shopping_items WHERE status = 'pending' AND urgency = 'now'"
                    ).fetchone()[0]
                )
            except sqlite3.Error:
                pass

    if enabled_modules.get("casa", True) and _table_exists(conn, "house_repairs"):
        try:
            repairs_urgent = int(
                conn.execute(
                    "SELECT COUNT(*) FROM house_repairs WHERE status != 'done' AND urgency = 'urgent'"
                ).fetchone()[0]
            )
        except sqlite3.Error:
            pass

    return {
        "grocery_pending_count": grocery_pending,
        "shopping_now_count": shopping_now,
        "repairs_urgent_count": repairs_urgent,
    }


def _build_finance_pulse(
    conn: sqlite3.Connection,
    *,
    month: str,
    settings: dict[str, Any],
    enabled_modules: dict[str, bool],
) -> dict[str, Any]:
    empty_pulse: dict[str, Any] = {
        "enabled": False,
        "total_income": 0.0,
        "total_expenses": 0.0,
        "goals_monthly_total": 0.0,
        "free_after_goals": 0.0,
        "pending_count": 0,
        "settlement_amount": 0.0,
        "settlement_from": "",
        "settlement_to": "",
        "settlement_text": "",
    }
    if not enabled_modules.get("financas", True) or not _table_exists(conn, "entries"):
        return empty_pulse

    entries = fetch_entries_for_month(conn, month)
    goals = fetch_goals_for_month(conn, month) if _table_exists(conn, "goals") else []

    p1_inc_d = sum((money_decimal(e["amount"]) for e in entries if e["kind"] == "income" and e["owner"] == "p1"), Decimal("0.00"))
    p2_inc_d = sum((money_decimal(e["amount"]) for e in entries if e["kind"] == "income" and e["owner"] == "p2"), Decimal("0.00"))
    couple_inc_d = sum((money_decimal(e["amount"]) for e in entries if e["kind"] == "income" and e["owner"] == "couple"), Decimal("0.00"))
    total_inc_d = p1_inc_d + p2_inc_d + couple_inc_d

    expenses = [e for e in entries if e["kind"] == "expense"]
    total_exp_d = sum((money_decimal(e["amount"]) for e in expenses), Decimal("0.00"))
    goals_monthly_d = sum((money_decimal(g.get("monthly_this_month")) for g in goals), Decimal("0.00"))
    free_after_goals_d = (total_inc_d - total_exp_d - goals_monthly_d).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    pending_count = sum(1 for e in entries if not e.get("is_done"))

    # Acerto rapido do mes (alinhado com services/finance.py, sem build_history_series)
    eff_split = get_effective_split(conn, month, settings)
    split_mode = str(eff_split.get("split_mode") or "proportional")
    custom_p1 = float(eff_split.get("custom_p1_pct") or 50.0)
    policy = str(settings.get("couple_income_policy") or "separate")
    eff_p1_inc_d = p1_inc_d
    eff_p2_inc_d = p2_inc_d
    if policy == "split_pockets" and couple_inc_d > Decimal("0.00"):
        c_p1_pct = _compute_split_p1_pct(split_mode, custom_p1, p1_inc_d, p2_inc_d)
        c_p1_add, c_p2_add = _split_amount_decimal(couple_inc_d, c_p1_pct)
        eff_p1_inc_d += c_p1_add
        eff_p2_inc_d += c_p2_add
    split_p1_pct = _compute_split_p1_pct(split_mode, custom_p1, eff_p1_inc_d, eff_p2_inc_d)

    net_p1_d = Decimal("0.00")
    for e in expenses:
        if not e.get("is_done"):
            continue
        payer = e.get("effective_paid_by")
        if payer not in ("p1", "p2"):
            continue
        amt_d = money_decimal(e["amount"])
        if e["owner"] == "couple":
            ov = e.get("split_override_p1_pct")
            item_pct = float(ov) if ov is not None else split_p1_pct
            fair_p1, fair_p2 = _split_amount_decimal(amt_d, item_pct)
            if payer == "p1":
                net_p1_d += fair_p2
            else:
                net_p1_d -= fair_p1
        elif e["owner"] == "p2" and payer == "p1":
            net_p1_d += amt_d
        elif e["owner"] == "p1" and payer == "p2":
            net_p1_d -= amt_d

    if _table_exists(conn, "settlements"):
        for st in fetch_settlements_for_month(conn, month):
            s_amt = money_decimal(st.get("amount"))
            if st.get("from_partner") == "p2" and st.get("to_partner") == "p1":
                net_p1_d -= s_amt
            elif st.get("from_partner") == "p1" and st.get("to_partner") == "p2":
                net_p1_d += s_amt

    net_p1_d = net_p1_d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if net_p1_d > Decimal("0.00"):
        s_from = settings["partner2_name"]
        s_to = settings["partner1_name"]
        s_amt = float(net_p1_d)
        s_text = f"{s_from} acerta {format_brl(s_amt)} com {s_to}"
    elif net_p1_d < Decimal("0.00"):
        s_from = settings["partner1_name"]
        s_to = settings["partner2_name"]
        s_amt = float(abs(net_p1_d))
        s_text = f"{s_from} acerta {format_brl(s_amt)} com {s_to}"
    else:
        s_from = ""
        s_to = ""
        s_amt = 0.0
        s_text = ""

    return {
        "enabled": True,
        "total_income": float(total_inc_d),
        "total_expenses": float(total_exp_d),
        "goals_monthly_total": float(goals_monthly_d),
        "free_after_goals": float(free_after_goals_d),
        "pending_count": pending_count,
        "settlement_amount": s_amt,
        "settlement_from": s_from,
        "settlement_to": s_to,
        "settlement_text": s_text,
    }


def build_today_context(today: date | None = None) -> dict[str, Any]:
    ref_today = today or date.today()
    end_date = ref_today + timedelta(days=6)
    month = f"{ref_today.year:04d}-{ref_today.month:02d}"
    next_month = f"{end_date.year:04d}-{end_date.month:02d}"

    with db_session() as conn:
        settings = get_settings(conn)
        enabled_modules = parse_enabled_modules(settings.get("enabled_modules_json"))
        cust = build_customization_context(settings)
        week_items, week_total_count = _build_week_items(
            conn,
            ref_today=ref_today,
            end_date=end_date,
            month=month,
            next_month=next_month,
            settings=settings,
            enabled_modules=enabled_modules,
        )
        fridge_items = _build_fridge_items(
            conn,
            ref_today=ref_today,
            settings=settings,
            enabled_modules=enabled_modules,
        )
        tasks_items, tasks_balance = _build_tasks_section(
            conn,
            ref_today=ref_today,
            settings=settings,
            enabled_modules=enabled_modules,
        )
        shopping_summary = _build_shopping_summary(
            conn,
            enabled_modules=enabled_modules,
        )
        finance_pulse = _build_finance_pulse(
            conn,
            month=month,
            settings=settings,
            enabled_modules=enabled_modules,
        )

    return {
        "today_iso": ref_today.isoformat(),
        "today_date_label": _format_date_long_pt(ref_today),
        "greeting": _greeting_for_hour(datetime.now().hour),
        "week_items": week_items,
        "week_total_count": week_total_count,
        "week_extra_count": max(0, week_total_count - len(week_items)),
        "fridge_items": fridge_items,
        "tasks_items": tasks_items,
        "tasks_balance": tasks_balance,
        "shopping_summary": shopping_summary,
        "finance_pulse": finance_pulse,
        "enabled_modules": enabled_modules,
        "settings": settings,
        **cust,
    }
