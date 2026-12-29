from __future__ import annotations

import calendar
import math
from collections import defaultdict
from datetime import date
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP
from typing import Any

from core import config
from core.config import MONTH_NAMES, WEEKDAYS_FULL, WEEKDAYS_SHORT
from core.customization import build_customization_context
from repositories.categories import (
    count_all_entries_by_category,
    fetch_categories,
    fetch_category_budgets,
    fetch_macros,
    sum_category_targets_excluding,
    sum_macro_targets_excluding,
)
from repositories.connection import db_session
from repositories.entries import (
    fetch_entries_for_month,
    fetch_entries_in_range,
    fetch_entry_months_in_range,
)
from repositories.goals import (
    fetch_all_goals_raw,
    fetch_goal_months_in_range,
    fetch_goals_for_month,
)
from repositories.closures import fetch_closure
from repositories.notes import fetch_notes
from repositories.settings import get_effective_split, get_settings, parse_enabled_modules
from repositories.settlements import fetch_settlements_before_month, fetch_settlements_for_month
from services.alerts import count_active_alerts
from services.intelligence import build_pomar_svg_spec
from services.formatting import (
    amount_to_input,
    current_month_str,
    fmt_pct_input,
    format_brl,
    format_hours_of_life,
    format_pct,
    money_decimal,
    month_diff,
    month_label,
    month_label_short,
    normalize_search_text,
    owner_label,
    shift_month,
    slugify_ascii,
    valid_month,
)


def stroke_weight(amount: float, reference_total: float, min_px: float = 2.5, max_px: float = 18.0) -> float:
    if reference_total <= 0 or amount <= 0:
        return min_px
    ratio = min(1.0, max(0.0, amount / reference_total))
    return round(min_px + ratio * (max_px - min_px), 1)


def compute_budget_bar(
    actual_total: float,
    actual_pct_income: float,
    target_pct: float,
    total_income: float,
    *,
    fallback_pct: float = 0.0,
) -> dict[str, Any]:
    target_amount = round(total_income * target_pct / 100.0, 2) if (target_pct > 0 and total_income > 0) else 0.0
    diff_amount = round(target_amount - actual_total, 2)
    if target_pct <= 0:
        return {
            "target_amount": target_amount,
            "diff_amount": diff_amount,
            "status": "none",
            "bar_fill_pct": min(100.0, actual_pct_income if total_income > 0 else fallback_pct),
            "target_marker_pct": None,
        }
    if total_income <= 0:
        return {
            "target_amount": 0.0,
            "diff_amount": 0.0,
            "status": "no_income",
            "bar_fill_pct": 0.0,
            "target_marker_pct": 100.0,
        }
    scale_max = max(target_pct, actual_pct_income, 1.0)
    bar_fill = min(100.0, actual_pct_income / scale_max * 100.0)
    marker = min(100.0, target_pct / scale_max * 100.0)
    if actual_total > target_amount + 0.004:
        status = "over"
    elif target_amount > 0 and actual_total >= target_amount * 0.9:
        status = "near"
    else:
        status = "ok"
    return {
        "target_amount": target_amount,
        "diff_amount": diff_amount,
        "status": status,
        "bar_fill_pct": bar_fill,
        "target_marker_pct": marker,
    }


def validate_category_budget_cap(
    *,
    new_pct: float,
    exclude_cat_id: int | None = None,
    exclude_name: str | None = None,
    goals_pct_override: float | None = None,
) -> str:
    with db_session() as conn:
        settings = get_settings(conn)
        others = sum_category_targets_excluding(
            conn,
            exclude_cat_id=exclude_cat_id,
            exclude_name=exclude_name,
        )
    goals_pct = float(settings["goals_target_pct"]) if goals_pct_override is None else float(goals_pct_override)
    total = round(others + goals_pct + max(0.0, float(new_pct)), 1)
    if total > 100.0:
        available = round(max(0.0, 100.0 - others - goals_pct), 1)
        return (
            f"A soma das metas de categorias + Objetivos ficaria em {format_pct(total)} "
            f"(limite 100%). Disponível nesta categoria: até {format_pct(available)}."
        )
    return ""


def validate_macro_budget_cap(
    *,
    new_pct: float,
    exclude_macro_id: int | None = None,
) -> str:
    with db_session() as conn:
        others = sum_macro_targets_excluding(conn, exclude_macro_id=exclude_macro_id)
    total = round(others + max(0.0, float(new_pct)), 1)
    if total > 100.0:
        available = round(max(0.0, 100.0 - others), 1)
        return (
            f"A soma das macrocategorias ficaria em {format_pct(total)} "
            f"(limite 100%). Disponível: até {format_pct(available)}."
        )
    return ""


def build_notes_context(
    *,
    month: str = "",
    settings: dict[str, Any] | None = None,
    raw_notes: list[dict[str, Any]] | None = None,
    saved_msg: str = "",
    error: str = "",
    form: dict[str, str] | None = None,
) -> dict[str, Any]:
    resolved_month = valid_month(month) if month else current_month_str()
    if settings is None or raw_notes is None:
        with db_session() as conn:
            settings = settings or get_settings(conn)
            raw_notes = raw_notes if raw_notes is not None else fetch_notes(conn)

    today_obj = date.today()
    notes_items: list[dict[str, Any]] = []
    for n in raw_notes:
        item = {**n, "owner_label": owner_label(n["owner"], settings)}
        est = n.get("estimated_saving")
        item["hours_of_life"] = format_hours_of_life(est, settings) if est else ""
        if n.get("kind") == "wish" and n.get("wait_until_date"):
            try:
                wait_d = date.fromisoformat(str(n["wait_until_date"])[:10])
                days_left = (wait_d - today_obj).days
            except ValueError:
                days_left = 0
            item["days_left"] = max(0, days_left)
            if item.get("wish_status") == "cooling" and days_left <= 0:
                item["wish_status"] = "ready"
        else:
            item["days_left"] = 0
        notes_items.append(item)

    potential = sum(
        (
            money_decimal(n["estimated_saving"])
            for n in notes_items
            if not n["is_done"] and n["kind"] != "wish" and n["estimated_saving"]
        ),
        Decimal("0.00"),
    )
    avoided_wish = sum(
        (
            money_decimal(n["estimated_saving"])
            for n in notes_items
            if n["kind"] == "wish" and n.get("wish_status") == "abandoned" and n["estimated_saving"]
        ),
        Decimal("0.00"),
    )
    return {
        "month": resolved_month,
        "settings": settings,
        "notes_items": notes_items,
        "notes_potential_saving": float(potential),
        "notes_avoided_saving": float(avoided_wish),
        "notes_done_count": sum(1 for n in notes_items if n["is_done"] and n["kind"] != "wish"),
        "notes_saved_msg": saved_msg,
        "notes_error": error,
        "notes_form": form or {"text": "", "kind": "cut", "estimated_saving": "", "owner": "couple"},
    }


def _compute_split_percentages(
    split_mode: str,
    custom_p1_pct: float,
    p1_income: Decimal,
    p2_income: Decimal,
) -> tuple[float, float]:
    if split_mode == "equal":
        p1_pct = 50.0
    elif split_mode == "custom":
        p1_pct = round(max(0.0, min(100.0, float(custom_p1_pct))), 1)
    else:
        base = p1_income + p2_income
        if base > 0:
            p1_pct = round(float(p1_income / base * Decimal("100")), 1)
        else:
            p1_pct = 50.0
    p2_pct = round(100.0 - p1_pct, 1)
    return p1_pct, p2_pct


def _split_amount_decimal(total: Decimal, p1_pct: float) -> tuple[Decimal, Decimal]:
    p1_share = (total * Decimal(str(p1_pct)) / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    p2_share = (total - p1_share).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return p1_share, p2_share


def build_calendar_data(
    month: str,
    entries: list[dict[str, Any]],
    filter_mode: str,
    *,
    macro_filter: str = "",
    status_filter: str = "all",
    search_q: str = "",
    cat_to_macro_id: dict[str, int | None] | None = None,
) -> tuple[list[list[dict[str, Any]]], dict[int, list[dict[str, Any]]], dict[str, Any]]:
    year, mon = map(int, month.split("-"))
    today = date.today()
    cal = calendar.Calendar(firstweekday=6)
    raw_weeks = cal.monthdatescalendar(year, mon)

    q_norm = normalize_search_text(search_q)
    macro_id_filter: int | None = int(macro_filter) if macro_filter.isdigit() else None
    cat_lookup = cat_to_macro_id or {}

    filtered: list[dict[str, Any]] = []
    for item in entries:
        if filter_mode == "income" and item["kind"] != "income":
            continue
        if filter_mode == "expense" and item["kind"] != "expense":
            continue
        if filter_mode in ("p1", "p2", "couple") and item["owner"] != filter_mode:
            continue
        if status_filter == "pending" and item["is_done"]:
            continue
        if status_filter == "done" and not item["is_done"]:
            continue
        if status_filter == "card" and item["payment_method"] != "card":
            continue
        if macro_id_filter is not None:
            if item["kind"] != "expense":
                continue
            item_macro = cat_lookup.get(item["category"].strip().lower())
            if item_macro != macro_id_filter:
                continue
        if q_norm:
            hay = normalize_search_text(
                " ".join([item["title"], item["category"], item.get("notes", ""), item.get("card_name", "")])
            )
            if q_norm not in hay:
                continue
        filtered.append(item)

    by_day: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for item in filtered:
        by_day[item["display_day"]].append(item)

    weeks: list[list[dict[str, Any]]] = []
    for week in raw_weeks:
        row: list[dict[str, Any]] = []
        for d in week:
            in_month = d.month == mon
            day_items = by_day.get(d.day, []) if in_month else []
            income_sum = sum((money_decimal(x["amount"]) for x in day_items if x["kind"] == "income"), Decimal("0.00"))
            expense_sum = sum((money_decimal(x["amount"]) for x in day_items if x["kind"] == "expense"), Decimal("0.00"))
            all_done = bool(day_items) and all(x["is_done"] for x in day_items)
            row.append(
                {
                    "date_iso": d.isoformat(),
                    "day": d.day,
                    "in_month": in_month,
                    "is_today": d == today,
                    "items": day_items,
                    "income_sum": float(income_sum),
                    "expense_sum": float(expense_sum),
                    "income_count": sum(1 for x in day_items if x["kind"] == "income"),
                    "expense_count": sum(1 for x in day_items if x["kind"] == "expense"),
                    "all_done": all_done,
                }
            )
        weeks.append(row)

    income_days: dict[int, Decimal] = defaultdict(lambda: Decimal("0.00"))
    expense_days: dict[int, Decimal] = defaultdict(lambda: Decimal("0.00"))
    for item in entries:
        if item["kind"] == "income":
            income_days[item["display_day"]] += money_decimal(item["amount"])
        else:
            expense_days[item["display_day"]] += money_decimal(item["amount"])

    biggest_income_day = max(income_days.items(), key=lambda kv: kv[1]) if income_days else None
    heaviest_expense_day = max(expense_days.items(), key=lambda kv: kv[1]) if expense_days else None

    has_active_filters = (
        filter_mode != "all"
        or macro_id_filter is not None
        or status_filter != "all"
        or bool(q_norm)
    )

    insights = {
        "filtered_count": len(filtered),
        "has_active_filters": has_active_filters,
        "biggest_income_day": (biggest_income_day[0], float(biggest_income_day[1])) if biggest_income_day else None,
        "heaviest_expense_day": (heaviest_expense_day[0], float(heaviest_expense_day[1])) if heaviest_expense_day else None,
    }
    return weeks, by_day, insights


def _goal_base_monthly(goal: dict[str, Any]) -> Decimal:
    for key in (
        "monthly_planned",
        "monthly_amount",
        "monthly_contribution",
        "default_monthly",
        "planned_amount",
        "monthly_target",
    ):
        if key in goal and goal[key] is not None:
            return money_decimal(goal[key])
    return Decimal("0.00")


def _compute_batch_month_totals(
    month: str,
    entries_raw: list[dict[str, Any]],
    entry_months_map: dict[tuple[int, str], dict[str, Any]],
    goals_raw: list[dict[str, Any]],
    goal_months_map: dict[tuple[int, str], dict[str, Any]],
) -> dict[str, Any]:
    inc = Decimal("0.00")
    exp = Decimal("0.00")
    has_entries = False
    for e in entries_raw:
        is_rec = bool(e.get("is_recurring"))
        start_m = e.get("start_month") or ""
        end_m = e.get("end_month") or ""
        if is_rec:
            if start_m and start_m > month:
                continue
            if end_m and month > end_m:
                continue
        else:
            if start_m != month:
                continue
        ov = entry_months_map.get((int(e["id"]), month))
        if ov and ov.get("is_skipped"):
            continue
        has_entries = True
        raw_amt = ov.get("actual_amount") if (ov and ov.get("actual_amount") is not None) else e.get("amount")
        amt = money_decimal(raw_amt)
        if e.get("kind") == "income":
            inc += amt
        elif e.get("kind") == "expense":
            exp += amt

    goal_sum = Decimal("0.00")
    goal_contrib = Decimal("0.00")
    for g in goals_raw:
        g_start = g.get("start_month") or ""
        g_end = g.get("end_month") or ""
        if g_start and month < g_start:
            continue
        if g_end and month > g_end:
            continue
        gv = goal_months_map.get((int(g["id"]), month))
        if gv and gv.get("planned_amount") is not None:
            g_amt = money_decimal(gv.get("planned_amount"))
        else:
            g_amt = _goal_base_monthly(g)
        goal_sum += g_amt
        if gv and gv.get("is_contributed"):
            goal_contrib += g_amt

    free = inc - exp - goal_sum
    savings_rate = float((goal_sum / inc) * Decimal("100")) if inc > 0 else 0.0
    return {
        "month": month,
        "label_short": month_label_short(month),
        "has_entries": has_entries,
        "income": float(inc),
        "expenses": float(exp),
        "goals": float(goal_sum),
        "goals_contributed": float(goal_contrib),
        "free": float(free),
        "savings_rate": round(savings_rate, 1),
    }


def build_day_panel_context(
    month: str,
    day: int,
    filter_mode: str = "all",
    *,
    macro_filter: str = "",
    status_filter: str = "all",
    search_q: str = "",
) -> dict[str, Any]:
    month = valid_month(month)
    if filter_mode not in ("all", "income", "expense", "couple", "p1", "p2"):
        filter_mode = "all"
    if status_filter not in ("all", "pending", "done", "card"):
        status_filter = "all"

    year, mon = map(int, month.split("-"))
    last_day = calendar.monthrange(year, mon)[1]
    selected_day = max(1, min(last_day, int(day)))
    selected_date_obj = date(year, mon, selected_day)

    need_categories = bool(macro_filter and macro_filter.isdigit())
    with db_session() as conn:
        settings = get_settings(conn)
        entries = fetch_entries_for_month(conn, month)
        raw_categories = fetch_categories(conn) if need_categories else []

    for item in entries:
        item["owner_label"] = owner_label(item["owner"], settings)
        item["paid_by_label"] = owner_label(item["effective_paid_by"], settings) if item["effective_paid_by"] else ""

    cat_to_macro_id = {c["name"].strip().lower(): c["macro_id"] for c in raw_categories} if need_categories else {}
    macro_id_filter: int | None = int(macro_filter) if need_categories else None
    q_norm = normalize_search_text(search_q)

    total_income = float(
        sum((money_decimal(e["amount"]) for e in entries if e["kind"] == "income"), Decimal("0.00"))
    )
    total_expenses = float(
        sum((money_decimal(e["amount"]) for e in entries if e["kind"] == "expense"), Decimal("0.00"))
    )

    selected_day_all_items = [e for e in entries if e["display_day"] == selected_day]
    selected_day_items: list[dict[str, Any]] = []
    for item in selected_day_all_items:
        if filter_mode == "income" and item["kind"] != "income":
            continue
        if filter_mode == "expense" and item["kind"] != "expense":
            continue
        if filter_mode in ("p1", "p2", "couple") and item["owner"] != filter_mode:
            continue
        if status_filter == "pending" and item["is_done"]:
            continue
        if status_filter == "done" and not item["is_done"]:
            continue
        if status_filter == "card" and item["payment_method"] != "card":
            continue
        if macro_id_filter is not None:
            if item["kind"] != "expense":
                continue
            if cat_to_macro_id.get(item["category"].strip().lower()) != macro_id_filter:
                continue
        if q_norm:
            hay = normalize_search_text(
                " ".join([item["title"], item["category"], item.get("notes", ""), item.get("card_name", "")])
            )
            if q_norm not in hay:
                continue
        selected_day_items.append(item)

    selected_day_income = float(
        sum((money_decimal(e["amount"]) for e in selected_day_items if e["kind"] == "income"), Decimal("0.00"))
    )
    selected_day_expense = float(
        sum((money_decimal(e["amount"]) for e in selected_day_items if e["kind"] == "expense"), Decimal("0.00"))
    )
    selected_day_hidden_count = max(0, len(selected_day_all_items) - len(selected_day_items))

    return {
        "month": month,
        "filter_mode": filter_mode,
        "macro_filter": macro_filter,
        "status_filter": status_filter,
        "search_q": search_q,
        "selected_day": selected_day,
        "selected_day_label": f"{selected_day:02d} de {MONTH_NAMES[mon]} ({WEEKDAYS_FULL[selected_date_obj.weekday()]})",
        "selected_day_items": selected_day_items,
        "selected_day_income": selected_day_income,
        "selected_day_expense": selected_day_expense,
        "selected_day_hidden_count": selected_day_hidden_count,
        "total_income": total_income,
        "total_expenses": total_expenses,
        "settings": settings,
        "history_months": 6,
    }


def build_history_series(current_month: str, months_count: int = 6, conn=None) -> dict[str, Any]:
    count = 12 if months_count == 12 else 6
    target_month = valid_month(current_month)
    months = [shift_month(target_month, offset) for offset in range(-(count - 1), 1)]
    start_month = months[0]
    end_month = months[-1]

    def _load(c):
        entries_raw = fetch_entries_in_range(c, start_month, end_month)
        entry_months_map = fetch_entry_months_in_range(c, start_month, end_month)
        goals_raw = fetch_all_goals_raw(c)
        goal_months_map = fetch_goal_months_in_range(c, start_month, end_month)
        return [
            _compute_batch_month_totals(m, entries_raw, entry_months_map, goals_raw, goal_months_map)
            for m in months
        ]

    if conn is not None:
        points = _load(conn)
    else:
        with db_session() as own_conn:
            points = _load(own_conn)

    max_val = max(
        [max(p["income"], p["expenses"], p["goals"], 0.0) for p in points] + [1.0]
    )
    chart_h = 148.0
    bar_group_w = 56.0 if count == 6 else 36.0
    chart_w = max(360.0, len(points) * bar_group_w + 32.0)

    bars: list[dict[str, Any]] = []
    for idx, p in enumerate(points):
        gx = 20.0 + idx * bar_group_w
        bw = (bar_group_w - 14.0) / 3.0
        inc_h = max(0.0, (p["income"] / max_val) * chart_h)
        exp_h = max(0.0, (p["expenses"] / max_val) * chart_h)
        gol_h = max(0.0, (p["goals"] / max_val) * chart_h)
        bars.append(
            {
                **p,
                "is_current": p["month"] == target_month,
                "gx": round(gx, 1),
                "bw": round(bw, 1),
                "inc_x": round(gx, 1),
                "inc_y": round(chart_h - inc_h + 10.0, 1),
                "inc_h": round(inc_h, 1),
                "exp_x": round(gx + bw + 2.0, 1),
                "exp_y": round(chart_h - exp_h + 10.0, 1),
                "exp_h": round(exp_h, 1),
                "gol_x": round(gx + (bw + 2.0) * 2.0, 1),
                "gol_y": round(chart_h - gol_h + 10.0, 1),
                "gol_h": round(gol_h, 1),
                "label_x": round(gx + (bar_group_w - 10.0) / 2.0, 1),
            }
        )

    cur_pt = points[-1]
    prev_pt = points[-2] if len(points) >= 2 else None
    has_prev_comparison = bool(prev_pt and prev_pt["has_entries"] and cur_pt["has_entries"])

    comparison = None
    if has_prev_comparison and prev_pt is not None:
        def _delta(cur_v: float, prev_v: float) -> dict[str, Any]:
            diff = round(cur_v - prev_v, 2)
            pct = round((diff / prev_v) * 100.0, 1) if prev_v > 0.004 else None
            return {"cur": cur_v, "prev": prev_v, "diff": diff, "pct": pct}

        comparison = {
            "prev_label": month_label_short(prev_pt["month"]),
            "cur_label": month_label_short(cur_pt["month"]),
            "income": _delta(cur_pt["income"], prev_pt["income"]),
            "expenses": _delta(cur_pt["expenses"], prev_pt["expenses"]),
            "goals": _delta(cur_pt["goals"], prev_pt["goals"]),
            "free": _delta(cur_pt["free"], prev_pt["free"]),
        }

    return {
        "month": target_month,
        "months_count": count,
        "points": bars,
        "chart_w": round(chart_w, 1),
        "chart_h": round(chart_h + 38.0, 1),
        "baseline_y": round(chart_h + 10.0, 1),
        "max_val": max_val,
        "has_any_history_data": any(p["has_entries"] for p in points),
        "comparison": comparison,
    }


def build_budget_modal_context(month: str, filter_mode: str = "all", selected_day: int | None = None) -> dict[str, Any]:
    target_month = valid_month(month)
    with db_session() as conn:
        settings = get_settings(conn)
        entries = fetch_entries_for_month(conn, target_month)
        raw_categories = fetch_categories(conn)
        raw_macros = fetch_macros(conn)
    total_income = float(
        sum((money_decimal(e["amount"]) for e in entries if e["kind"] == "income"), Decimal("0.00"))
    )
    macro_order_map: dict[str, tuple[int, str, float]] = {}
    for idx, m in enumerate(raw_macros):
        m_name = m["name"]
        m_sort = int(m.get("sort_order", idx)) if m.get("sort_order") is not None else idx
        macro_order_map[m_name] = (m_sort, m.get("color") or "", float(m.get("target_pct") or 0.0))

    def _row_sort_key(c: dict[str, Any]) -> tuple[int, str, str]:
        m_name = c.get("macro_name") or "Sem macrocategoria"
        m_order = macro_order_map[m_name][0] if m_name in macro_order_map else 999999
        return (m_order, m_name.lower(), (c.get("name") or "").lower())

    sorted_categories = sorted(raw_categories, key=_row_sort_key)
    rows: list[dict[str, Any]] = []
    sections_map: dict[str, dict[str, Any]] = {}
    for c in sorted_categories:
        m_name = c.get("macro_name") or "Sem macrocategoria"
        row = {
            "name": c["name"],
            "pct": fmt_pct_input(float(c["target_pct"] or 0.0)),
            "macro_name": m_name,
        }
        rows.append(row)
        if m_name not in sections_map:
            m_info = macro_order_map.get(m_name)
            sections_map[m_name] = {
                "macro_name": m_name,
                "macro_color": m_info[1] if m_info else "",
                "target_pct": m_info[2] if m_info else 0.0,
                "rows": [],
            }
        sections_map[m_name]["rows"].append(row)

    macro_sections = list(sections_map.values())
    macros_by_name = {m["name"]: float(m["target_pct"] or 0.0) for m in raw_macros}
    return {
        "month": target_month,
        "filter_mode": filter_mode,
        "selected_day": selected_day or 1,
        "total_income": total_income,
        "goals_target_pct": float(settings.get("goals_target_pct") or 0.0),
        "goals_target_pct_input": fmt_pct_input(float(settings.get("goals_target_pct") or 0.0)),
        "rows": rows,
        "macro_sections": macro_sections,
        "macros_by_name": macros_by_name,
        "error_message": "",
    }


def build_workspace_context(
    month: str,
    filter_mode: str = "all",
    selected_day: int | None = None,
    *,
    macro_filter: str = "",
    status_filter: str = "all",
    search_q: str = "",
    history_months: int = 6,
) -> dict[str, Any]:
    month = valid_month(month)
    if filter_mode not in ("all", "income", "expense", "couple", "p1", "p2"):
        filter_mode = "all"
    if status_filter not in ("all", "pending", "done", "card"):
        status_filter = "all"

    year, mon = map(int, month.split("-"))
    last_day = calendar.monthrange(year, mon)[1]
    today = date.today()
    if selected_day is None:
        selected_day = today.day if (today.year == year and today.month == mon) else 1
    else:
        selected_day = max(1, min(last_day, selected_day))

    history_months = 12 if history_months == 12 else 6

    with db_session() as conn:
        settings = get_settings(conn)
        effective_split = get_effective_split(conn, month, settings)
        entries = fetch_entries_for_month(conn, month)
        raw_goals = fetch_goals_for_month(conn, month)
        category_budgets = fetch_category_budgets(conn)
        raw_notes = fetch_notes(conn)
        raw_macros = fetch_macros(conn)
        raw_categories = fetch_categories(conn)
        entry_counts_all = count_all_entries_by_category(conn)
        history = build_history_series(month, history_months, conn=conn)

    notes_ctx = build_notes_context(month=month, settings=settings, raw_notes=raw_notes)
    cust_ctx = build_customization_context(settings)

    for item in entries:
        item["owner_label"] = owner_label(item["owner"], settings)
        item["paid_by_label"] = owner_label(item["effective_paid_by"], settings) if item["effective_paid_by"] else ""

    incomes = [e for e in entries if e["kind"] == "income"]
    expenses = [e for e in entries if e["kind"] == "expense"]

    p1_incomes = [e for e in incomes if e["owner"] == "p1"]
    p2_incomes = [e for e in incomes if e["owner"] == "p2"]
    couple_incomes = [e for e in incomes if e["owner"] == "couple"]

    p1_inc_d = sum((money_decimal(e["amount"]) for e in p1_incomes), Decimal("0.00"))
    p2_inc_d = sum((money_decimal(e["amount"]) for e in p2_incomes), Decimal("0.00"))
    couple_inc_d = sum((money_decimal(e["amount"]) for e in couple_incomes), Decimal("0.00"))
    total_inc_d = p1_inc_d + p2_inc_d + couple_inc_d

    total_exp_d = sum((money_decimal(e["amount"]) for e in expenses), Decimal("0.00"))
    shared_exp_d = sum((money_decimal(e["amount"]) for e in expenses if e["owner"] == "couple"), Decimal("0.00"))
    p1_pers_exp_d = sum((money_decimal(e["amount"]) for e in expenses if e["owner"] == "p1"), Decimal("0.00"))
    p2_pers_exp_d = sum((money_decimal(e["amount"]) for e in expenses if e["owner"] == "p2"), Decimal("0.00"))
    balance_d = total_inc_d - total_exp_d

    p1_income_total = float(p1_inc_d)
    p2_income_total = float(p2_inc_d)
    couple_income_total = float(couple_inc_d)
    total_income = float(total_inc_d)
    total_expenses = float(total_exp_d)
    shared_expenses = float(shared_exp_d)
    p1_personal_expenses = float(p1_pers_exp_d)
    p2_personal_expenses = float(p2_pers_exp_d)
    balance = float(balance_d)

    p1_income_pct = float(p1_inc_d / total_inc_d * Decimal("100")) if total_inc_d > 0 else 0.0
    p2_income_pct = float(p2_inc_d / total_inc_d * Decimal("100")) if total_inc_d > 0 else 0.0
    couple_income_pct = float(couple_inc_d / total_inc_d * Decimal("100")) if total_inc_d > 0 else 0.0
    expenses_pct_income = float(total_exp_d / total_inc_d * Decimal("100")) if total_inc_d > 0 else 0.0
    balance_pct_income = float(balance_d / total_inc_d * Decimal("100")) if total_inc_d > 0 else 0.0

    split_mode = effective_split["split_mode"]
    split_is_month_override = bool(effective_split["is_month_override"])
    couple_income_policy = settings.get("couple_income_policy") or "separate"
    eff_p1_inc_d = p1_inc_d
    eff_p2_inc_d = p2_inc_d
    if couple_income_policy == "split_pockets" and couple_inc_d > Decimal("0.00"):
        c_p1_pct, _ = _compute_split_percentages(
            split_mode, effective_split["custom_p1_pct"], p1_inc_d, p2_inc_d
        )
        c_p1_add, c_p2_add = _split_amount_decimal(couple_inc_d, c_p1_pct)
        eff_p1_inc_d += c_p1_add
        eff_p2_inc_d += c_p2_add

    split_p1_pct, split_p2_pct = _compute_split_percentages(
        split_mode, effective_split["custom_p1_pct"], eff_p1_inc_d, eff_p2_inc_d
    )

    # Divisao considerando split_override_p1_pct por lancamento compartilhado e politica offset_shared
    p1_shared_exp_d = Decimal("0.00")
    p2_shared_exp_d = Decimal("0.00")
    for e in expenses:
        if e["owner"] != "couple":
            continue
        amt_d = money_decimal(e["amount"])
        ov = e.get("split_override_p1_pct")
        item_pct = float(ov) if ov is not None else split_p1_pct
        s1, s2 = _split_amount_decimal(amt_d, item_pct)
        p1_shared_exp_d += s1
        p2_shared_exp_d += s2

    if couple_income_policy == "offset_shared" and couple_inc_d > Decimal("0.00"):
        net_shared_d = max(Decimal("0.00"), shared_exp_d - couple_inc_d)
        if shared_exp_d > Decimal("0.00"):
            ratio = net_shared_d / shared_exp_d
            p1_shared_exp_d = (p1_shared_exp_d * ratio).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            p2_shared_exp_d = (net_shared_d - p1_shared_exp_d).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    p1_total_out_d = p1_shared_exp_d + p1_pers_exp_d
    p2_total_out_d = p2_shared_exp_d + p2_pers_exp_d

    # Acerto do mes: compartilhadas (respeitando split_override_p1_pct) + individuais pagas pelo outro
    with db_session() as s_conn:
        month_settlements = fetch_settlements_for_month(s_conn, month)
        prev_settlements = fetch_settlements_before_month(s_conn, month)
        month_closure = fetch_closure(s_conn, month)

    shared_paid_by_p1_d = Decimal("0.00")
    shared_paid_by_p2_d = Decimal("0.00")
    net_p1_d = Decimal("0.00")
    for e in expenses:
        if not e["is_done"]:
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
                shared_paid_by_p1_d += amt_d
                net_p1_d += fair_p2
            else:
                shared_paid_by_p2_d += amt_d
                net_p1_d -= fair_p1
        elif e["owner"] == "p2" and payer == "p1":
            net_p1_d += amt_d
        elif e["owner"] == "p1" and payer == "p2":
            net_p1_d -= amt_d

    shared_paid_partners_d = shared_paid_by_p1_d + shared_paid_by_p2_d
    settled_this_month_net_p1_d = Decimal("0.00")
    for st in month_settlements:
        s_amt = money_decimal(st["amount"])
        if st["from_partner"] == "p2" and st["to_partner"] == "p1":
            settled_this_month_net_p1_d -= s_amt
        elif st["from_partner"] == "p1" and st["to_partner"] == "p2":
            settled_this_month_net_p1_d += s_amt

    settled_prev_net_p1_d = Decimal("0.00")
    for st in prev_settlements:
        s_amt = money_decimal(st["amount"])
        if st["from_partner"] == "p2" and st["to_partner"] == "p1":
            settled_prev_net_p1_d -= s_amt
        elif st["from_partner"] == "p1" and st["to_partner"] == "p2":
            settled_prev_net_p1_d += s_amt

    net_p1_after_pix_d = (net_p1_d + settled_this_month_net_p1_d).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if net_p1_after_pix_d > Decimal("0.00"):
        settlement_from = settings["partner2_name"]
        settlement_to = settings["partner1_name"]
        settlement_from_key = "p2"
        settlement_to_key = "p1"
        settlement_amount = float(net_p1_after_pix_d)
    elif net_p1_after_pix_d < Decimal("0.00"):
        settlement_from = settings["partner1_name"]
        settlement_to = settings["partner2_name"]
        settlement_from_key = "p1"
        settlement_to_key = "p2"
        settlement_amount = float(abs(net_p1_after_pix_d))
    else:
        settlement_from = ""
        settlement_to = ""
        settlement_from_key = ""
        settlement_to_key = ""
        settlement_amount = 0.0

    # Resumo de faturas de cartao no mes
    cards_map: dict[str, dict[str, Any]] = {}
    for e in expenses:
        if e["payment_method"] != "card":
            continue
        cname = e["card_name"].strip() or "Cartão sem nome"
        bucket = cards_map.setdefault(
            cname,
            {"name": cname, "total": Decimal("0.00"), "count": 0, "installment_count": 0},
        )
        bucket["total"] += money_decimal(e["amount"])
        bucket["count"] += 1
        if e["installment_total"]:
            bucket["installment_count"] += 1
    card_summaries = [
        {
            "name": v["name"],
            "total": float(v["total"]),
            "count": v["count"],
            "installment_count": v["installment_count"],
        }
        for v in sorted(cards_map.values(), key=lambda x: (-x["total"], x["name"].lower()))
    ]
    cards_total = float(sum((v["total"] for v in cards_map.values()), Decimal("0.00")))

    income_ref = max(total_income, 1.0)
    for group in (p1_incomes, p2_incomes, couple_incomes):
        for item in group:
            item["pct_income"] = (item["amount"] / total_income * 100.0) if total_income > 0 else 0.0
            item["flow_width"] = stroke_weight(item["amount"], income_ref, 2.5, 16.0)

    unassigned_paid_shared_count = sum(
        1
        for e in expenses
        if e["owner"] == "couple"
        and e["is_done"]
        and e.get("effective_paid_by") not in ("p1", "p2", "couple")
    )

    cat_meta_lookup = {c["name"].strip().lower(): c for c in raw_categories}
    budget_lookup_lower = {k.strip().lower(): (k, v) for k, v in category_budgets.items()}

    cat_map: dict[str, tuple[str, list[dict[str, Any]]]] = {}
    for item in expenses:
        raw_cat = (item["category"] or "").strip()
        key = raw_cat.lower()
        official_name = cat_meta_lookup[key]["name"] if key in cat_meta_lookup else raw_cat
        if key not in cat_map:
            cat_map[key] = (official_name, [item])
        else:
            cat_map[key][1].append(item)

    for cat_name, target_pct in category_budgets.items():
        key = cat_name.strip().lower()
        if target_pct > 0 and key not in cat_map:
            official_name = cat_meta_lookup[key]["name"] if key in cat_meta_lookup else cat_name.strip()
            cat_map[key] = (official_name, [])

    cat_to_macro_id = {c["name"].strip().lower(): c["macro_id"] for c in raw_categories}
    macro_id_filter: int | None = int(macro_filter) if macro_filter.isdigit() else None

    flow_ref = max(total_income, total_expenses, 1.0)
    expense_categories: list[dict[str, Any]] = []
    for idx_cat, (cat_key, (cat_name, items)) in enumerate(cat_map.items(), start=1):
        meta = cat_meta_lookup.get(cat_key)
        if macro_id_filter is not None and (not meta or meta.get("macro_id") != macro_id_filter):
            continue
        cat_total_d = sum((money_decimal(i["amount"]) for i in items), Decimal("0.00"))
        cat_total = float(cat_total_d)
        owners_set = {i["owner"] for i in items}
        if not items:
            owners_badge = "Sem gastos"
        elif len(owners_set) == 1:
            owners_badge = owner_label(next(iter(owners_set)), settings)
        else:
            owners_badge = "Misto"
        done_count = sum(1 for i in items if i["is_done"])
        for i in items:
            i["pct_income"] = (i["amount"] / total_income * 100.0) if total_income > 0 else 0.0
            i["pct_expenses"] = (i["amount"] / total_expenses * 100.0) if total_expenses > 0 else 0.0

        pct_income = (cat_total / total_income * 100.0) if total_income > 0 else 0.0
        pct_expenses = (cat_total / total_expenses * 100.0) if total_expenses > 0 else 0.0
        target_pair = budget_lookup_lower.get(cat_key)
        target_pct = float(target_pair[1]) if target_pair else 0.0
        bar_info = compute_budget_bar(
            cat_total, pct_income, target_pct, total_income, fallback_pct=pct_expenses
        )
        slug_unique = f"{slugify_ascii(cat_name)}-{idx_cat}"
        expense_categories.append(
            {
                "name": cat_name,
                "cat_key": cat_key,
                "slug": slug_unique,
                "macro_id": meta.get("macro_id") if meta else None,
                "macro_name": meta.get("macro_name") if meta else None,
                "macro_color": meta.get("macro_color") if meta else None,
                "total": cat_total,
                "pct_income": pct_income,
                "pct_expenses": pct_expenses,
                "entries": sorted(items, key=lambda x: (x["display_day"], -x["amount"])),
                "entry_count": len(items),
                "done_count": done_count,
                "all_done": bool(items) and done_count == len(items),
                "owners_badge": owners_badge,
                "flow_width": stroke_weight(
                    cat_total if cat_total > 0 else bar_info["target_amount"] * 0.35, flow_ref, 2.5, 18.0
                ),
                "target_pct": target_pct,
                "target_pct_input": fmt_pct_input(target_pct),
                "target_amount": bar_info["target_amount"],
                "budget_diff": bar_info["diff_amount"],
                "budget_status": bar_info["status"],
                "bar_fill_pct": bar_info["bar_fill_pct"],
                "target_marker_pct": bar_info["target_marker_pct"],
            }
        )
    expense_categories.sort(key=lambda c: (-c["total"], -c["target_pct"], c["name"].lower()))
    balance_flow_width = stroke_weight(max(balance, 0.0), flow_ref, 2.5, 18.0)

    # Objetivos com calculo de ritmo ate o prazo (due_month)
    goals: list[dict[str, Any]] = []
    for g in raw_goals:
        target_d = money_decimal(g["target_amount"])
        saved_d = money_decimal(g["current_saved"])
        monthly_d = money_decimal(g["monthly_this_month"])
        target_amt = float(target_d)
        current_saved = float(saved_d)
        monthly_amt = float(monthly_d)
        is_contrib = bool(g["is_contributed"])
        saved_pct_real = (current_saved / target_amt * 100.0) if target_amt > 0 else 0.0
        saved_pct_bar = min(100.0, max(0.0, saved_pct_real))
        extra_amt = 0.0 if is_contrib else monthly_amt
        extra_pct_bar = min(100.0 - saved_pct_bar, (extra_amt / target_amt * 100.0) if target_amt > 0 else 0.0)
        remaining_d = max(Decimal("0.00"), target_d - saved_d)
        remaining = float(remaining_d)

        if remaining_d <= Decimal("0.00"):
            eta_label = "Meta atingida"
            months_needed = 0
        elif monthly_amt > 0:
            months_needed = math.ceil(remaining / monthly_amt)
            eta_month_code = shift_month(month, max(0, months_needed - (1 if not is_contrib else 0)))
            m_word = "mês" if months_needed == 1 else "meses"
            eta_label = f"~{months_needed} {m_word} ({month_label_short(eta_month_code)})"
        else:
            months_needed = None
            eta_label = "Defina um aporte mensal"

        due_month = g.get("due_month") or ""
        due_label = month_label_short(due_month) if due_month else ""
        pace_status = "none"
        pace_label = ""
        required_monthly = 0.0
        if due_month and remaining_d > Decimal("0.00"):
            diff_m = month_diff(month, due_month)
            months_left = diff_m + (0 if is_contrib else 1)
            if months_left <= 0:
                pace_status = "overdue"
                pace_label = f"Prazo venceu em {due_label}"
            else:
                req_d = (remaining_d / Decimal(months_left)).quantize(Decimal("0.01"), rounding=ROUND_CEILING)
                required_monthly = float(req_d)
                if monthly_d >= req_d:
                    pace_status = "on_track"
                    pace_label = f"No prazo ({months_left} mês(es) até {due_label})"
                else:
                    gap = float(req_d - monthly_d)
                    pace_status = "behind"
                    pace_label = f"Precisa {format_brl(required_monthly)}/mês (+{format_brl(gap)})"

        goals.append(
            {
                **g,
                "owner_label": owner_label(g["owner"], settings),
                "saved_pct_real": saved_pct_real,
                "saved_pct_bar": saved_pct_bar,
                "extra_pct_bar": extra_pct_bar,
                "remaining": remaining,
                "is_reached": remaining_d <= Decimal("0.00"),
                "months_needed": months_needed,
                "eta_label": eta_label,
                "due_label": due_label,
                "pace_status": pace_status,
                "pace_label": pace_label,
                "required_monthly": required_monthly,
                "monthly_input": amount_to_input(monthly_amt),
                "pct_income": (monthly_amt / total_income * 100.0) if total_income > 0 else 0.0,
            }
        )

    goals_monthly_d = sum((money_decimal(g["monthly_this_month"]) for g in goals), Decimal("0.00"))
    goals_contrib_d = sum((money_decimal(g["monthly_this_month"]) for g in goals if g["is_contributed"]), Decimal("0.00"))
    goals_saved_d = sum((money_decimal(g["current_saved"]) for g in goals), Decimal("0.00"))
    goals_target_d = sum((money_decimal(g["target_amount"]) for g in goals), Decimal("0.00"))

    goals_monthly_total = float(goals_monthly_d)
    goals_contributed_total = float(goals_contrib_d)
    goals_saved_overall = float(goals_saved_d)
    goals_target_overall = float(goals_target_d)
    goals_overall_pct = (goals_saved_overall / goals_target_overall * 100.0) if goals_target_overall > 0 else 0.0
    goals_pct_income = (goals_monthly_total / total_income * 100.0) if total_income > 0 else 0.0
    free_after_goals_d = balance_d - goals_monthly_d
    free_after_goals = float(free_after_goals_d)
    free_after_goals_pct = (free_after_goals / total_income * 100.0) if total_income > 0 else 0.0
    goals_surplus_pct = (goals_monthly_total / balance * 100.0) if balance > 0 else 0.0
    goals_flow_width = stroke_weight(goals_monthly_total, flow_ref, 2.5, 18.0)
    free_flow_width = stroke_weight(max(free_after_goals, 0.0), flow_ref, 2.5, 18.0)
    goals_done_count = sum(1 for g in goals if g["is_contributed"])

    shared_goals_d = sum((money_decimal(g["monthly_this_month"]) for g in goals if g["owner"] == "couple"), Decimal("0.00"))
    p1_pers_goals_d = sum((money_decimal(g["monthly_this_month"]) for g in goals if g["owner"] == "p1"), Decimal("0.00"))
    p2_pers_goals_d = sum((money_decimal(g["monthly_this_month"]) for g in goals if g["owner"] == "p2"), Decimal("0.00"))
    p1_shared_goals_d, p2_shared_goals_d = _split_amount_decimal(shared_goals_d, split_p1_pct)
    p1_total_goals_d = p1_shared_goals_d + p1_pers_goals_d
    p2_total_goals_d = p2_shared_goals_d + p2_pers_goals_d
    p1_commit_d = p1_total_out_d + p1_total_goals_d
    p2_commit_d = p2_total_out_d + p2_total_goals_d
    p1_final_d = eff_p1_inc_d - p1_commit_d
    p2_final_d = eff_p2_inc_d - p2_commit_d
    p1_final_pct = float(p1_final_d / eff_p1_inc_d * Decimal("100")) if eff_p1_inc_d > 0 else 0.0
    p2_final_pct = float(p2_final_d / eff_p2_inc_d * Decimal("100")) if eff_p2_inc_d > 0 else 0.0
    fun_money_pct = float(settings.get("fun_money_pct") or 0.0)
    fun_money_each_d = (
        (max(Decimal("0.00"), free_after_goals_d) * Decimal(str(fun_money_pct)) / Decimal("200")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        if fun_money_pct > 0
        else Decimal("0.00")
    )

    if split_mode == "equal":
        split_rule_label = "Meio a meio (50% / 50%)"
    elif split_mode == "custom":
        split_rule_label = f"Manual ({format_pct(split_p1_pct)} / {format_pct(split_p2_pct)})"
    else:
        split_rule_label = f"Proporcional à renda ({format_pct(split_p1_pct)} / {format_pct(split_p2_pct)})"

    goals_target_pct = float(settings.get("goals_target_pct") or 0.0)
    goals_bar = compute_budget_bar(goals_monthly_total, goals_pct_income, goals_target_pct, total_income)
    budgets_cat_pct_sum = round(sum(v for v in category_budgets.values() if v > 0), 1)
    budgets_total_pct = round(budgets_cat_pct_sum + goals_target_pct, 1)
    budgets_remaining_pct = round(100.0 - budgets_total_pct, 1)
    budgets_total_amount = round(total_income * budgets_total_pct / 100.0, 2) if total_income > 0 else 0.0

    # Macrocategorias e categorias gerenciaveis
    cat_month_totals: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
    cat_month_counts: dict[str, int] = defaultdict(int)
    for item in expenses:
        key = item["category"].strip().lower()
        cat_month_totals[key] += money_decimal(item["amount"])
        cat_month_counts[key] += 1

    managed_categories: list[dict[str, Any]] = []
    for c in raw_categories:
        ckey = c["name"].strip().lower()
        m_total = float(cat_month_totals.get(ckey, Decimal("0.00")))
        m_pct = (m_total / total_income * 100.0) if total_income > 0 else 0.0
        t_pct = float(c["target_pct"] or 0.0)
        t_amt = round(total_income * t_pct / 100.0, 2) if (t_pct > 0 and total_income > 0) else 0.0
        managed_categories.append(
            {
                **c,
                "target_pct": t_pct,
                "target_pct_input": fmt_pct_input(t_pct),
                "target_amount": t_amt,
                "month_total": m_total,
                "month_pct_income": m_pct,
                "month_entry_count": cat_month_counts.get(ckey, 0),
                "all_entry_count": entry_counts_all.get(ckey, 0),
            }
        )

    by_macro: dict[int, list[dict[str, Any]]] = defaultdict(list)
    ungrouped_categories: list[dict[str, Any]] = []
    for mc in managed_categories:
        if mc["macro_id"] is not None:
            by_macro[int(mc["macro_id"])].append(mc)
        else:
            ungrouped_categories.append(mc)

    macro_groups: list[dict[str, Any]] = []
    for m in raw_macros:
        mid = int(m["id"])
        children = by_macro.get(mid, [])
        children_total_d = sum((money_decimal(ch["month_total"]) for ch in children), Decimal("0.00"))
        children_target_sum = round(sum(ch["target_pct"] for ch in children), 1)
        actual_total_d = children_total_d + (goals_monthly_d if m["includes_goals"] else Decimal("0.00"))
        actual_total = float(actual_total_d)
        actual_pct_income = (actual_total / total_income * 100.0) if total_income > 0 else 0.0
        t_pct = float(m["target_pct"] or 0.0)
        bar_info = compute_budget_bar(actual_total, actual_pct_income, t_pct, total_income)
        macro_groups.append(
            {
                **m,
                "target_pct": t_pct,
                "target_pct_input": fmt_pct_input(t_pct),
                "target_amount": bar_info["target_amount"],
                "actual_total": actual_total,
                "actual_pct_income": actual_pct_income,
                "diff_amount": bar_info["diff_amount"],
                "status": bar_info["status"],
                "bar_fill_pct": bar_info["bar_fill_pct"],
                "target_marker_pct": bar_info["target_marker_pct"],
                "children": children,
                "children_count": len(children),
                "children_target_sum": children_target_sum,
                "children_over_macro": (t_pct > 0 and children_target_sum > t_pct + 0.05),
            }
        )

    macros_total_target_pct = round(sum(mg["target_pct"] for mg in macro_groups), 1)
    macros_remaining_pct = round(100.0 - macros_total_target_pct, 1)
    macros_total_target_amount = round(total_income * macros_total_target_pct / 100.0, 2) if total_income > 0 else 0.0

    weeks, by_day, insights = build_calendar_data(
        month,
        entries,
        filter_mode,
        macro_filter=macro_filter,
        status_filter=status_filter,
        search_q=search_q,
        cat_to_macro_id=cat_to_macro_id,
    )
    selected_date_obj = date(year, mon, selected_day)
    selected_day_items = by_day.get(selected_day, [])
    selected_day_all_items = [e for e in entries if e["display_day"] == selected_day]
    selected_day_income = float(
        sum((money_decimal(e["amount"]) for e in selected_day_items if e["kind"] == "income"), Decimal("0.00"))
    )
    selected_day_expense = float(
        sum((money_decimal(e["amount"]) for e in selected_day_items if e["kind"] == "expense"), Decimal("0.00"))
    )
    selected_day_hidden_count = max(0, len(selected_day_all_items) - len(selected_day_items))

    upcoming_pending = [
        e for e in sorted(entries, key=lambda x: (x["display_day"], x["kind"] == "income"))
        if not e["is_done"]
    ]
    if today.year == year and today.month == mon:
        upcoming_pending = [e for e in upcoming_pending if e["display_day"] >= today.day] + [
            e for e in upcoming_pending if e["display_day"] < today.day
        ]
    upcoming_pending = upcoming_pending[:5]

    done_income_total = float(
        sum((money_decimal(e["amount"]) for e in incomes if e["is_done"]), Decimal("0.00"))
    )
    done_expense_total = float(
        sum((money_decimal(e["amount"]) for e in expenses if e["is_done"]), Decimal("0.00"))
    )

    return {
        "month": month,
        "month_label": month_label(month),
        "month_label_short": month_label_short(month),
        "prev_month": shift_month(month, -1),
        "next_month": shift_month(month, 1),
        "current_month": current_month_str(),
        "is_current_month": month == current_month_str(),
        "last_day": last_day,
        "filter_mode": filter_mode,
        "macro_filter": macro_filter,
        "status_filter": status_filter,
        "search_q": search_q,
        "db_in_onedrive": config.is_onedrive_path(),
        "db_filename": config.DB_PATH.name,
        "active_tab": "financas",
        "show_month_nav": True,
        "enabled_modules": parse_enabled_modules(settings.get("enabled_modules_json")),
        "alerts_count": count_active_alerts(month),
        **cust_ctx,
        "history_months": history_months,
        "unassigned_paid_shared_count": unassigned_paid_shared_count,
        "global_notice": "",
        "settings": settings,
        "month_closure": month_closure,
        "month_settlements": month_settlements,
        "settlement_from_key": settlement_from_key,
        "settlement_to_key": settlement_to_key,
        "settlement_prev_net_p1": float(settled_prev_net_p1_d),
        "couple_income_policy": couple_income_policy,
        "split_is_month_override": split_is_month_override,
        "entries": entries,
        "has_any_entry": bool(entries),
        "p1_incomes": p1_incomes,
        "p2_incomes": p2_incomes,
        "couple_incomes": couple_incomes,
        "p1_income_total": p1_income_total,
        "p2_income_total": p2_income_total,
        "couple_income_total": couple_income_total,
        "p1_income_pct": p1_income_pct,
        "p2_income_pct": p2_income_pct,
        "couple_income_pct": couple_income_pct,
        "total_income": total_income,
        "total_expenses": total_expenses,
        "shared_expenses": shared_expenses,
        "p1_personal_expenses": p1_personal_expenses,
        "p2_personal_expenses": p2_personal_expenses,
        "expenses_pct_income": expenses_pct_income,
        "balance": balance,
        "balance_pct_income": balance_pct_income,
        "balance_flow_width": balance_flow_width,
        "shared_paid_by_p1": float(shared_paid_by_p1_d),
        "shared_paid_by_p2": float(shared_paid_by_p2_d),
        "shared_paid_partners": float(shared_paid_partners_d),
        "settlement_from": settlement_from,
        "settlement_to": settlement_to,
        "settlement_amount": settlement_amount,
        "card_summaries": card_summaries,
        "cards_total": cards_total,
        "goals": goals,
        "has_any_goal": bool(goals),
        "goals_count": len(goals),
        "goals_done_count": goals_done_count,
        "goals_monthly_total": goals_monthly_total,
        "goals_contributed_total": goals_contributed_total,
        "goals_saved_overall": goals_saved_overall,
        "goals_target_overall": goals_target_overall,
        "goals_overall_pct": goals_overall_pct,
        "pomar_svg": build_pomar_svg_spec(goals_overall_pct) if goals else None,
        "goals_pct_income": goals_pct_income,
        "goals_surplus_pct": goals_surplus_pct,
        "goals_flow_width": goals_flow_width,
        "free_after_goals": free_after_goals,
        "free_after_goals_pct": free_after_goals_pct,
        "free_flow_width": free_flow_width,
        "goal_errors": {},
        "split_mode": split_mode,
        "split_p1_pct": split_p1_pct,
        "split_p2_pct": split_p2_pct,
        "p1_shared_share": float(p1_shared_exp_d),
        "p2_shared_share": float(p2_shared_exp_d),
        "p1_total_out": float(p1_total_out_d),
        "p2_total_out": float(p2_total_out_d),
        "p1_leftover": float(p1_inc_d - p1_total_out_d),
        "p2_leftover": float(p2_inc_d - p2_total_out_d),
        "shared_goals_monthly": float(shared_goals_d),
        "p1_shared_goals_share": float(p1_shared_goals_d),
        "p2_shared_goals_share": float(p2_shared_goals_d),
        "p1_personal_goals": float(p1_pers_goals_d),
        "p2_personal_goals": float(p2_pers_goals_d),
        "p1_total_goals": float(p1_total_goals_d),
        "p2_total_goals": float(p2_total_goals_d),
        "p1_total_commitment": float(p1_commit_d),
        "p2_total_commitment": float(p2_commit_d),
        "p1_final_leftover": float(p1_final_d),
        "p2_final_leftover": float(p2_final_d),
        "p1_final_pct": p1_final_pct,
        "p2_final_pct": p2_final_pct,
        "fun_money_each": float(fun_money_each_d),
        "fun_money_pct": fun_money_pct,
        "split_rule_label": split_rule_label,
        "category_budgets": category_budgets,
        "goals_target_pct": goals_target_pct,
        "goals_target_amount": goals_bar["target_amount"],
        "goals_budget_diff": goals_bar["diff_amount"],
        "goals_budget_status": goals_bar["status"],
        "budgets_cat_pct_sum": budgets_cat_pct_sum,
        "budgets_total_pct": budgets_total_pct,
        "budgets_remaining_pct": budgets_remaining_pct,
        "budgets_total_amount": budgets_total_amount,
        "has_any_budget": budgets_total_pct > 0,
        "cat_budget_errors": {},
        **notes_ctx,
        "macro_groups": macro_groups,
        "managed_categories": managed_categories,
        "ungrouped_categories": ungrouped_categories,
        "has_any_macro": bool(macro_groups),
        "macros_total_target_pct": macros_total_target_pct,
        "macros_remaining_pct": macros_remaining_pct,
        "macros_total_target_amount": macros_total_target_amount,
        "cat_error": "",
        "cat_notice": "",
        "p1_flow_width": stroke_weight(p1_income_total, income_ref, 3.0, 20.0),
        "p2_flow_width": stroke_weight(p2_income_total, income_ref, 3.0, 20.0),
        "couple_inc_flow_width": stroke_weight(couple_income_total, income_ref, 2.5, 16.0),
        "expense_categories": expense_categories,
        "done_income_total": done_income_total,
        "done_expense_total": done_expense_total,
        "done_income_count": sum(1 for e in incomes if e["is_done"]),
        "income_count": len(incomes),
        "done_expense_count": sum(1 for e in expenses if e["is_done"]),
        "expense_count": len(expenses),
        "weekdays_short": WEEKDAYS_SHORT,
        "weeks": weeks,
        "insights": insights,
        "selected_day": selected_day,
        "selected_day_label": f"{selected_day:02d} de {MONTH_NAMES[mon]} ({WEEKDAYS_FULL[selected_date_obj.weekday()]})",
        "selected_day_items": selected_day_items,
        "selected_day_all_items": selected_day_all_items,
        "selected_day_income": selected_day_income,
        "selected_day_expense": selected_day_expense,
        "selected_day_hidden_count": selected_day_hidden_count,
        "upcoming_pending": upcoming_pending,
        "history": history,
    }
