from __future__ import annotations

import calendar
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from core.config import MONTH_NAMES_SHORT
from repositories.connection import db_session
from repositories.entries import fetch_entries_in_range, fetch_entry_months_in_range
from repositories.seasonal import list_seasonal_events
from repositories.settings import get_settings
from services.formatting import (
    effective_day,
    format_brl_compact,
    money_decimal,
    shift_month,
)

VALID_HORIZONS = (30, 90, 180, 365)
VALID_SCENARIOS = ("fixed", "real")


def _short_date_label(d: date) -> str:
    return f"{d.day:02d}/{MONTH_NAMES_SHORT[d.month]}"


def _compute_liquid_opening_balance(conn) -> tuple[Decimal, bool]:
    has_table = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'accounts'"
    ).fetchone()
    if not has_table:
        return Decimal("0.00"), False
    rows = conn.execute(
        """
        SELECT initial_balance, reconciled_balance
        FROM accounts
        WHERE is_liquid = 1 AND is_archived = 0
        """
    ).fetchall()
    if not rows:
        return Decimal("0.00"), False
    total = Decimal("0.00")
    for r in rows:
        bal = r["reconciled_balance"] if r["reconciled_balance"] is not None else r["initial_balance"]
        total += money_decimal(bal)
    return total, True


def _compute_recent_variable_monthly_avg(conn, start_month: str) -> Decimal:
    prev_months = [shift_month(start_month, -3), shift_month(start_month, -2), shift_month(start_month, -1)]
    rows = conn.execute(
        """
        SELECT e.id, e.start_month, e.amount, em.actual_amount, COALESCE(em.is_skipped, 0) AS is_skipped
        FROM entries e
        LEFT JOIN entry_months em ON em.entry_id = e.id AND em.month = e.start_month
        WHERE e.kind = 'expense'
          AND e.is_recurring = 0
          AND e.start_month IN (?, ?, ?)
        """,
        tuple(prev_months),
    ).fetchall()
    if not rows:
        return Decimal("0.00")
    months_seen: set[str] = set()
    total = Decimal("0.00")
    for r in rows:
        if r["is_skipped"]:
            continue
        months_seen.add(str(r["start_month"]))
        amt = money_decimal(r["actual_amount"]) if r["actual_amount"] is not None else money_decimal(r["amount"])
        total += amt
    if not months_seen or total <= Decimal("0.00"):
        return Decimal("0.00")
    divisor = Decimal(str(len(months_seen)))
    return (total / divisor).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def build_cashflow_projection(
    start_date: date | None = None,
    days: int = 90,
    scenario: str = "real",
) -> dict[str, Any]:
    horizon = int(days) if int(days) in VALID_HORIZONS else 90
    scen = scenario if scenario in VALID_SCENARIOS else "real"
    start = start_date or date.today()
    end = start + timedelta(days=horizon - 1)
    start_month = f"{start.year:04d}-{start.month:02d}"
    end_month = f"{end.year:04d}-{end.month:02d}"

    with db_session() as conn:
        st = get_settings(conn)
        safety_floor = max(Decimal("0.00"), money_decimal(st.get("cash_safety_floor") or 0))
        opening_balance, has_liquid_accounts = _compute_liquid_opening_balance(conn)
        entries = fetch_entries_in_range(conn, start_month, end_month)
        em_map = fetch_entry_months_in_range(conn, start_month, end_month)
        seasonal_events = list_seasonal_events(conn, active_only=True)
        var_monthly_avg = _compute_recent_variable_monthly_avg(conn, start_month) if scen == "real" else Decimal("0.00")

    daily_events: dict[date, list[tuple[str, Decimal, str]]] = {}
    planned_var_by_month: dict[str, Decimal] = {}

    def _add_event(ev_date: date, kind: str, amt: Decimal, label: str) -> None:
        if ev_date < start or ev_date > end or amt <= Decimal("0.00"):
            return
        daily_events.setdefault(ev_date, []).append((kind, amt, label))

    months_in_range: list[str] = []
    cursor_m = start_month
    while cursor_m <= end_month:
        months_in_range.append(cursor_m)
        cursor_m = shift_month(cursor_m, 1)

    for e in entries:
        eid = int(e["id"])
        is_rec = bool(e["is_recurring"])
        if scen == "fixed" and not is_rec:
            continue
        kind = str(e["kind"])
        title = str(e["title"])
        due_day = int(e["due_day"])
        e_start = str(e["start_month"])
        e_end = (e.get("end_month") or "").strip() or None
        base_amt = money_decimal(e["amount"])

        for m in months_in_range:
            if not is_rec and m != e_start:
                continue
            if is_rec and (m < e_start or (e_end is not None and m > e_end)):
                continue
            em = em_map.get((eid, m))
            if em and em["is_skipped"]:
                continue
            eff_d = effective_day(due_day, m)
            y, mo = map(int, m.split("-"))
            ev_date = date(y, mo, eff_d)
            if ev_date < start or ev_date > end:
                continue
            amt = money_decimal(em["actual_amount"]) if (em and em.get("actual_amount") is not None) else base_amt
            _add_event(ev_date, kind, amt, title)
            if kind == "expense" and not is_rec:
                planned_var_by_month[m] = planned_var_by_month.get(m, Decimal("0.00")) + amt

    for sev in seasonal_events:
        due_month_num = int(sev["due_month_num"])
        sev_amt = money_decimal(sev["annual_amount"])
        sev_kind = str(sev["kind"])
        sev_title = str(sev["title"])
        for m in months_in_range:
            y, mo = map(int, m.split("-"))
            if mo != due_month_num:
                continue
            last_d = calendar.monthrange(y, mo)[1]
            target_d = min(10, last_d) if sev_kind == "income" else min(15, last_d)
            ev_date = date(y, mo, target_d)
            _add_event(ev_date, sev_kind, sev_amt, f"{sev_title} (sazonal)")

    # Se cenario realista e houver media historica de variaveis, aplica apenas o excedente nao planejado
    daily_var_extra: dict[str, Decimal] = {}
    if scen == "real" and var_monthly_avg > Decimal("0.00"):
        for m in months_in_range:
            y, mo = map(int, m.split("-"))
            days_in_m = calendar.monthrange(y, mo)[1]
            planned = planned_var_by_month.get(m, Decimal("0.00"))
            gap = max(Decimal("0.00"), var_monthly_avg - planned)
            if gap > Decimal("0.00"):
                daily_var_extra[m] = (gap / Decimal(str(days_in_m))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    balance = opening_balance
    total_inflow = Decimal("0.00")
    total_outflow = Decimal("0.00")
    min_balance = balance
    min_date = start
    max_balance = balance
    max_date = start
    first_negative_date: date | None = None
    points: list[dict[str, Any]] = []
    event_markers: list[dict[str, Any]] = []

    for offset in range(horizon):
        cur_date = start + timedelta(days=offset)
        cur_month = f"{cur_date.year:04d}-{cur_date.month:02d}"
        day_in = Decimal("0.00")
        day_out = Decimal("0.00")
        labels_today: list[str] = []

        for kind, amt, label in daily_events.get(cur_date, ()):
            if kind == "income":
                day_in += amt
            else:
                day_out += amt
            labels_today.append(label)

        extra_var = daily_var_extra.get(cur_month, Decimal("0.00"))
        if extra_var > Decimal("0.00"):
            day_out += extra_var

        balance = (balance + day_in - day_out).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        total_inflow += day_in
        total_outflow += day_out

        if balance < min_balance:
            min_balance = balance
            min_date = cur_date
        if balance > max_balance:
            max_balance = balance
            max_date = cur_date
        if first_negative_date is None and balance < Decimal("0.00"):
            first_negative_date = cur_date

        pt = {
            "index": offset,
            "date": cur_date.isoformat(),
            "date_label": _short_date_label(cur_date),
            "inflow": float(day_in),
            "outflow": float(day_out),
            "balance": float(balance),
            "labels": labels_today,
        }
        points.append(pt)
        if day_out >= Decimal("500.00") or (labels_today and "sazonal" in " ".join(labels_today)):
            event_markers.append(
                {
                    "index": offset,
                    "date": cur_date.isoformat(),
                    "date_label": _short_date_label(cur_date),
                    "balance": float(balance),
                    "label": labels_today[0] if labels_today else "Saída relevante",
                }
            )

    below_zero = min_balance < Decimal("0.00")
    below_floor = safety_floor > Decimal("0.00") and min_balance < safety_floor

    # Geometria SVG responsiva (viewBox fixo 760 x 220)
    width = 760.0
    height = 220.0
    pad_l = 66.0
    pad_r = 22.0
    pad_t = 22.0
    pad_b = 34.0
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b

    y_vals = [float(p["balance"]) for p in points]
    y_vals.append(float(opening_balance))
    if safety_floor > Decimal("0.00"):
        y_vals.append(float(safety_floor))
    if below_zero:
        y_vals.append(0.0)

    y_min = min(y_vals)
    y_max = max(y_vals)
    if abs(y_max - y_min) < 1.0:
        y_min -= 100.0
        y_max += 100.0
    else:
        span = y_max - y_min
        y_min -= span * 0.1
        y_max += span * 0.1

    def _x_at(idx: int) -> float:
        if horizon <= 1:
            return pad_l + plot_w / 2.0
        return pad_l + (idx / (horizon - 1)) * plot_w

    def _y_at(val: float) -> float:
        ratio = (val - y_min) / (y_max - y_min)
        return pad_t + (1.0 - ratio) * plot_h

    coords = [(_x_at(p["index"]), _y_at(p["balance"])) for p in points]
    line_parts = [f"{'M' if i == 0 else 'L'} {cx:.1f} {cy:.1f}" for i, (cx, cy) in enumerate(coords)]
    svg_line_path = " ".join(line_parts)

    baseline_val = 0.0 if (y_min <= 0.0 <= y_max) else y_min
    baseline_y = _y_at(baseline_val)
    if coords:
        svg_area_path = (
            f"{svg_line_path} L {coords[-1][0]:.1f} {baseline_y:.1f} "
            f"L {coords[0][0]:.1f} {baseline_y:.1f} Z"
        )
    else:
        svg_area_path = ""

    svg_zero_y = round(_y_at(0.0), 1) if (y_min <= 0.0 <= y_max) else None
    svg_floor_y = (
        round(_y_at(float(safety_floor)), 1)
        if (safety_floor > Decimal("0.00") and y_min <= float(safety_floor) <= y_max)
        else None
    )

    min_idx = next((p["index"] for p in points if p["date"] == min_date.isoformat()), 0)
    svg_min_point = {
        "x": round(_x_at(min_idx), 1),
        "y": round(_y_at(float(min_balance)), 1),
        "balance": float(min_balance),
        "date": min_date.isoformat(),
        "date_label": _short_date_label(min_date),
    }

    svg_critical_points: list[dict[str, Any]] = []
    seen_indices: set[int] = {min_idx}
    for mk in event_markers[:4]:
        if mk["index"] in seen_indices:
            continue
        seen_indices.add(mk["index"])
        svg_critical_points.append(
            {
                "x": round(_x_at(mk["index"]), 1),
                "y": round(_y_at(mk["balance"]), 1),
                "balance": mk["balance"],
                "date": mk["date"],
                "date_label": mk["date_label"],
                "label": mk["label"],
            }
        )

    svg_y_ticks: list[dict[str, Any]] = []
    for step in range(4):
        val = y_min + (y_max - y_min) * (step / 3.0)
        svg_y_ticks.append(
            {
                "y": round(_y_at(val), 1),
                "label": format_brl_compact(val),
            }
        )

    svg_x_ticks: list[dict[str, Any]] = []
    x_count = min(5, horizon)
    if x_count > 1:
        for step in range(x_count):
            idx = round((horizon - 1) * (step / (x_count - 1)))
            svg_x_ticks.append(
                {
                    "x": round(_x_at(idx), 1),
                    "label": points[idx]["date_label"],
                }
            )

    return {
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "start_label": _short_date_label(start),
        "end_label": _short_date_label(end),
        "days": horizon,
        "scenario": scen,
        "scenario_label": "Só fixos" if scen == "fixed" else "Realista",
        "has_liquid_accounts": has_liquid_accounts,
        "opening_balance": float(opening_balance),
        "end_balance": float(balance),
        "total_inflow": float(total_inflow),
        "total_outflow": float(total_outflow),
        "min_balance": float(min_balance),
        "min_date": min_date.isoformat(),
        "min_date_label": _short_date_label(min_date),
        "max_balance": float(max_balance),
        "max_date": max_date.isoformat(),
        "max_date_label": _short_date_label(max_date),
        "below_zero": below_zero,
        "below_floor": below_floor,
        "first_negative_date": first_negative_date.isoformat() if first_negative_date else None,
        "first_negative_label": _short_date_label(first_negative_date) if first_negative_date else "",
        "safety_floor": float(safety_floor),
        "variable_monthly_avg": float(var_monthly_avg),
        "points": points,
        "svg_width": int(width),
        "svg_height": int(height),
        "svg_pad_l": int(pad_l),
        "svg_pad_r": int(pad_r),
        "svg_line_path": svg_line_path,
        "svg_area_path": svg_area_path,
        "svg_zero_y": svg_zero_y,
        "svg_floor_y": svg_floor_y,
        "svg_baseline_y": round(baseline_y, 1),
        "svg_min_point": svg_min_point,
        "svg_critical_points": svg_critical_points,
        "svg_y_ticks": svg_y_ticks,
        "svg_x_ticks": svg_x_ticks,
    }
