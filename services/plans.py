from __future__ import annotations

import json
import re
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from repositories.connection import db_session
from repositories.plans import (
    fetch_monthly_income_totals,
    fetch_trip_tagged_entries,
    get_trip,
    list_date_ideas,
    list_media_shelf,
    list_recipes,
    list_trip_days,
    list_trip_packing,
    list_trips,
    list_weekly_menu,
)
from routers.web import build_shell_context
from services.formatting import (
    amount_to_input,
    current_month_str,
    money_decimal,
    parse_brl_amount,
)

ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TIME_RE = re.compile(r"^\d{2}:\d{2}$")

COST_TIERS: list[tuple[str, str]] = [
    ("free", "Grátis"),
    ("low", "Econômico"),
    ("medium", "Médio"),
    ("special", "Especial"),
]
COST_TIER_MAP = dict(COST_TIERS)

WEATHERS: list[tuple[str, str]] = [
    ("any", "Qualquer clima"),
    ("sun", "Dia de sol"),
    ("rain", "Dia de chuva"),
    ("home", "Em casa"),
]
WEATHER_MAP = dict(WEATHERS)

DURATIONS: list[tuple[str, str]] = [
    ("quick", "Rápido (1 a 2h)"),
    ("half_day", "Meio período"),
    ("full_day", "Dia inteiro"),
    ("weekend", "Fim de semana"),
]
DURATION_MAP = dict(DURATIONS)

TRIP_KINDS: list[tuple[str, str]] = [
    ("trip", "Viagem"),
    ("project", "Projeto"),
]
TRIP_KIND_MAP = dict(TRIP_KINDS)

TRIP_STATUSES: list[tuple[str, str]] = [
    ("planning", "Planejando"),
    ("active", "Em andamento"),
    ("done", "Concluído"),
]
TRIP_STATUS_MAP = dict(TRIP_STATUSES)

SPLIT_MODES: list[tuple[str, str]] = [
    ("equal", "50 / 50"),
    ("proportional", "Proporcional à renda"),
    ("custom", "Percentual livre"),
]
SPLIT_MODE_MAP = dict(SPLIT_MODES)

MEAL_KINDS: list[tuple[str, str]] = [
    ("breakfast", "Café da manhã"),
    ("lunch", "Almoço"),
    ("dinner", "Jantar"),
    ("snack", "Lanche"),
    ("dessert", "Sobremesa"),
]
MEAL_KIND_MAP = dict(MEAL_KINDS)

MEDIA_STATUSES: list[tuple[str, str]] = [
    ("want", "Quero"),
    ("doing", "Curtindo"),
    ("done", "Já vimos"),
]
MEDIA_STATUS_MAP = dict(MEDIA_STATUSES)

WEEKDAYS_SHORT_PT = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"]
WEEKDAYS_FULL_PT = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"]

CURRENCIES: list[tuple[str, str]] = [
    ("BRL", "BRL (R$)"),
    ("USD", "USD (US$)"),
    ("EUR", "EUR (EUR)"),
    ("GBP", "GBP (GBP)"),
    ("ARS", "ARS (ARS)"),
    ("CLP", "CLP (CLP)"),
    ("UYU", "UYU (UYU)"),
]


def normalize_iso_date(raw: str | None) -> str | None:
    clean = str(raw or "").strip()
    if not clean:
        return None
    if not ISO_DATE_RE.match(clean):
        return None
    try:
        date.fromisoformat(clean)
    except ValueError:
        return None
    return clean


def format_date_br(raw: str | None) -> str:
    iso = normalize_iso_date(raw)
    if not iso:
        return ""
    y, m, d = iso.split("-")
    return f"{d}/{m}/{y}"


def format_date_short(raw: str | None) -> str:
    iso = normalize_iso_date(raw)
    if not iso:
        return ""
    _, m, d = iso.split("-")
    return f"{d}/{m}"


def parse_positive_decimal(raw: str | None, *, default: Decimal = Decimal("1.00")) -> Decimal | None:
    clean = str(raw or "").strip().replace(" ", "").replace("\u00a0", "")
    if not clean:
        return default
    if "," in clean and "." in clean:
        if clean.rfind(",") > clean.rfind("."):
            clean = clean.replace(".", "").replace(",", ".")
        else:
            clean = clean.replace(",", "")
    elif "," in clean:
        clean = clean.replace(",", ".")
    try:
        val = Decimal(clean)
    except (InvalidOperation, ValueError):
        return None
    if not val.is_finite() or val <= Decimal("0") or val > Decimal("100000"):
        return None
    return val.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def parse_optional_money(raw: str | None) -> tuple[bool, float | None]:
    clean = str(raw or "").strip()
    if not clean:
        return True, None
    dec = parse_brl_amount(clean, allow_zero=True)
    if dec is None:
        return False, None
    return True, float(dec)


def parse_fx_amount(value: Decimal, currency_code: str) -> str:
    code = (currency_code or "BRL").upper()
    formatted = f"{value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    if code == "BRL":
        return f"R$ {formatted}"
    if code == "USD":
        return f"US$ {formatted}"
    return f"{code} {formatted}"


def person_label(code: str | None, settings: dict[str, Any], couple_label: str = "Casal") -> str:
    if code == "p1":
        return str(settings.get("partner1_name") or "P1")
    if code == "p2":
        return str(settings.get("partner2_name") or "P2")
    return couple_label or "Casal"


def monday_of_week(raw_date: str | None = None) -> date:
    iso = normalize_iso_date(raw_date)
    ref = date.fromisoformat(iso) if iso else date.today()
    return ref - timedelta(days=ref.weekday())


def parse_ingredients(raw: str | None, *, default_aisle: str = "Mercearia") -> list[dict[str, str]]:
    text = str(raw or "").strip()
    if not text:
        return []
    if text.startswith("["):
        try:
            loaded = json.loads(text)
            if isinstance(loaded, list):
                out: list[dict[str, str]] = []
                for entry in loaded:
                    if isinstance(entry, dict):
                        name = str(entry.get("name") or entry.get("item") or "").strip()[:80]
                        if not name:
                            continue
                        qty = str(entry.get("qty") or entry.get("quantity") or "1 un").strip()[:40] or "1 un"
                        aisle = str(entry.get("aisle") or default_aisle).strip()[:40] or default_aisle
                        out.append({"qty": qty, "name": name, "aisle": aisle})
                    elif isinstance(entry, str) and entry.strip():
                        out.append({"qty": "1 un", "name": entry.strip()[:80], "aisle": default_aisle})
                return out
        except (ValueError, TypeError):
            pass

    items: list[dict[str, str]] = []
    for line in text.replace("\r", "\n").split("\n"):
        cleaned = line.strip()
        if not cleaned:
            continue
        parts = [p.strip() for p in cleaned.split("|")]
        if len(parts) >= 3:
            qty = parts[0][:40] or "1 un"
            name = parts[1][:80]
            aisle = parts[2][:40] or default_aisle
        elif len(parts) == 2:
            qty = parts[0][:40] or "1 un"
            name = parts[1][:80]
            aisle = default_aisle
        else:
            qty = "1 un"
            name = parts[0][:80]
            aisle = default_aisle
        if name:
            items.append({"qty": qty, "name": name, "aisle": aisle})
    return items


def ingredients_to_text(items: list[dict[str, str]]) -> str:
    lines: list[str] = []
    for it in items:
        qty = str(it.get("qty") or "1 un").strip()
        name = str(it.get("name") or "").strip()
        aisle = str(it.get("aisle") or "Mercearia").strip()
        if name:
            lines.append(f"{qty} | {name} | {aisle}")
    return "\n".join(lines)


def _decorate_idea(row: dict[str, Any]) -> dict[str, Any]:
    item = dict(row)
    item["cost_label"] = COST_TIER_MAP.get(item.get("cost_tier") or "low", "Econômico")
    item["weather_label"] = WEATHER_MAP.get(item.get("weather") or "any", "Qualquer clima")
    item["duration_label"] = DURATION_MAP.get(item.get("duration") or "half_day", "Meio período")
    item["estimated_cost_input"] = amount_to_input(item.get("estimated_cost"))
    item["actual_cost_input"] = amount_to_input(item.get("actual_cost"))
    item["planned_date_br"] = format_date_br(item.get("planned_date"))
    item["done_date_br"] = format_date_br(item.get("done_date"))
    return item


def compute_trip_financials(
    trip: dict[str, Any],
    tagged_entries: list[dict[str, Any]],
    settings: dict[str, Any],
    *,
    couple_label: str = "Casal",
    p1_monthly_income: float = 0.0,
    p2_monthly_income: float = 0.0,
) -> dict[str, Any]:
    currency = str(trip.get("currency_code") or "BRL").upper().strip() or "BRL"
    is_foreign = currency != "BRL"
    try:
        fx_rate = Decimal(str(trip.get("fx_rate_to_brl") or "1.0"))
        if not fx_rate.is_finite() or fx_rate <= Decimal("0"):
            fx_rate = Decimal("1.0")
    except (InvalidOperation, ValueError):
        fx_rate = Decimal("1.0")

    raw_budget = trip.get("budget_total")
    budget_orig = money_decimal(raw_budget) if raw_budget is not None else Decimal("0.00")
    has_budget = raw_budget is not None and budget_orig > Decimal("0.00")
    budget_brl = (
        (budget_orig * fx_rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if has_budget
        else Decimal("0.00")
    )

    split_mode = str(trip.get("split_mode") or "equal")
    if split_mode == "custom":
        try:
            p1_pct = Decimal(str(trip.get("custom_p1_pct") if trip.get("custom_p1_pct") is not None else 50))
        except (InvalidOperation, ValueError):
            p1_pct = Decimal("50.0")
        p1_pct = max(Decimal("0.0"), min(Decimal("100.0"), p1_pct)).quantize(
            Decimal("0.1"), rounding=ROUND_HALF_UP
        )
    elif split_mode == "proportional":
        inc1 = money_decimal(p1_monthly_income)
        inc2 = money_decimal(p2_monthly_income)
        total_inc = inc1 + inc2
        if total_inc > Decimal("0.00"):
            p1_pct = ((inc1 / total_inc) * Decimal("100")).quantize(
                Decimal("0.1"), rounding=ROUND_HALF_UP
            )
        else:
            p1_pct = Decimal("50.0")
    else:
        p1_pct = Decimal("50.0")
    p2_pct = (Decimal("100.0") - p1_pct).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)

    spent_total = Decimal("0.00")
    p1_paid = Decimal("0.00")
    p2_paid = Decimal("0.00")
    couple_paid = Decimal("0.00")
    p1_share = Decimal("0.00")
    p2_share = Decimal("0.00")
    p2_owes_p1 = Decimal("0.00")
    p1_owes_p2 = Decimal("0.00")

    decorated_entries: list[dict[str, Any]] = []
    for e in tagged_entries:
        if e.get("kind") != "expense":
            continue
        eff_raw = e.get("actual_amount") if e.get("actual_amount") is not None else e.get("amount")
        amt = money_decimal(eff_raw)
        if amt <= Decimal("0.00"):
            continue

        owner = str(e.get("owner") or "couple")
        eff_paid_by = str(e.get("paid_by_override") or e.get("default_paid_by") or owner)
        if eff_paid_by not in ("p1", "p2", "couple"):
            eff_paid_by = owner if owner in ("p1", "p2", "couple") else "couple"

        if owner == "p1":
            p1_part = amt
            p2_part = Decimal("0.00")
        elif owner == "p2":
            p1_part = Decimal("0.00")
            p2_part = amt
        else:
            ov = e.get("split_override_p1_pct")
            if ov is not None:
                try:
                    entry_p1_pct = max(
                        Decimal("0.0"), min(Decimal("100.0"), Decimal(str(ov)))
                    )
                except (InvalidOperation, ValueError):
                    entry_p1_pct = p1_pct
            else:
                entry_p1_pct = p1_pct
            p1_part = (amt * entry_p1_pct / Decimal("100")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            p2_part = amt - p1_part

        spent_total += amt
        p1_share += p1_part
        p2_share += p2_part

        if eff_paid_by == "p1":
            p1_paid += amt
            p2_owes_p1 += p2_part
        elif eff_paid_by == "p2":
            p2_paid += amt
            p1_owes_p2 += p1_part
        else:
            couple_paid += amt

        item = dict(e)
        item["amount_dec"] = float(amt)
        item["owner_label"] = person_label(owner, settings, couple_label)
        item["paid_by_label"] = person_label(eff_paid_by, settings, couple_label)
        item["date_label"] = format_date_br(e.get("purchase_date")) or str(e.get("start_month") or "")
        decorated_entries.append(item)

    remaining_brl = budget_brl - spent_total if has_budget else Decimal("0.00")
    spent_pct = Decimal("0.0")
    if has_budget and budget_brl > Decimal("0.00"):
        spent_pct = ((spent_total / budget_brl) * Decimal("100")).quantize(
            Decimal("0.1"), rounding=ROUND_HALF_UP
        )

    net = p2_owes_p1 - p1_owes_p2
    settlement_from = ""
    settlement_to = ""
    settlement_amount = Decimal("0.00")
    if net > Decimal("0.00"):
        settlement_from = person_label("p2", settings, couple_label)
        settlement_to = person_label("p1", settings, couple_label)
        settlement_amount = net
    elif net < Decimal("0.00"):
        settlement_from = person_label("p1", settings, couple_label)
        settlement_to = person_label("p2", settings, couple_label)
        settlement_amount = -net

    return {
        "currency_code": currency,
        "is_foreign": is_foreign,
        "fx_rate_display": f"{fx_rate:.4f}".rstrip("0").rstrip(".").replace(".", ","),
        "has_budget": has_budget,
        "budget_original": float(budget_orig),
        "budget_original_label": parse_fx_amount(budget_orig, currency) if has_budget else "",
        "budget_brl": float(budget_brl),
        "spent_total": float(spent_total),
        "remaining_brl": float(remaining_brl),
        "spent_pct_real": float(spent_pct),
        "spent_pct_bar": float(min(Decimal("100.0"), spent_pct)),
        "is_over_budget": has_budget and spent_total > budget_brl,
        "split_mode_label": SPLIT_MODE_MAP.get(split_mode, "50 / 50"),
        "p1_pct": float(p1_pct),
        "p2_pct": float(p2_pct),
        "p1_paid": float(p1_paid),
        "p2_paid": float(p2_paid),
        "couple_paid": float(couple_paid),
        "p1_share": float(p1_share),
        "p2_share": float(p2_share),
        "settlement_from": settlement_from,
        "settlement_to": settlement_to,
        "settlement_amount": float(settlement_amount),
        "entries": decorated_entries,
        "entries_count": len(decorated_entries),
    }


def _decorate_trip_summary(
    trip: dict[str, Any],
    tagged_entries: list[dict[str, Any]],
    settings: dict[str, Any],
    *,
    couple_label: str,
    p1_monthly_income: float,
    p2_monthly_income: float,
) -> dict[str, Any]:
    out = dict(trip)
    out["kind_label"] = TRIP_KIND_MAP.get(trip.get("kind") or "trip", "Viagem")
    out["status_label"] = TRIP_STATUS_MAP.get(trip.get("status") or "planning", "Planejando")
    out["start_date_br"] = format_date_br(trip.get("start_date"))
    out["end_date_br"] = format_date_br(trip.get("end_date"))
    out["budget_input"] = amount_to_input(trip.get("budget_total"))
    out["fx_rate_input"] = str(trip.get("fx_rate_to_brl") or "1").replace(".", ",")
    out["fin"] = compute_trip_financials(
        trip,
        tagged_entries,
        settings,
        couple_label=couple_label,
        p1_monthly_income=p1_monthly_income,
        p2_monthly_income=p2_monthly_income,
    )
    return out


def _decorate_recipe(row: dict[str, Any], *, default_aisle: str = "Mercearia") -> dict[str, Any]:
    item = dict(row)
    item["meal_kind_label"] = MEAL_KIND_MAP.get(item.get("meal_kind") or "dinner", "Jantar")
    item["is_favorite"] = bool(item.get("is_favorite"))
    ingredients = parse_ingredients(item.get("ingredients_json"), default_aisle=default_aisle)
    item["ingredients"] = ingredients
    item["ingredients_text"] = ingredients_to_text(ingredients)
    item["ingredients_count"] = len(ingredients)
    return item


def build_passeios_context(
    *,
    cost_tier: str = "",
    weather: str = "",
    status_filter: str = "",
    drawn_idea: dict[str, Any] | None = None,
    error_message: str = "",
    form_data: dict[str, Any] | None = None,
    notice: str = "",
) -> dict[str, Any]:
    shell = build_shell_context("planos")
    with db_session() as conn:
        all_rows = list_date_ideas(conn, cost_tier=cost_tier, weather=weather, status=status_filter)
    active_ideas = [_decorate_idea(r) for r in all_rows if r["status"] in ("idea", "planned")]
    done_ideas = [_decorate_idea(r) for r in all_rows if r["status"] == "done"]
    drawn = _decorate_idea(drawn_idea) if drawn_idea else None

    return {
        **shell,
        "plans_tab": "passeios",
        "cost_tiers": COST_TIERS,
        "weathers": WEATHERS,
        "durations": DURATIONS,
        "filter_cost_tier": cost_tier,
        "filter_weather": weather,
        "filter_status": status_filter,
        "active_ideas": active_ideas,
        "done_ideas": done_ideas,
        "drawn_idea": drawn,
        "today_iso": date.today().isoformat(),
        "error_message": error_message,
        "notice": notice,
        "form_data": form_data or {},
    }


def build_viagens_context(
    *,
    trip_kind: str = "",
    trip_status: str = "",
    error_message: str = "",
    form_data: dict[str, Any] | None = None,
    notice: str = "",
) -> dict[str, Any]:
    shell = build_shell_context("planos")
    st = shell["settings"]
    couple_lbl = shell["labels"].get("couple_label", "Casal")
    cur_m = current_month_str()
    with db_session() as conn:
        p1_inc, p2_inc = fetch_monthly_income_totals(conn, cur_m)
        raw_trips = list_trips(conn, kind=trip_kind, status=trip_status)
        trips_list: list[dict[str, Any]] = []
        for t in raw_trips:
            entries = fetch_trip_tagged_entries(conn, t.get("tag_name") or "")
            trips_list.append(
                _decorate_trip_summary(
                    t,
                    entries,
                    st,
                    couple_label=couple_lbl,
                    p1_monthly_income=p1_inc,
                    p2_monthly_income=p2_inc,
                )
            )
    return {
        **shell,
        "plans_tab": "viagens",
        "trip_kinds": TRIP_KINDS,
        "trip_statuses": TRIP_STATUSES,
        "split_modes": SPLIT_MODES,
        "currencies": CURRENCIES,
        "filter_trip_kind": trip_kind,
        "filter_trip_status": trip_status,
        "trips": trips_list,
        "error_message": error_message,
        "notice": notice,
        "form_data": form_data or {},
    }


def build_trip_detail_context(
    trip_id: int,
    *,
    packing_owner: str = "all",
    error_message: str = "",
    form_data: dict[str, Any] | None = None,
    notice: str = "",
) -> dict[str, Any] | None:
    shell = build_shell_context("planos")
    st = shell["settings"]
    couple_lbl = shell["labels"].get("couple_label", "Casal")
    cur_m = current_month_str()
    clean_owner = packing_owner if packing_owner in ("p1", "p2", "couple") else ""
    with db_session() as conn:
        raw_trip = get_trip(conn, trip_id)
        if not raw_trip:
            return None
        p1_inc, p2_inc = fetch_monthly_income_totals(conn, cur_m)
        entries = fetch_trip_tagged_entries(conn, raw_trip.get("tag_name") or "")
        days = list_trip_days(conn, trip_id)
        all_packing = list_trip_packing(conn, trip_id)
        filtered_packing = (
            [p for p in all_packing if p["owner"] == clean_owner]
            if clean_owner
            else all_packing
        )

    trip = _decorate_trip_summary(
        raw_trip,
        entries,
        st,
        couple_label=couple_lbl,
        p1_monthly_income=p1_inc,
        p2_monthly_income=p2_inc,
    )
    for d in days:
        d["day_date_br"] = format_date_br(d.get("day_date"))
    for p in filtered_packing:
        p["owner_label"] = person_label(p.get("owner"), st, couple_lbl)
        p["is_packed"] = bool(p.get("is_packed"))

    packing_total = len(all_packing)
    packing_done = sum(1 for p in all_packing if int(p.get("is_packed") or 0) == 1)
    next_day_order = max((int(d.get("day_order") or 0) for d in days), default=0) + 1

    return {
        **shell,
        "plans_tab": "viagens",
        "trip": trip,
        "trip_days": days,
        "packing_items": filtered_packing,
        "packing_owner": clean_owner or "all",
        "packing_total": packing_total,
        "packing_done": packing_done,
        "next_day_order": next_day_order,
        "trip_kinds": TRIP_KINDS,
        "trip_statuses": TRIP_STATUSES,
        "split_modes": SPLIT_MODES,
        "currencies": CURRENCIES,
        "error_message": error_message,
        "notice": notice,
        "form_data": form_data or {},
    }


def build_cozinha_context(
    *,
    week_start: str = "",
    meal_kind: str = "",
    media_kind: str = "",
    media_status: str = "",
    error_message: str = "",
    form_data: dict[str, Any] | None = None,
    notice: str = "",
) -> dict[str, Any]:
    shell = build_shell_context("planos")
    st = shell["settings"]
    couple_lbl = shell["labels"].get("couple_label", "Casal")
    custom_lists = shell["custom_lists"]
    media_kinds = custom_lists.get("media_kinds") or ["Filme", "Série", "Restaurante", "Livro", "Jogo", "Outro"]
    aisles = custom_lists.get("aisles") or ["Mercearia"]
    default_aisle = aisles[0] if aisles else "Mercearia"
    show_kitchen = bool(shell["enabled_modules"].get("cozinha", True))

    monday = monday_of_week(week_start)
    week_iso = monday.isoformat()
    prev_week = (monday - timedelta(days=7)).isoformat()
    next_week = (monday + timedelta(days=7)).isoformat()
    sunday = monday + timedelta(days=6)
    week_label = f"{format_date_short(week_iso)} a {format_date_short(sunday.isoformat())}"
    is_current_week = monday == monday_of_week(None)

    with db_session() as conn:
        raw_recipes = list_recipes(conn, meal_kind=meal_kind)
        all_recipes_raw = list_recipes(conn) if meal_kind else raw_recipes
        menu_rows = list_weekly_menu(conn, week_iso) if show_kitchen else []
        media_rows = list_media_shelf(conn, kind=media_kind, status=media_status)

    recipes = [_decorate_recipe(r, default_aisle=default_aisle) for r in raw_recipes]
    all_recipes = [_decorate_recipe(r, default_aisle=default_aisle) for r in all_recipes_raw]

    menu_map: dict[tuple[int, str], dict[str, Any]] = {}
    for mr in menu_rows:
        menu_map[(int(mr["weekday_num"]), str(mr["meal_slot"]))] = mr

    week_days: list[dict[str, Any]] = []
    for idx in range(7):
        day_date = monday + timedelta(days=idx)
        lunch = menu_map.get((idx, "lunch"))
        dinner = menu_map.get((idx, "dinner"))
        week_days.append(
            {
                "weekday_num": idx,
                "short": WEEKDAYS_SHORT_PT[idx],
                "full": WEEKDAYS_FULL_PT[idx],
                "date_iso": day_date.isoformat(),
                "date_short": format_date_short(day_date.isoformat()),
                "is_today": day_date == date.today(),
                "lunch": lunch,
                "dinner": dinner,
            }
        )

    media_items: list[dict[str, Any]] = []
    for m in media_rows:
        mi = dict(m)
        mi["status_label"] = MEDIA_STATUS_MAP.get(m.get("status") or "want", "Quero")
        mi["suggested_by_label"] = person_label(m.get("suggested_by"), st, couple_lbl)
        media_items.append(mi)

    return {
        **shell,
        "plans_tab": "cozinha",
        "show_kitchen": show_kitchen,
        "week_start_date": week_iso,
        "prev_week_date": prev_week,
        "next_week_date": next_week,
        "week_label": week_label,
        "is_current_week": is_current_week,
        "week_days": week_days,
        "recipes": recipes,
        "all_recipes": all_recipes,
        "meal_kinds": MEAL_KINDS,
        "filter_meal_kind": meal_kind,
        "media_kinds": media_kinds,
        "media_statuses": MEDIA_STATUSES,
        "filter_media_kind": media_kind,
        "filter_media_status": media_status,
        "media_items": media_items,
        "aisles": aisles,
        "error_message": error_message,
        "notice": notice,
        "form_data": form_data or {},
    }


def build_plans_page_context(
    *,
    tab: str = "passeios",
    cost_tier: str = "",
    weather: str = "",
    status_filter: str = "",
    trip_kind: str = "",
    trip_status: str = "",
    week_start: str = "",
    meal_kind: str = "",
    media_kind: str = "",
    media_status: str = "",
) -> dict[str, Any]:
    clean_tab = tab if tab in ("passeios", "viagens", "cozinha") else "passeios"
    if clean_tab == "viagens":
        return build_viagens_context(trip_kind=trip_kind, trip_status=trip_status)
    if clean_tab == "cozinha":
        return build_cozinha_context(
            week_start=week_start,
            meal_kind=meal_kind,
            media_kind=media_kind,
            media_status=media_status,
        )
    return build_passeios_context(
        cost_tier=cost_tier,
        weather=weather,
        status_filter=status_filter,
    )
