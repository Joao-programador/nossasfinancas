from __future__ import annotations

import calendar
import sqlite3
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from repositories.categories import fetch_categories, fetch_macros
from repositories.closures import fetch_all_closures
from repositories.entries import fetch_entries_for_month
from repositories.goals import fetch_goals_for_month
from repositories.notes import fetch_notes
from repositories.settings import get_effective_split, get_settings
from services.formatting import (
    effective_day,
    format_brl_compact,
    money_decimal,
    month_label_short,
    shift_month,
    valid_month,
)
from services.intelligence import _build_category_essential_map, _is_essential_category, build_pomar_svg_spec

MOOD_LABELS = {
    "light": "Leve",
    "balanced": "Equilibrado",
    "tight": "Apertado",
    "stressed": "Pesado",
}

FLOW_PALETTE = {
    "green": "#2b8a65",
    "rose": "#d45b84",
    "red": "#ce4254",
    "amber": "#c77d2e",
}


def _short_label(text: str, max_len: int = 18) -> str:
    clean = str(text or "").strip()
    if len(clean) <= max_len:
        return clean
    return clean[: max_len - 1].rstrip() + "."


def _split_pcts(mode: str, custom_p1_pct: float, p1_inc: Decimal, p2_inc: Decimal) -> tuple[float, float]:
    if mode == "equal":
        p1_pct = 50.0
    elif mode == "custom":
        p1_pct = round(max(0.0, min(100.0, float(custom_p1_pct))), 1)
    else:
        base = p1_inc + p2_inc
        p1_pct = round(float(p1_inc / base * Decimal("100")), 1) if base > Decimal("0.00") else 50.0
    return p1_pct, round(100.0 - p1_pct, 1)


def _bezier_ribbon(
    x1: float,
    y1_top: float,
    y1_bot: float,
    x2: float,
    y2_top: float,
    y2_bot: float,
) -> str:
    mx = round((x1 + x2) / 2.0, 1)
    return (
        f"M {x1:.1f} {y1_top:.1f} "
        f"C {mx:.1f} {y1_top:.1f}, {mx:.1f} {y2_top:.1f}, {x2:.1f} {y2_top:.1f} "
        f"L {x2:.1f} {y2_bot:.1f} "
        f"C {mx:.1f} {y2_bot:.1f}, {mx:.1f} {y1_bot:.1f}, {x1:.1f} {y1_bot:.1f} Z"
    )


def build_sankey_svg(conn: sqlite3.Connection, month: str, span_months: int = 12) -> dict[str, Any]:
    target = valid_month(month)
    span = 1 if span_months <= 1 else (6 if span_months == 6 else (3 if span_months == 3 else 12))
    months = [shift_month(target, -i) for i in range(span - 1, -1, -1)]

    settings = get_settings(conn)
    macros = fetch_macros(conn)
    categories = fetch_categories(conn)
    macro_by_id = {int(m["id"]): m for m in macros}
    cat_to_macro: dict[str, dict[str, Any] | None] = {}
    for c in categories:
        mid = c.get("macro_id")
        cat_to_macro[str(c["name"]).strip().lower()] = macro_by_id.get(int(mid)) if mid else None

    inc_by_source: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
    exp_by_macro: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
    macro_colors: dict[str, str] = {}
    exp_by_cat: dict[tuple[str, str], Decimal] = defaultdict(lambda: Decimal("0.00"))
    goals_total = Decimal("0.00")

    for m in months:
        entries = fetch_entries_for_month(conn, m)
        for e in entries:
            amt = money_decimal(e["amount"])
            if e["kind"] == "income":
                owner = e.get("owner")
                if owner == "p1":
                    src = settings["partner1_name"]
                elif owner == "p2":
                    src = settings["partner2_name"]
                else:
                    src = "Renda do casal"
                inc_by_source[src] += amt
            else:
                cat_name = str(e.get("category") or "Outros").strip() or "Outros"
                m_obj = cat_to_macro.get(cat_name.lower())
                if m_obj:
                    m_name = str(m_obj["name"])
                    macro_colors[m_name] = FLOW_PALETTE.get(str(m_obj.get("color_key") or "rose"), "#d45b84")
                else:
                    m_name = "Sem macro"
                    macro_colors[m_name] = "#c77d2e"
                exp_by_macro[m_name] += amt
                exp_by_cat[(m_name, cat_name)] += amt

        m_goals = fetch_goals_for_month(conn, m)
        for g in m_goals:
            goals_total += money_decimal(g.get("monthly_this_month"))

    total_income = sum(inc_by_source.values(), Decimal("0.00"))
    total_exp = sum(exp_by_macro.values(), Decimal("0.00"))
    free_total = max(Decimal("0.00"), total_income - total_exp - goals_total)

    if total_income <= Decimal("0.00") and total_exp <= Decimal("0.00"):
        return {
            "has_data": False,
            "span_months": span,
            "width": 760,
            "height": 300,
            "nodes": [],
            "links": [],
            "total_income": 0.0,
            "total_expenses": 0.0,
            "total_goals": 0.0,
            "total_free": 0.0,
        }

    # Agrupa categorias menores em "Outras" para manter legibilidade (max 8)
    cat_sorted = sorted(exp_by_cat.items(), key=lambda kv: kv[1], reverse=True)
    top_cats = cat_sorted[:7]
    rest_cats = cat_sorted[7:]
    if rest_cats:
        rest_sum = sum((v for _, v in rest_cats), Decimal("0.00"))
        if rest_sum > Decimal("0.00"):
            top_cats.append((("Outras", "Outras categorias"), rest_sum))

    # Colunas: 0 = Rendas, 1 = Macrocategorias, 2 = Categorias, 3 = Objetivos/Livre
    width = 820.0
    height = 360.0
    pad_top = 24.0
    pad_bot = 24.0
    usable_h = height - pad_top - pad_bot
    node_w = 14.0
    col_x = [110.0, 300.0, 500.0, 690.0]

    total_ref = max(total_income, total_exp + goals_total + free_total, Decimal("1.00"))
    gap = 10.0

    def _layout_col(items: list[tuple[str, Decimal, str]], x: float) -> list[dict[str, Any]]:
        if not items:
            return []
        total_gaps = gap * max(0, len(items) - 1)
        scale_h = max(40.0, usable_h - total_gaps)
        nodes: list[dict[str, Any]] = []
        y = pad_top
        sum_vals = sum((v for _, v, _ in items), Decimal("0.00"))
        denom = max(sum_vals, total_ref)
        for label, val, color in items:
            h = max(10.0, float(val / denom) * scale_h) if val > Decimal("0.00") else 8.0
            nodes.append(
                {
                    "label": label,
                    "short_label": _short_label(label, 18),
                    "value": float(val),
                    "value_compact": format_brl_compact(val),
                    "color": color,
                    "x": round(x, 1),
                    "y": round(y, 1),
                    "h": round(h, 1),
                    "w": node_w,
                    "out_cursor": y,
                    "in_cursor": y,
                }
            )
            y += h + gap
        return nodes

    inc_items = [(k, v, "#2b8a65") for k, v in sorted(inc_by_source.items(), key=lambda kv: kv[1], reverse=True) if v > Decimal("0.00")]
    if not inc_items and total_exp > Decimal("0.00"):
        inc_items = [("Sem renda lançada", total_exp, "#9e6b68")]

    macro_items: list[tuple[str, Decimal, str]] = [
        (k, v, macro_colors.get(k, "#d45b84"))
        for k, v in sorted(exp_by_macro.items(), key=lambda kv: kv[1], reverse=True)
        if v > Decimal("0.00")
    ]
    if goals_total > Decimal("0.00"):
        macro_items.append(("Objetivos", goals_total, "#b5305e"))
    if free_total > Decimal("0.00"):
        macro_items.append(("Sobra livre", free_total, "#1b664a"))

    cat_items: list[tuple[str, Decimal, str]] = [
        (cat_name, val, macro_colors.get(m_name, "#ce4254"))
        for (m_name, cat_name), val in top_cats
        if val > Decimal("0.00")
    ]

    dest_items: list[tuple[str, Decimal, str]] = []
    if goals_total > Decimal("0.00"):
        dest_items.append(("Objetivos", goals_total, "#b5305e"))
    if free_total > Decimal("0.00"):
        dest_items.append(("Sobra livre", free_total, "#1b664a"))
    if total_exp > Decimal("0.00"):
        dest_items.append(("Gasto total", total_exp, "#ce4254"))

    col0 = _layout_col(inc_items, col_x[0])
    col1 = _layout_col(macro_items, col_x[1])
    col2 = _layout_col(cat_items, col_x[2])
    col3 = _layout_col(dest_items, col_x[3])

    links: list[dict[str, Any]] = []

    # Links col0 -> col1 (proporcional)
    inc_sum = sum((Decimal(str(n["value"])) for n in col0), Decimal("0.00")) or Decimal("1.00")
    for src_node in col0:
        src_share = Decimal(str(src_node["value"])) / inc_sum
        for dst_node in col1:
            t_h = max(1.5, float(Decimal(str(dst_node["h"])) * src_share))
            s_top = src_node["out_cursor"]
            s_bot = min(src_node["y"] + src_node["h"], s_top + t_h)
            d_top = dst_node["in_cursor"]
            d_bot = min(dst_node["y"] + dst_node["h"], d_top + t_h)
            if s_bot <= s_top:
                s_bot = s_top + 1.5
            if d_bot <= d_top:
                d_bot = d_top + 1.5
            src_node["out_cursor"] = s_bot
            dst_node["in_cursor"] = d_bot
            links.append(
                {
                    "d": _bezier_ribbon(src_node["x"] + node_w, s_top, s_bot, dst_node["x"], d_top, d_bot),
                    "color": dst_node["color"],
                    "opacity": 0.28,
                    "title": f"{src_node['label']} para {dst_node['label']}: {format_brl_compact(Decimal(str(dst_node['value'])) * src_share)}",
                }
            )

    # Links col1 -> col2 (macro -> categorias)
    macro_node_map = {n["label"]: n for n in col1}
    cat_node_map = {n["label"]: n for n in col2}
    cat_to_macro_label = {cat_name: m_name for (m_name, cat_name), _ in top_cats}

    for c_node in col2:
        m_label = cat_to_macro_label.get(c_node["label"])
        m_node = macro_node_map.get(m_label or "")
        if not m_node:
            continue
        t_h = c_node["h"]
        s_top = m_node["out_cursor"]
        s_bot = min(m_node["y"] + m_node["h"], s_top + t_h)
        if s_bot <= s_top:
            s_bot = s_top + 1.5
        m_node["out_cursor"] = s_bot
        links.append(
            {
                "d": _bezier_ribbon(m_node["x"] + node_w, s_top, s_bot, c_node["x"], c_node["y"], c_node["y"] + c_node["h"]),
                "color": c_node["color"],
                "opacity": 0.34,
                "title": f"{m_node['label']} para {c_node['label']}: {c_node['value_compact']}",
            }
        )

    # Links col2 -> Gasto total (col3) e col1 (Objetivos/Sobra) -> col3
    dest_map = {n["label"]: n for n in col3}
    gasto_dest = dest_map.get("Gasto total")
    if gasto_dest:
        for c_node in col2:
            d_top = gasto_dest["in_cursor"]
            d_bot = min(gasto_dest["y"] + gasto_dest["h"], d_top + c_node["h"])
            if d_bot <= d_top:
                d_bot = d_top + 1.5
            gasto_dest["in_cursor"] = d_bot
            links.append(
                {
                    "d": _bezier_ribbon(c_node["x"] + node_w, c_node["y"], c_node["y"] + c_node["h"], gasto_dest["x"], d_top, d_bot),
                    "color": "#ce4254",
                    "opacity": 0.22,
                    "title": f"{c_node['label']}: {c_node['value_compact']}",
                }
            )

    for direct_lbl in ("Objetivos", "Sobra livre"):
        m_n = macro_node_map.get(direct_lbl)
        d_n = dest_map.get(direct_lbl)
        if m_n and d_n:
            links.append(
                {
                    "d": _bezier_ribbon(m_n["x"] + node_w, m_n["y"], m_n["y"] + m_n["h"], d_n["x"], d_n["y"], d_n["y"] + d_n["h"]),
                    "color": d_n["color"],
                    "opacity": 0.32,
                    "title": f"{direct_lbl}: {d_n['value_compact']}",
                }
            )

    all_nodes = []
    for col_idx, group in enumerate((col0, col1, col2, col3)):
        for n in group:
            align = "end" if col_idx == 0 else "start"
            tx = n["x"] - 8.0 if col_idx == 0 else n["x"] + node_w + 8.0
            all_nodes.append(
                {
                    **n,
                    "col": col_idx,
                    "text_x": round(tx, 1),
                    "text_y": round(n["y"] + n["h"] / 2.0, 1),
                    "text_anchor": align,
                }
            )

    return {
        "has_data": True,
        "span_months": span,
        "period_label": f"{month_label_short(months[0])} a {month_label_short(months[-1])}" if span > 1 else month_label_short(target),
        "width": int(width),
        "height": int(height),
        "nodes": all_nodes,
        "links": links,
        "total_income": float(total_income),
        "total_expenses": float(total_exp),
        "total_goals": float(goals_total),
        "total_free": float(free_total),
        "headers": [
            {"x": col_x[0] + node_w / 2.0, "label": "Rendas"},
            {"x": col_x[1] + node_w / 2.0, "label": "Macrocategorias"},
            {"x": col_x[2] + node_w / 2.0, "label": "Categorias"},
            {"x": col_x[3] + node_w / 2.0, "label": "Destino"},
        ],
    }


def build_heatmap_365(conn: sqlite3.Connection, year: int) -> dict[str, Any]:
    safe_year = max(2020, min(2100, int(year)))
    categories = fetch_categories(conn)
    macros = fetch_macros(conn)
    essential_map = _build_category_essential_map(categories, macros)

    daily_total: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
    daily_non_essential_var: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
    has_any_expense = False

    for m_num in range(1, 13):
        m_str = f"{safe_year:04d}-{m_num:02d}"
        entries = fetch_entries_for_month(conn, m_str)
        for e in entries:
            if e["kind"] != "expense":
                continue
            has_any_expense = True
            amt = money_decimal(e["amount"])
            p_date = str(e.get("purchase_date") or "").strip()[:10]
            if len(p_date) == 10 and p_date.startswith(f"{safe_year:04d}-"):
                iso = p_date
            else:
                d_day = int(e.get("display_day") or effective_day(int(e["due_day"]), m_str))
                iso = f"{safe_year:04d}-{m_num:02d}-{d_day:02d}"
            daily_total[iso] += amt
            is_ess = _is_essential_category(str(e.get("category") or ""), essential_map)
            is_fixed = bool(e.get("is_recurring")) and not bool(e.get("installment_total"))
            if not is_ess and not is_fixed:
                daily_non_essential_var[iso] += amt

    max_day = max((float(v) for v in daily_total.values()), default=0.0)
    start_d = date(safe_year, 1, 1)
    end_d = date(safe_year, 12, 31)
    days_count = (end_d - start_d).days + 1
    first_offset = (start_d.weekday() + 1) % 7  # Domingo = 0

    cells: list[dict[str, Any]] = []
    green_days = 0
    total_tracked_days = 0
    cur_d = start_d
    idx = 0
    while cur_d <= end_d:
        iso = cur_d.isoformat()
        val = daily_total.get(iso, Decimal("0.00"))
        ne_var = daily_non_essential_var.get(iso, Decimal("0.00"))
        pos = first_offset + idx
        col = pos // 7
        row = pos % 7

        total_tracked_days += 1
        if ne_var <= Decimal("0.00"):
            green_days += 1

        if val <= Decimal("0.00"):
            level = 0
            color = "#faf0ec"
        elif max_day > 0:
            ratio = float(val) / max_day
            if ratio < 0.25:
                level = 1
                color = "#f6d6e0"
            elif ratio < 0.55:
                level = 2
                color = "#e59cb6"
            elif ratio < 0.80:
                level = 3
                color = "#c94c76"
            else:
                level = 4
                color = "#9e2650"
        else:
            level = 0
            color = "#faf0ec"

        cells.append(
            {
                "date": iso,
                "label": cur_d.strftime("%d/%m/%Y"),
                "value": float(val),
                "non_essential_var": float(ne_var),
                "is_green_day": ne_var <= Decimal("0.00"),
                "level": level,
                "color": color,
                "x": col * 13 + 4,
                "y": row * 13 + 22,
            }
        )
        cur_d += timedelta(days=1)
        idx += 1

    num_cols = (first_offset + days_count + 6) // 7
    width = num_cols * 13 + 12
    height = 7 * 13 + 30

    month_markers: list[dict[str, Any]] = []
    for m_num in range(1, 13):
        first_m = date(safe_year, m_num, 1)
        pos = first_offset + (first_m - start_d).days
        col = pos // 7
        month_markers.append(
            {
                "label": month_label_short(f"{safe_year:04d}-{m_num:02d}").split("/")[0],
                "x": col * 13 + 4,
            }
        )

    return {
        "year": safe_year,
        "has_data": has_any_expense,
        "days_count": days_count,
        "green_days": green_days,
        "green_days_pct": round(green_days / days_count * 100.0, 1) if days_count else 0.0,
        "max_day_spend": round(max_day, 2),
        "width": width,
        "height": height,
        "month_markers": month_markers,
        "cells": cells,
    }


def build_category_evolution(conn: sqlite3.Connection, month: str, months_count: int = 12) -> dict[str, Any]:
    target = valid_month(month)
    count = 6 if months_count == 6 else 12
    months = [shift_month(target, -i) for i in range(count - 1, -1, -1)]

    cat_totals_global: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
    per_month_cat: dict[str, dict[str, Decimal]] = {}
    for m in months:
        entries = fetch_entries_for_month(conn, m)
        cm: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
        for e in entries:
            if e["kind"] != "expense":
                continue
            cname = str(e.get("category") or "Outros").strip() or "Outros"
            amt = money_decimal(e["amount"])
            cm[cname] += amt
            cat_totals_global[cname] += amt
        per_month_cat[m] = cm

    top_cats = [k for k, _ in sorted(cat_totals_global.items(), key=lambda kv: kv[1], reverse=True)[:8]]
    rows: list[dict[str, Any]] = []
    for cname in top_cats:
        vals = [float(per_month_cat[m].get(cname, Decimal("0.00"))) for m in months]
        max_v = max(vals) if vals else 0.0
        total_v = sum(vals)
        avg_v = round(total_v / count, 2) if count else 0.0
        last_v = vals[-1] if vals else 0.0
        prev_v = vals[-2] if len(vals) >= 2 else 0.0
        delta_pct = round((last_v - prev_v) / prev_v * 100.0, 1) if prev_v > 0.004 else None
        spark_pts = []
        for idx, v in enumerate(vals):
            sx = round(idx * (116.0 / max(1, count - 1)) + 2.0, 1)
            sy = round(26.0 - ((v / max_v) * 22.0 if max_v > 0 else 0.0), 1)
            spark_pts.append(f"{sx},{sy}")
        rows.append(
            {
                "category": cname,
                "values": vals,
                "total": round(total_v, 2),
                "avg_monthly": avg_v,
                "last_month": round(last_v, 2),
                "prev_month": round(prev_v, 2),
                "delta_pct": delta_pct,
                "spark_points": " ".join(spark_pts),
            }
        )

    return {
        "month": target,
        "months_count": count,
        "months": [{"month": m, "label": month_label_short(m)} for m in months],
        "has_data": bool(rows),
        "rows": rows,
    }


def _month_summary_for_compare(conn: sqlite3.Connection, month: str) -> dict[str, Any]:
    settings = get_settings(conn)
    eff_split = get_effective_split(conn, month, settings)
    entries = fetch_entries_for_month(conn, month)
    goals = fetch_goals_for_month(conn, month)

    p1_inc = sum((money_decimal(e["amount"]) for e in entries if e["kind"] == "income" and e["owner"] == "p1"), Decimal("0.00"))
    p2_inc = sum((money_decimal(e["amount"]) for e in entries if e["kind"] == "income" and e["owner"] == "p2"), Decimal("0.00"))
    couple_inc = sum((money_decimal(e["amount"]) for e in entries if e["kind"] == "income" and e["owner"] == "couple"), Decimal("0.00"))
    total_inc = p1_inc + p2_inc + couple_inc

    shared_exp = sum((money_decimal(e["amount"]) for e in entries if e["kind"] == "expense" and e["owner"] == "couple"), Decimal("0.00"))
    p1_pers = sum((money_decimal(e["amount"]) for e in entries if e["kind"] == "expense" and e["owner"] == "p1"), Decimal("0.00"))
    p2_pers = sum((money_decimal(e["amount"]) for e in entries if e["kind"] == "expense" and e["owner"] == "p2"), Decimal("0.00"))
    total_exp = shared_exp + p1_pers + p2_pers
    goals_m = sum((money_decimal(g.get("monthly_this_month")) for g in goals), Decimal("0.00"))

    p1_pct, p2_pct = _split_pcts(eff_split["split_mode"], float(eff_split["custom_p1_pct"]), p1_inc, p2_inc)
    p1_sh = (shared_exp * Decimal(str(p1_pct)) / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    p2_sh = shared_exp - p1_sh

    p1_left = p1_inc - p1_sh - p1_pers
    p2_left = p2_inc - p2_sh - p2_pers
    free = total_inc - total_exp - goals_m
    savings_rate = (
        float(((goals_m + max(Decimal("0.00"), free)) / total_inc * Decimal("100")).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))
        if total_inc > Decimal("0.00")
        else 0.0
    )

    cat_map: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
    for e in entries:
        if e["kind"] == "expense":
            cat_map[str(e.get("category") or "Outros").strip() or "Outros"] += money_decimal(e["amount"])

    return {
        "month": month,
        "label": month_label_short(month),
        "p1_name": settings["partner1_name"],
        "p2_name": settings["partner2_name"],
        "income": float(total_inc),
        "expenses": float(total_exp),
        "goals": float(goals_m),
        "free": float(free),
        "savings_rate": savings_rate,
        "p1_leftover": float(p1_left),
        "p2_leftover": float(p2_left),
        "cat_map": cat_map,
    }


def compare_two_months(conn: sqlite3.Connection, month_a: str, month_b: str) -> dict[str, Any]:
    ma = valid_month(month_a)
    mb = valid_month(month_b)
    sa = _month_summary_for_compare(conn, ma)
    sb = _month_summary_for_compare(conn, mb)

    all_cats = sorted(set(sa["cat_map"].keys()) | set(sb["cat_map"].keys()), key=str.lower)
    cat_deltas: list[dict[str, Any]] = []
    for cname in all_cats:
        va = sa["cat_map"].get(cname, Decimal("0.00"))
        vb = sb["cat_map"].get(cname, Decimal("0.00"))
        diff = vb - va
        pct = (
            float(((diff / va) * Decimal("100")).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))
            if va > Decimal("0.00")
            else None
        )
        cat_deltas.append(
            {
                "category": cname,
                "a_value": float(va),
                "b_value": float(vb),
                "diff": float(diff),
                "pct": pct,
            }
        )
    cat_deltas.sort(key=lambda x: abs(x["diff"]), reverse=True)

    return {
        "month_a": ma,
        "month_b": mb,
        "label_a": sa["label"],
        "label_b": sb["label"],
        "p1_name": sa["p1_name"],
        "p2_name": sa["p2_name"],
        "summary": {
            "income": {"a": sa["income"], "b": sb["income"], "diff": round(sb["income"] - sa["income"], 2)},
            "expenses": {"a": sa["expenses"], "b": sb["expenses"], "diff": round(sb["expenses"] - sa["expenses"], 2)},
            "goals": {"a": sa["goals"], "b": sb["goals"], "diff": round(sb["goals"] - sa["goals"], 2)},
            "free": {"a": sa["free"], "b": sb["free"], "diff": round(sb["free"] - sa["free"], 2)},
            "savings_rate": {"a": sa["savings_rate"], "b": sb["savings_rate"], "diff": round(sb["savings_rate"] - sa["savings_rate"], 1)},
            "p1_leftover": {"a": sa["p1_leftover"], "b": sb["p1_leftover"], "diff": round(sb["p1_leftover"] - sa["p1_leftover"], 2)},
            "p2_leftover": {"a": sa["p2_leftover"], "b": sb["p2_leftover"], "diff": round(sb["p2_leftover"] - sa["p2_leftover"], 2)},
        },
        "categories": cat_deltas,
    }


def build_retrospective(conn: sqlite3.Connection, year: int) -> dict[str, Any]:
    safe_year = max(2020, min(2100, int(year)))
    settings = get_settings(conn)

    total_income = Decimal("0.00")
    total_expenses = Decimal("0.00")
    total_goals_saved = Decimal("0.00")
    cat_totals: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
    monthly_stats: list[dict[str, Any]] = []
    finished_installments: list[dict[str, Any]] = []
    seen_finished_ids: set[int] = set()

    for m_num in range(1, 13):
        m_str = f"{safe_year:04d}-{m_num:02d}"
        entries = fetch_entries_for_month(conn, m_str)
        goals = fetch_goals_for_month(conn, m_str)

        m_inc = sum((money_decimal(e["amount"]) for e in entries if e["kind"] == "income"), Decimal("0.00"))
        m_exp = sum((money_decimal(e["amount"]) for e in entries if e["kind"] == "expense"), Decimal("0.00"))
        m_gol = sum((money_decimal(g.get("monthly_this_month")) for g in goals if g.get("is_contributed")), Decimal("0.00"))
        m_free = m_inc - m_exp - m_gol

        total_income += m_inc
        total_expenses += m_exp
        total_goals_saved += m_gol

        for e in entries:
            if e["kind"] == "expense":
                cname = str(e.get("category") or "Outros").strip() or "Outros"
                cat_totals[cname] += money_decimal(e["amount"])
                if e.get("installment_total") and e.get("end_month") == m_str and int(e["id"]) not in seen_finished_ids:
                    seen_finished_ids.add(int(e["id"]))
                    finished_installments.append(
                        {
                            "title": e["title"],
                            "end_month_label": month_label_short(m_str),
                            "monthly_amount": float(money_decimal(e["amount"])),
                            "installment_total": int(e["installment_total"]),
                        }
                    )

        if m_inc > Decimal("0.00") or m_exp > Decimal("0.00"):
            monthly_stats.append(
                {
                    "month": m_str,
                    "label": month_label_short(m_str),
                    "income": float(m_inc),
                    "expenses": float(m_exp),
                    "goals_saved": float(m_gol),
                    "free": float(m_free),
                }
            )

    most_frugal = min(monthly_stats, key=lambda x: x["expenses"]) if monthly_stats else None
    top_category = None
    if cat_totals:
        tc_name, tc_val = max(cat_totals.items(), key=lambda kv: kv[1])
        top_category = {"name": tc_name, "total": float(tc_val)}

    # Economia do caderno / geladeira (desejos abandonados e cortes concluidos)
    notes = fetch_notes(conn)
    notebook_savings = sum(
        (
            money_decimal(n["estimated_saving"])
            for n in notes
            if n.get("estimated_saving")
            and (
                (n.get("kind") == "wish" and n.get("wish_status") == "abandoned")
                or (n.get("kind") != "wish" and n.get("is_done"))
            )
        ),
        Decimal("0.00"),
    )

    # Humor dos fechamentos do ano
    all_closures = fetch_all_closures(conn)
    year_closures = [c for c in all_closures if str(c.get("month") or "").startswith(f"{safe_year:04d}-")]
    mood_counts: dict[str, int] = defaultdict(int)
    for cl in year_closures:
        for mk in ("mood_p1", "mood_p2"):
            mv = cl.get(mk)
            if mv in MOOD_LABELS:
                mood_counts[MOOD_LABELS[mv]] += 1
    mood_summary = [
        {"label": k, "count": v}
        for k, v in sorted(mood_counts.items(), key=lambda kv: kv[1], reverse=True)
    ]

    # Marcos do casal no ano
    milestones_rows = conn.execute(
        """
        SELECT month, title, description, kind, metric_value
        FROM couple_milestones
        WHERE month >= ? AND month <= ?
        ORDER BY month ASC, id ASC
        """,
        (f"{safe_year:04d}-01", f"{safe_year:04d}-12"),
    ).fetchall()
    milestones = [
        {
            "month": str(r["month"]),
            "month_label": month_label_short(str(r["month"])),
            "title": str(r["title"]),
            "description": str(r["description"] or ""),
            "kind": str(r["kind"] or "manual"),
            "metric_value": float(r["metric_value"]) if r["metric_value"] is not None else None,
        }
        for r in milestones_rows
    ]

    # Pomar consolidado de objetivos
    ref_month = f"{safe_year:04d}-12"
    end_goals = fetch_goals_for_month(conn, ref_month)
    tot_target = sum((money_decimal(g["target_amount"]) for g in end_goals), Decimal("0.00"))
    tot_saved = sum((money_decimal(g["current_saved"]) for g in end_goals), Decimal("0.00"))
    pomar_pct = float((tot_saved / tot_target * Decimal("100")).quantize(Decimal("0.1"))) if tot_target > Decimal("0.00") else 0.0
    pomar = build_pomar_svg_spec(pomar_pct)

    return {
        "year": safe_year,
        "has_data": bool(monthly_stats or milestones or year_closures),
        "p1_name": settings["partner1_name"],
        "p2_name": settings["partner2_name"],
        "total_income": float(total_income),
        "total_expenses": float(total_expenses),
        "total_saved": float(total_goals_saved),
        "net_balance": float(total_income - total_expenses - total_goals_saved),
        "months_with_data": len(monthly_stats),
        "monthly_stats": monthly_stats,
        "most_frugal_month": most_frugal,
        "top_category": top_category,
        "finished_installments": finished_installments,
        "finished_installments_monthly_freed": float(
            sum((money_decimal(x["monthly_amount"]) for x in finished_installments), Decimal("0.00"))
        ),
        "notebook_savings": float(notebook_savings),
        "closures_count": len(year_closures),
        "mood_summary": mood_summary,
        "milestones": milestones,
        "pomar": pomar,
    }
