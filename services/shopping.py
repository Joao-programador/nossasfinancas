from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any

from repositories.connection import db_session, normalize_search_text
from repositories.entries import fetch_card_names, fetch_entries_for_month
from repositories.shopping import (
    count_shopping_by_urgency,
    get_active_grocery_name_norms,
    get_compras_tab_counts,
    list_grocery_items,
    list_measurements,
    list_pantry_items,
    list_shopping_groups_in_use,
    list_shopping_items,
)
from routers.web import build_shell_context
from services.formatting import (
    amount_to_input,
    current_month_str,
    format_hours_of_life,
    money_decimal,
)


def normalize_shopping_tab(raw_tab: str | None) -> str:
    clean = (raw_tab or "mercado").strip().lower()
    if clean in ("precisamos", "itens", "lista"):
        return "precisamos"
    if clean in ("despensa", "medidas"):
        return "despensa"
    return "mercado"


def shopping_owner_label(owner: str, settings: dict[str, Any], labels: dict[str, str]) -> str:
    if owner == "p1":
        return str(settings.get("partner1_name") or "P1")
    if owner == "p2":
        return str(settings.get("partner2_name") or "P2")
    return str(labels.get("couple_label") or "Casal")


def _settings_with_monthly_income(conn, settings: dict[str, Any]) -> dict[str, Any]:
    out = dict(settings)
    cur_month = current_month_str()
    entries = fetch_entries_for_month(conn, cur_month)
    total_income = Decimal("0.00")
    for e in entries:
        if e.get("kind") == "income":
            total_income += money_decimal(e.get("amount"))
    out["total_income"] = float(total_income)
    return out


def _ordered_unique(primary: list[str], extra: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for raw in list(primary) + list(extra):
        s = str(raw or "").strip()
        if not s:
            continue
        k = normalize_search_text(s)
        if k not in seen:
            seen.add(k)
            out.append(s)
    return out


def _format_br_date(iso_date: str | None) -> str:
    if not iso_date:
        return ""
    parts = str(iso_date)[:10].split("-")
    if len(parts) == 3:
        return f"{parts[2]}/{parts[1]}/{parts[0]}"
    return str(iso_date)


def build_mercado_context(
    settings: dict[str, Any],
    labels: dict[str, str],
    custom_lists: dict[str, list[str]],
) -> dict[str, Any]:
    with db_session() as conn:
        items = list_grocery_items(conn)
        card_names = fetch_card_names(conn)
        tab_counts = get_compras_tab_counts(conn)

    configured_aisles = list(custom_lists.get("aisles") or ["Mercearia", "Outros"])
    pending_by_aisle: dict[str, list[dict[str, Any]]] = defaultdict(list)
    cart_items: list[dict[str, Any]] = []
    cart_estimated = Decimal("0.00")
    all_estimated = Decimal("0.00")
    cart_missing_price = 0
    extra_aisles: list[str] = []

    for it in items:
        it["owner_label"] = shopping_owner_label(it["added_by"], settings, labels)
        it["price_input"] = amount_to_input(it["estimated_price"])
        it["last_price_date_br"] = _format_br_date(it.get("last_recorded_date"))

        eff_est = None
        if it["estimated_price"] is not None:
            eff_est = money_decimal(it["estimated_price"])
        elif it.get("last_price") is not None:
            eff_est = money_decimal(it["last_price"])
        it["effective_price"] = float(eff_est) if eff_est is not None else None
        it["price_is_from_history"] = it["estimated_price"] is None and it.get("last_price") is not None

        if eff_est is not None:
            all_estimated += eff_est

        if it["in_cart"]:
            cart_items.append(it)
            if eff_est is not None:
                cart_estimated += eff_est
            else:
                cart_missing_price += 1
        else:
            aisle_name = str(it.get("aisle") or "Outros").strip() or "Outros"
            pending_by_aisle[aisle_name].append(it)
            extra_aisles.append(aisle_name)

    aisle_order = _ordered_unique(configured_aisles, sorted(set(extra_aisles), key=lambda s: s.lower()))
    pending_groups: list[dict[str, Any]] = []
    for aisle_name in aisle_order:
        grp_items = pending_by_aisle.get(aisle_name)
        if not grp_items:
            continue
        grp_total = sum(
            (money_decimal(x["effective_price"]) for x in grp_items if x["effective_price"] is not None),
            Decimal("0.00"),
        )
        pending_groups.append(
            {
                "aisle": aisle_name,
                "rows": grp_items,
                "count": len(grp_items),
                "subtotal": float(grp_total),
            }
        )

    return {
        "active_subtab": "mercado",
        "aisle_options": _ordered_unique(configured_aisles, sorted(set(extra_aisles), key=lambda s: s.lower())),
        "pending_groups": pending_groups,
        "cart_items": cart_items,
        "total_count": len(items),
        "pending_count": len(items) - len(cart_items),
        "cart_count": len(cart_items),
        "cart_estimated_total": float(money_decimal(cart_estimated)),
        "cart_estimated_input": amount_to_input(cart_estimated) if cart_estimated > 0 else "",
        "all_estimated_total": float(money_decimal(all_estimated)),
        "cart_missing_price_count": cart_missing_price,
        "card_names": card_names,
        "tab_counts": tab_counts,
        "today_iso": date.today().isoformat(),
    }


def build_precisamos_context(
    settings: dict[str, Any],
    labels: dict[str, str],
    custom_lists: dict[str, list[str]],
    *,
    group_filter: str = "",
    owner_filter: str = "",
    urgency_filter: str = "",
    show_closed: bool = False,
) -> dict[str, Any]:
    clean_group = group_filter.strip()
    clean_owner = owner_filter if owner_filter in ("p1", "p2", "couple") else ""
    clean_urgency = urgency_filter if urgency_filter in ("now", "soon", "whenever", "cooling") else ""

    with db_session() as conn:
        items = list_shopping_items(
            conn,
            group_kind=clean_group,
            owner=clean_owner,
            urgency=clean_urgency,
            include_closed=show_closed,
        )
        groups_in_use = list_shopping_groups_in_use(conn)
        urgency_counts = count_shopping_by_urgency(conn)
        settings_income = _settings_with_monthly_income(conn, settings)
        tab_counts = get_compras_tab_counts(conn)

    today = date.today()
    estimated_total = Decimal("0.00")
    urgency_labels = {
        "now": "Agora",
        "soon": "Em breve",
        "whenever": "Quando der",
        "cooling": "Esfriando",
    }

    for it in items:
        it["owner_label"] = shopping_owner_label(it["owner"], settings, labels)
        it["urgency_label"] = urgency_labels.get(it["urgency"], it["urgency"])
        it["price_input"] = amount_to_input(it["estimated_price"])
        it["hours_of_life"] = ""
        if it["estimated_price"] is not None and it["estimated_price"] > 0:
            if it["status"] == "pending":
                estimated_total += money_decimal(it["estimated_price"])
            it["hours_of_life"] = format_hours_of_life(it["estimated_price"], settings_income)

        it["cooling_days_left"] = None
        it["cooling_ready"] = False
        it["wait_until_br"] = _format_br_date(it.get("wait_until_date"))
        if it["urgency"] == "cooling" and it.get("wait_until_date"):
            try:
                target_d = date.fromisoformat(str(it["wait_until_date"])[:10])
                diff = (target_d - today).days
                it["cooling_days_left"] = max(0, diff)
                it["cooling_ready"] = diff <= 0
            except ValueError:
                it["cooling_days_left"] = None

    configured_groups = list(custom_lists.get("shopping_groups") or ["Casa", "Outros"])
    all_groups = _ordered_unique(configured_groups, groups_in_use)

    return {
        "active_subtab": "precisamos",
        "items": items,
        "group_options": all_groups,
        "group_filter": clean_group,
        "owner_filter": clean_owner,
        "urgency_filter": clean_urgency,
        "show_closed": show_closed,
        "urgency_counts": urgency_counts,
        "estimated_total": float(money_decimal(estimated_total)),
        "has_income_for_hours": float(settings_income.get("total_income") or 0) > 0,
        "tab_counts": tab_counts,
    }


def build_despensa_context(
    settings: dict[str, Any],
    labels: dict[str, str],
    custom_lists: dict[str, list[str]],
) -> dict[str, Any]:
    with db_session() as conn:
        pantry = list_pantry_items(conn)
        active_norms = get_active_grocery_name_norms(conn)
        measurements = list_measurements(conn)
        tab_counts = get_compras_tab_counts(conn)

    level_counts = {"ok": 0, "low": 0, "out": 0}
    extra_aisles: list[str] = []
    for p in pantry:
        lvl = p.get("stock_level") or "ok"
        if lvl in level_counts:
            level_counts[lvl] += 1
        p["in_grocery"] = normalize_search_text(p["name"]) in active_norms
        if p.get("aisle"):
            extra_aisles.append(str(p["aisle"]))

    aisle_options = _ordered_unique(
        list(custom_lists.get("aisles") or ["Mercearia", "Outros"]),
        sorted(set(extra_aisles), key=lambda s: s.lower()),
    )

    p1_name = str(settings.get("partner1_name") or "P1")
    p2_name = str(settings.get("partner2_name") or "P2")
    measurement_groups = [
        {"scope": "home", "title": "Casa", "rows": []},
        {"scope": "p1", "title": p1_name, "rows": []},
        {"scope": "p2", "title": p2_name, "rows": []},
    ]
    scope_map = {g["scope"]: g["rows"] for g in measurement_groups}
    for m in measurements:
        target = scope_map.get(m["scope"], scope_map["home"])
        target.append(m)

    return {
        "active_subtab": "despensa",
        "pantry_items": pantry,
        "level_counts": level_counts,
        "aisle_options": aisle_options,
        "measurement_groups": measurement_groups,
        "tab_counts": tab_counts,
    }


def build_compras_page_context(
    tab: str | None = "mercado",
    *,
    group_filter: str = "",
    owner_filter: str = "",
    urgency_filter: str = "",
    show_closed: bool = False,
) -> dict[str, Any]:
    active_subtab = normalize_shopping_tab(tab)
    shell = build_shell_context("compras", show_month_nav=False)
    st = shell["settings"]
    labels = shell["labels"]
    custom_lists = shell["custom_lists"]

    if active_subtab == "precisamos":
        sub = build_precisamos_context(
            st,
            labels,
            custom_lists,
            group_filter=group_filter,
            owner_filter=owner_filter,
            urgency_filter=urgency_filter,
            show_closed=show_closed,
        )
    elif active_subtab == "despensa":
        sub = build_despensa_context(st, labels, custom_lists)
    else:
        sub = build_mercado_context(st, labels, custom_lists)

    return {**shell, **sub}
