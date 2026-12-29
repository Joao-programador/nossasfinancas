from __future__ import annotations

import calendar
import re
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from core.config import MONTH_NAMES, WEEKDAYS_FULL, WEEKDAYS_SHORT
from core.customization import build_customization_context
from repositories.agenda import (
    fetch_agreements,
    fetch_events_for_month,
    fetch_events_in_range,
    fetch_grocery_preview,
    fetch_house_items_for_month,
    fetch_house_items_in_range,
    fetch_important_dates,
    fetch_linked_gift_date_ids,
    fetch_milestones,
    fetch_reminders,
    fetch_weekly_menu_preview,
)
from repositories.connection import db_session
from repositories.entries import fetch_entries_for_month
from repositories.settings import get_settings
from services.formatting import (
    current_month_str,
    effective_day,
    money_decimal,
    month_label,
    month_label_short,
    shift_month,
    valid_month,
)

ISO_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
MMDD_RE = re.compile(r"^(\d{1,2})-(\d{1,2})$")
DDMM_SLASH_RE = re.compile(r"^(\d{1,2})/(\d{1,2})$")
DDMMYYYY_SLASH_RE = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")
TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")

EVENT_CATEGORIES: list[tuple[str, str]] = [
    ("personal", "Pessoal"),
    ("couple", "Casal"),
    ("health", "Saúde"),
    ("work", "Trabalho"),
    ("home", "Casa"),
    ("trip", "Viagem"),
    ("social", "Amigos / Família"),
    ("other", "Outro"),
]
EVENT_CATEGORY_MAP = dict(EVENT_CATEGORIES)

IMPORTANT_DATE_KINDS: list[tuple[str, str]] = [
    ("anniversary", "Aniversário de relação"),
    ("birthday", "Aniversário"),
    ("document", "Documento"),
    ("contract", "Contrato"),
    ("health", "Saúde / Vacina"),
    ("other", "Outra data"),
]
IMPORTANT_DATE_KIND_MAP = dict(IMPORTANT_DATE_KINDS)

AGREEMENT_KINDS: list[tuple[str, str]] = [
    ("agreement", "Combinado da casa"),
    ("year_dream", "Sonho do ano"),
    ("bucket_list", "Lista para viver juntos"),
]
AGREEMENT_KIND_MAP = dict(AGREEMENT_KINDS)

MILESTONE_KINDS: list[tuple[str, str]] = [
    ("manual", "Marco do casal"),
    ("life_event", "Momento de vida"),
    ("goal_reached", "Meta alcançada"),
    ("debt_paid", "Dívida quitada"),
    ("auto", "Automático"),
]
MILESTONE_KIND_MAP = dict(MILESTONE_KINDS)

VALID_AGENDA_TABS = ("calendario", "datas", "lembretes")
VALID_OWNERS = ("p1", "p2", "couple")
VALID_REMINDER_FILTERS = ("active", "pinned", "done", "all")


def owner_display(owner: str, settings: dict[str, Any], labels: dict[str, str] | None = None) -> str:
    if owner == "p1":
        return str(settings.get("partner1_name") or "P1")
    if owner == "p2":
        return str(settings.get("partner2_name") or "P2")
    if labels and labels.get("couple_label"):
        return str(labels["couple_label"])
    return "Casal"


def parse_flag(raw: str | int | bool | None, default: bool = True) -> bool:
    if raw is None:
        return default
    if isinstance(raw, bool):
        return raw
    s = str(raw).strip().lower()
    if s in ("0", "false", "no", "off", ""):
        return False
    return True


def valid_iso_date(raw: str | None) -> str | None:
    if not raw:
        return None
    s = raw.strip()
    m = ISO_DATE_RE.match(s)
    if not m:
        return None
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        return date(y, mo, d).isoformat()
    except ValueError:
        return None


def valid_time_str(raw: str | None) -> str:
    if not raw:
        return ""
    s = raw.strip()
    if not s:
        return ""
    if TIME_RE.match(s):
        return s
    return ""


def parse_date_mmdd(raw: str | None) -> tuple[str | None, int | None]:
    if not raw:
        return None, None
    s = raw.strip()
    m_iso = ISO_DATE_RE.match(s)
    if m_iso:
        y, mo, d = int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))
        if not (1 <= mo <= 12 and 1 <= d <= 31):
            return None, None
        max_d = calendar.monthrange(y, mo)[1]
        if d > max_d:
            return None, None
        return f"{mo:02d}-{d:02d}", y

    m_mmdd = MMDD_RE.match(s)
    if m_mmdd:
        mo, d = int(m_mmdd.group(1)), int(m_mmdd.group(2))
        if not (1 <= mo <= 12 and 1 <= d <= 31):
            return None, None
        max_d = calendar.monthrange(2024, mo)[1]
        if d > max_d:
            return None, None
        return f"{mo:02d}-{d:02d}", None

    m_slash = DDMM_SLASH_RE.match(s)
    if m_slash:
        d, mo = int(m_slash.group(1)), int(m_slash.group(2))
        if not (1 <= mo <= 12 and 1 <= d <= 31):
            return None, None
        max_d = calendar.monthrange(2024, mo)[1]
        if d > max_d:
            return None, None
        return f"{mo:02d}-{d:02d}", None

    m_dmy = DDMMYYYY_SLASH_RE.match(s)
    if m_dmy:
        d, mo, y = int(m_dmy.group(1)), int(m_dmy.group(2)), int(m_dmy.group(3))
        if not (1 <= mo <= 12 and 1 <= d <= 31 and 1900 <= y <= 2100):
            return None, None
        max_d = calendar.monthrange(y, mo)[1]
        if d > max_d:
            return None, None
        return f"{mo:02d}-{d:02d}", y

    return None, None


def next_occurrence(
    mmdd: str,
    ref_today: date,
    is_annual: bool = True,
    exact_year: int | None = None,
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

    def _safe_date(year: int) -> date | None:
        max_d = calendar.monthrange(year, mon)[1]
        try:
            return date(year, mon, min(day, max_d))
        except ValueError:
            return None

    if not is_annual and exact_year:
        return _safe_date(int(exact_year))

    this_year = _safe_date(ref_today.year)
    if this_year and this_year >= ref_today:
        return this_year
    return _safe_date(ref_today.year + 1)


def _format_pt_br_short_date(iso_str: str | None) -> str:
    if not iso_str:
        return ""
    m = ISO_DATE_RE.match(iso_str.strip())
    if not m:
        return iso_str
    return f"{m.group(3)}/{m.group(2)}/{m.group(1)}"


def format_countdown_label(days_left: int) -> str:
    if days_left == 0:
        return "Hoje!"
    if days_left == 1:
        return "Amanhã"
    if days_left > 1:
        return f"Em {days_left} dias"
    if days_left == -1:
        return "Ontem"
    return f"Há {abs(days_left)} dias"


def _dates_falling_in_month(
    raw_dates: list[dict[str, Any]],
    month: str,
    settings: dict[str, Any],
    labels: dict[str, str],
) -> dict[int, list[dict[str, Any]]]:
    year, mon = map(int, month.split("-"))
    last_day = calendar.monthrange(year, mon)[1]
    by_day: dict[int, list[dict[str, Any]]] = {}

    for row in raw_dates:
        mmdd = str(row.get("date_mmdd") or "").strip()
        parts = mmdd.split("-")
        if len(parts) != 2:
            continue
        try:
            r_mon, r_day = int(parts[0]), int(parts[1])
        except ValueError:
            continue
        if r_mon != mon:
            continue
        is_annual = bool(row.get("is_annual", 1))
        exact_year = row.get("exact_year")
        if not is_annual and exact_year and int(exact_year) != year:
            continue
        eff_d = min(max(1, r_day), last_day)
        kind = str(row.get("kind") or "other")
        origin_year = row.get("origin_year")
        years_label = ""
        if origin_year is not None and year >= int(origin_year):
            diff_y = year - int(origin_year)
            if kind == "birthday" and diff_y > 0:
                years_label = f"{diff_y} anos"
            elif kind == "anniversary" and diff_y > 0:
                years_label = f"{diff_y} ano(s)"
            elif diff_y > 0:
                years_label = f"{diff_y} ano(s)"
        item = {
            **row,
            "day": eff_d,
            "kind_label": IMPORTANT_DATE_KIND_MAP.get(kind, "Data"),
            "owner_label": owner_display(str(row.get("owner") or "couple"), settings, labels),
            "years_label": years_label,
            "is_doc": kind in ("document", "contract", "health"),
        }
        by_day.setdefault(eff_d, []).append(item)

    return by_day


def _build_day_items(
    *,
    day: int,
    month: str,
    fin_entries_by_day: dict[int, list[dict[str, Any]]],
    events_by_day: dict[int, list[dict[str, Any]]],
    dates_by_day: dict[int, list[dict[str, Any]]],
    house_by_day: dict[int, list[dict[str, Any]]],
    layer_fin: bool,
    layer_ev: bool,
    layer_dt: bool,
    layer_house: bool,
) -> dict[str, Any]:
    year, mon = map(int, month.split("-"))
    last_day = calendar.monthrange(year, mon)[1]
    safe_day = min(max(1, int(day)), last_day)
    target_date = date(year, mon, safe_day)
    weekday_idx = target_date.weekday()
    weekday_name = WEEKDAYS_FULL[weekday_idx]
    day_label = f"{weekday_name}, {safe_day:02d} de {MONTH_NAMES[mon]}"

    fin_items = fin_entries_by_day.get(safe_day, []) if layer_fin else []
    ev_items = events_by_day.get(safe_day, []) if layer_ev else []
    dt_items = dates_by_day.get(safe_day, []) if layer_dt else []
    house_items = house_by_day.get(safe_day, []) if layer_house else []

    income_dec = sum(
        (money_decimal(e["amount"]) for e in fin_items if e["kind"] == "income"),
        Decimal("0.00"),
    )
    expense_dec = sum(
        (money_decimal(e["amount"]) for e in fin_items if e["kind"] == "expense"),
        Decimal("0.00"),
    )

    total_items = len(fin_items) + len(ev_items) + len(dt_items) + len(house_items)
    return {
        "selected_day": safe_day,
        "selected_date_iso": target_date.isoformat(),
        "selected_day_label": day_label,
        "fin_items": fin_items,
        "fin_income": float(income_dec),
        "fin_expense": float(expense_dec),
        "ev_items": ev_items,
        "dt_items": dt_items,
        "house_items": house_items,
        "total_items": total_items,
    }


def _collect_month_layers(
    conn,
    target_month: str,
    settings: dict[str, Any],
    labels: dict[str, str],
    *,
    layer_fin: bool,
    layer_ev: bool,
    layer_dt: bool,
    layer_house: bool,
) -> tuple[
    dict[int, list[dict[str, Any]]],
    dict[int, list[dict[str, Any]]],
    dict[int, list[dict[str, Any]]],
    dict[int, list[dict[str, Any]]],
]:
    fin_by_day: dict[int, list[dict[str, Any]]] = {}
    if layer_fin:
        for e in fetch_entries_for_month(conn, target_month):
            d = int(e.get("display_day") or effective_day(int(e["due_day"]), target_month))
            e_copy = dict(e)
            e_copy["owner_label"] = owner_display(str(e.get("owner") or "couple"), settings, labels)
            fin_by_day.setdefault(d, []).append(e_copy)

    ev_by_day: dict[int, list[dict[str, Any]]] = {}
    if layer_ev:
        for ev in fetch_events_for_month(conn, target_month):
            m = ISO_DATE_RE.match(str(ev.get("event_date") or ""))
            if not m:
                continue
            d = int(m.group(3))
            ev_copy = dict(ev)
            ev_copy["owner_label"] = owner_display(str(ev.get("owner") or "couple"), settings, labels)
            ev_copy["category_label"] = EVENT_CATEGORY_MAP.get(str(ev.get("category") or "personal"), "Pessoal")
            ev_by_day.setdefault(d, []).append(ev_copy)

    dt_by_day: dict[int, list[dict[str, Any]]] = {}
    if layer_dt:
        raw_dates = fetch_important_dates(conn)
        dt_by_day = _dates_falling_in_month(raw_dates, target_month, settings, labels)

    house_by_day: dict[int, list[dict[str, Any]]] = {}
    if layer_house:
        for h_item in fetch_house_items_for_month(conn, target_month):
            m = ISO_DATE_RE.match(str(h_item.get("date") or ""))
            if not m:
                continue
            d = int(m.group(3))
            h_copy = dict(h_item)
            h_copy["owner_label"] = owner_display(str(h_item.get("owner") or "couple"), settings, labels)
            house_by_day.setdefault(d, []).append(h_copy)

    return fin_by_day, ev_by_day, dt_by_day, house_by_day


def build_calendar_month_context(
    month: str,
    selected_day: int | None = None,
    *,
    layer_fin: bool = True,
    layer_ev: bool = True,
    layer_dt: bool = True,
    layer_house: bool = True,
    ref_today: date | None = None,
) -> dict[str, Any]:
    target_month = valid_month(month)
    today = ref_today or date.today()
    year, mon = map(int, target_month.split("-"))
    last_day = calendar.monthrange(year, mon)[1]
    is_cur_month = year == today.year and mon == today.month

    if selected_day is not None:
        safe_day = min(max(1, int(selected_day)), last_day)
    elif is_cur_month:
        safe_day = today.day
    else:
        safe_day = 1

    with db_session() as conn:
        settings = get_settings(conn)
        cust = build_customization_context(settings)
        labels = cust["labels"]
        fin_by_day, ev_by_day, dt_by_day, house_by_day = _collect_month_layers(
            conn,
            target_month,
            settings,
            labels,
            layer_fin=layer_fin,
            layer_ev=layer_ev,
            layer_dt=layer_dt,
            layer_house=layer_house,
        )

    cal = calendar.Calendar(firstweekday=6)  # Domingo primeiro
    raw_weeks = cal.monthdayscalendar(year, mon)
    weeks: list[list[dict[str, Any]]] = []
    for week in raw_weeks:
        row_cells: list[dict[str, Any]] = []
        for d in week:
            if d == 0:
                row_cells.append({"in_month": False, "day": 0})
                continue
            fin_list = fin_by_day.get(d, []) if layer_fin else []
            ev_list = ev_by_day.get(d, []) if layer_ev else []
            dt_list = dt_by_day.get(d, []) if layer_dt else []
            house_list = house_by_day.get(d, []) if layer_house else []

            inc_dec = sum(
                (money_decimal(e["amount"]) for e in fin_list if e["kind"] == "income"),
                Decimal("0.00"),
            )
            exp_dec = sum(
                (money_decimal(e["amount"]) for e in fin_list if e["kind"] == "expense"),
                Decimal("0.00"),
            )
            row_cells.append(
                {
                    "in_month": True,
                    "day": d,
                    "date_iso": f"{year:04d}-{mon:02d}-{d:02d}",
                    "is_today": is_cur_month and d == today.day,
                    "is_selected": d == safe_day,
                    "fin_income": float(inc_dec),
                    "fin_expense": float(exp_dec),
                    "fin_count": len(fin_list),
                    "ev_count": len(ev_list),
                    "dt_count": len(dt_list),
                    "house_count": len(house_list),
                    "has_any": bool(fin_list or ev_list or dt_list or house_list),
                    "aria_summary": _cell_aria_summary(
                        d, MONTH_NAMES[mon], float(inc_dec), float(exp_dec),
                        len(ev_list), len(dt_list), len(house_list),
                    ),
                }
            )
        weeks.append(row_cells)

    day_panel = _build_day_items(
        day=safe_day,
        month=target_month,
        fin_entries_by_day=fin_by_day,
        events_by_day=ev_by_day,
        dates_by_day=dt_by_day,
        house_by_day=house_by_day,
        layer_fin=layer_fin,
        layer_ev=layer_ev,
        layer_dt=layer_dt,
        layer_house=layer_house,
    )

    total_ev = sum(len(v) for v in ev_by_day.values())
    total_dt = sum(len(v) for v in dt_by_day.values())
    total_house = sum(len(v) for v in house_by_day.values())
    total_fin = sum(len(v) for v in fin_by_day.values())

    return {
        "month": target_month,
        "month_label": month_label(target_month),
        "month_label_short": month_label_short(target_month),
        "prev_month": shift_month(target_month, -1),
        "next_month": shift_month(target_month, 1),
        "current_month": current_month_str(),
        "is_current_month": is_cur_month,
        "weekdays": WEEKDAYS_SHORT,
        "weeks": weeks,
        "selected_day": safe_day,
        "layer_fin": layer_fin,
        "layer_ev": layer_ev,
        "layer_dt": layer_dt,
        "layer_house": layer_house,
        "layer_counts": {
            "fin": total_fin,
            "ev": total_ev,
            "dt": total_dt,
            "house": total_house,
        },
        "event_categories": EVENT_CATEGORIES,
        "day_panel": day_panel,
        "settings": settings,
        "labels": labels,
        "event_errors": {},
        "event_form": {},
    }


def _cell_aria_summary(
    day: int,
    month_name: str,
    inc: float,
    exp: float,
    ev_c: int,
    dt_c: int,
    house_c: int,
) -> str:
    parts = [f"Dia {day:02d} de {month_name}"]
    if inc > 0:
        parts.append("com entrada")
    if exp > 0:
        parts.append("com gasto")
    if ev_c > 0:
        parts.append(f"{ev_c} compromisso(s)")
    if dt_c > 0:
        parts.append(f"{dt_c} data(s) importante(s)")
    if house_c > 0:
        parts.append(f"{house_c} item(ns) da casa")
    return ", ".join(parts)


def build_day_panel_context(
    month: str,
    day: int,
    *,
    layer_fin: bool = True,
    layer_ev: bool = True,
    layer_dt: bool = True,
    layer_house: bool = True,
    event_errors: dict[str, str] | None = None,
    event_form: dict[str, str] | None = None,
    ref_today: date | None = None,
) -> dict[str, Any]:
    target_month = valid_month(month)
    with db_session() as conn:
        settings = get_settings(conn)
        cust = build_customization_context(settings)
        labels = cust["labels"]
        fin_by_day, ev_by_day, dt_by_day, house_by_day = _collect_month_layers(
            conn,
            target_month,
            settings,
            labels,
            layer_fin=layer_fin,
            layer_ev=layer_ev,
            layer_dt=layer_dt,
            layer_house=layer_house,
        )
    day_panel = _build_day_items(
        day=day,
        month=target_month,
        fin_entries_by_day=fin_by_day,
        events_by_day=ev_by_day,
        dates_by_day=dt_by_day,
        house_by_day=house_by_day,
        layer_fin=layer_fin,
        layer_ev=layer_ev,
        layer_dt=layer_dt,
        layer_house=layer_house,
    )
    return {
        "month": target_month,
        "selected_day": day_panel["selected_day"],
        "layer_fin": layer_fin,
        "layer_ev": layer_ev,
        "layer_dt": layer_dt,
        "layer_house": layer_house,
        "event_categories": EVENT_CATEGORIES,
        "day_panel": day_panel,
        "settings": settings,
        "labels": labels,
        "event_errors": event_errors or {},
        "event_form": event_form or {},
    }


def build_important_dates_list(
    conn,
    ref_today: date | None = None,
    settings: dict[str, Any] | None = None,
    labels: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    today = ref_today or date.today()
    st = settings if settings is not None else get_settings(conn)
    lbl = labels if labels is not None else build_customization_context(st)["labels"]
    raw_rows = fetch_important_dates(conn)
    linked_gift_ids = fetch_linked_gift_date_ids(conn)
    enriched: list[dict[str, Any]] = []

    for r in raw_rows:
        mmdd = str(r.get("date_mmdd") or "").strip()
        is_annual = bool(r.get("is_annual", 1))
        exact_year = int(r["exact_year"]) if r.get("exact_year") is not None else None
        occ = next_occurrence(mmdd, today, is_annual=is_annual, exact_year=exact_year)
        if occ is not None:
            days_left = (occ - today).days
            ddmm_label = occ.strftime("%d/%m") if is_annual else occ.strftime("%d/%m/%Y")
        else:
            days_left = 9999
            parts = mmdd.split("-")
            ddmm_label = f"{parts[1]}/{parts[0]}" if len(parts) == 2 else mmdd

        kind = str(r.get("kind") or "other")
        origin_year = int(r["origin_year"]) if r.get("origin_year") is not None else None
        age_note = ""
        years_count: int | None = None
        if origin_year is not None and occ is not None:
            diff_y = occ.year - origin_year
            if diff_y >= 0:
                years_count = diff_y
                if kind == "anniversary":
                    age_note = f"Faz {diff_y} ano(s)!" if diff_y != 1 else "Faz 1 ano!"
                elif kind == "birthday":
                    age_note = f"Completa {diff_y} anos" if diff_y != 1 else "Completa 1 ano"
                elif diff_y > 0:
                    age_note = f"{diff_y} ano(s)"

        remind = int(r.get("remind_days_before") or 0)
        gift_budget = float(money_decimal(r["gift_budget"])) if r.get("gift_budget") is not None else None
        is_doc = kind in ("document", "contract", "health")
        is_past_once = (not is_annual) and days_left < 0
        sort_group = 1 if is_past_once else 0

        enriched.append(
            {
                **r,
                "is_annual": is_annual,
                "next_date_iso": occ.isoformat() if occ else "",
                "ddmm_label": ddmm_label,
                "days_left": days_left,
                "countdown_label": format_countdown_label(days_left) if occ else "Data inválida",
                "years_count": years_count,
                "age_note": age_note,
                "kind_label": IMPORTANT_DATE_KIND_MAP.get(kind, "Data"),
                "owner_label": owner_display(str(r.get("owner") or "couple"), st, lbl),
                "gift_budget_val": gift_budget,
                "is_giftable": kind in ("birthday", "anniversary"),
                "is_doc": is_doc,
                "is_soon": 0 <= days_left <= max(remind, 7),
                "is_overdue": is_past_once,
                "has_linked_gift": int(r["id"]) in linked_gift_ids,
                "_sort_key": (sort_group, days_left if sort_group == 0 else -days_left, str(r.get("title") or "").lower()),
            }
        )

    enriched.sort(key=lambda x: x["_sort_key"])
    for item in enriched:
        item.pop("_sort_key", None)
    return enriched


def build_datas_context(
    month: str | None = None,
    *,
    kind_filter: str = "all",
    errors: dict[str, str] | None = None,
    form: dict[str, Any] | None = None,
    gift_notice: dict[str, str] | None = None,
    ref_today: date | None = None,
) -> dict[str, Any]:
    target_month = valid_month(month)
    with db_session() as conn:
        settings = get_settings(conn)
        cust = build_customization_context(settings)
        labels = cust["labels"]
        all_dates = build_important_dates_list(conn, ref_today=ref_today, settings=settings, labels=labels)

    valid_kinds = {"all", "celebrations", "documents"} | {k for k, _ in IMPORTANT_DATE_KINDS}
    clean_filter = kind_filter if kind_filter in valid_kinds else "all"
    if clean_filter == "celebrations":
        filtered = [d for d in all_dates if d["kind"] in ("anniversary", "birthday")]
    elif clean_filter == "documents":
        filtered = [d for d in all_dates if d["is_doc"]]
    elif clean_filter != "all":
        filtered = [d for d in all_dates if d["kind"] == clean_filter]
    else:
        filtered = all_dates

    soon_count = sum(1 for d in all_dates if d["is_soon"] and not d["is_overdue"])
    docs_count = sum(1 for d in all_dates if d["is_doc"])
    return {
        "month": target_month,
        "dates": filtered,
        "total_dates": len(all_dates),
        "soon_count": soon_count,
        "docs_count": docs_count,
        "kind_filter": clean_filter,
        "date_kinds": IMPORTANT_DATE_KINDS,
        "date_errors": errors or {},
        "date_form": form or {},
        "gift_notice": gift_notice,
        "settings": settings,
        "labels": labels,
    }


def build_lembretes_context(
    month: str | None = None,
    *,
    rem_filter: str = "active",
    rem_errors: dict[str, str] | None = None,
    rem_form: dict[str, Any] | None = None,
    agr_errors: dict[str, str] | None = None,
    agr_form: dict[str, Any] | None = None,
    ms_errors: dict[str, str] | None = None,
    ms_form: dict[str, Any] | None = None,
    notice: str = "",
) -> dict[str, Any]:
    target_month = valid_month(month)
    clean_rem_filter = rem_filter if rem_filter in VALID_REMINDER_FILTERS else "active"
    with db_session() as conn:
        settings = get_settings(conn)
        cust = build_customization_context(settings)
        labels = cust["labels"]
        reminders = fetch_reminders(conn, clean_rem_filter)
        all_rem_active = fetch_reminders(conn, "active")
        all_rem_pinned = fetch_reminders(conn, "pinned")
        all_rem_done = fetch_reminders(conn, "done")
        raw_agreements = fetch_agreements(conn)
        raw_milestones = fetch_milestones(conn)

    for r in reminders:
        r["owner_label"] = owner_display(str(r.get("owner") or "couple"), settings, labels)
        r["due_date_label"] = _format_pt_br_short_date(r.get("due_date"))
        r["is_pinned"] = bool(r.get("is_pinned"))
        r["is_done"] = bool(r.get("is_done"))

    grouped_agreements: dict[str, list[dict[str, Any]]] = {
        "agreement": [],
        "year_dream": [],
        "bucket_list": [],
    }
    for a in raw_agreements:
        k = str(a.get("kind") or "agreement")
        if k not in grouped_agreements:
            k = "agreement"
        a_copy = dict(a)
        a_copy["is_done"] = bool(a.get("is_done"))
        a_copy["kind_label"] = AGREEMENT_KIND_MAP.get(k, "Combinado")
        grouped_agreements[k].append(a_copy)

    milestones: list[dict[str, Any]] = []
    for m in raw_milestones:
        m_copy = dict(m)
        m_month = str(m.get("month") or "")
        m_copy["month_label"] = month_label_short(m_month) if len(m_month) == 7 else m_month
        m_copy["kind_label"] = MILESTONE_KIND_MAP.get(str(m.get("kind") or "manual"), "Marco")
        milestones.append(m_copy)

    return {
        "month": target_month,
        "current_month": current_month_str(),
        "current_year": date.today().year,
        "rem_filter": clean_rem_filter,
        "reminders": reminders,
        "rem_counts": {
            "active": len(all_rem_active),
            "pinned": len(all_rem_pinned),
            "done": len(all_rem_done),
        },
        "agreements_grouped": grouped_agreements,
        "agreement_kinds": AGREEMENT_KINDS,
        "milestones": milestones,
        "milestone_kinds": MILESTONE_KINDS,
        "rem_errors": rem_errors or {},
        "rem_form": rem_form or {},
        "agr_errors": agr_errors or {},
        "agr_form": agr_form or {},
        "ms_errors": ms_errors or {},
        "ms_form": ms_form or {},
        "notice": notice,
        "settings": settings,
        "labels": labels,
    }


def build_agenda_page_context(
    tab: str = "calendario",
    month: str | None = None,
    day: int | None = None,
    *,
    layer_fin: bool = True,
    layer_ev: bool = True,
    layer_dt: bool = True,
    layer_house: bool = True,
    kind_filter: str = "all",
    rem_filter: str = "active",
) -> dict[str, Any]:
    clean_tab = tab if tab in VALID_AGENDA_TABS else "calendario"
    target_month = valid_month(month)
    ctx: dict[str, Any] = {
        "agenda_tab": clean_tab,
        "month": target_month,
    }
    if clean_tab == "calendario":
        ctx.update(
            build_calendar_month_context(
                target_month,
                selected_day=day,
                layer_fin=layer_fin,
                layer_ev=layer_ev,
                layer_dt=layer_dt,
                layer_house=layer_house,
            )
        )
    elif clean_tab == "datas":
        ctx.update(build_datas_context(target_month, kind_filter=kind_filter))
    else:
        ctx.update(build_lembretes_context(target_month, rem_filter=rem_filter))
    return ctx


def build_sunday_checkin_context(ref_today: date | None = None) -> dict[str, Any]:
    today = ref_today or date.today()
    end_7 = today + timedelta(days=7)
    start_iso = today.isoformat()
    end_iso = end_7.isoformat()

    # Segunda da proxima semana (no domingo) ou segunda da semana corrente
    if today.weekday() == 6:
        week_start = today + timedelta(days=1)
    else:
        week_start = today - timedelta(days=today.weekday())
    week_start_iso = week_start.isoformat()
    months_to_check = {start_iso[:7], end_iso[:7]}

    with db_session() as conn:
        settings = get_settings(conn)
        cust = build_customization_context(settings)
        labels = cust["labels"]

        # 1. Proximos 7 dias: compromissos + contas + datas importantes
        upcoming_events = fetch_events_in_range(conn, start_iso, end_iso)
        for ev in upcoming_events:
            ev["date_label"] = _format_pt_br_short_date(ev.get("event_date"))
            ev["owner_label"] = owner_display(str(ev.get("owner") or "couple"), settings, labels)

        upcoming_bills: list[dict[str, Any]] = []
        for m in sorted(months_to_check):
            year, mon = map(int, m.split("-"))
            for e in fetch_entries_for_month(conn, m):
                if e.get("is_done"):
                    continue
                if e.get("kind") != "expense":
                    continue
                d_num = int(e.get("display_day") or effective_day(int(e["due_day"]), m))
                e_date = date(year, mon, d_num)
                if today <= e_date <= end_7:
                    e_copy = dict(e)
                    e_copy["date_iso"] = e_date.isoformat()
                    e_copy["date_label"] = e_date.strftime("%d/%m")
                    e_copy["owner_label"] = owner_display(str(e.get("owner") or "couple"), settings, labels)
                    upcoming_bills.append(e_copy)
        upcoming_bills.sort(key=lambda x: (x["date_iso"], x.get("title", "")))

        all_dates = build_important_dates_list(conn, ref_today=today, settings=settings, labels=labels)
        upcoming_dates = [d for d in all_dates if 0 <= int(d["days_left"]) <= 7]

        # 2. Tarefas e consertos da semana
        week_house_items = fetch_house_items_in_range(conn, start_iso, end_iso)
        for item in week_house_items:
            item["date_label"] = _format_pt_br_short_date(item.get("date"))
            item["owner_label"] = owner_display(str(item.get("owner") or "couple"), settings, labels)

        # 3. Mercado e cardapio
        grocery_preview = fetch_grocery_preview(conn, limit=8)
        menu_raw = fetch_weekly_menu_preview(conn, week_start_iso)
        menu_preview = []
        for m_row in menu_raw:
            wd = int(m_row.get("weekday_num") or 0)
            wd_name = WEEKDAYS_FULL[wd] if 0 <= wd <= 6 else ""
            slot_label = "Almoço" if m_row.get("meal_slot") == "lunch" else "Jantar"
            meal_name = str(m_row.get("recipe_title") or m_row.get("custom_meal") or "").strip()
            if meal_name:
                menu_preview.append(
                    {
                        "weekday": wd_name,
                        "slot": slot_label,
                        "meal": meal_name,
                    }
                )

        # 4. Lembretes fixados atuais
        pinned_reminders = fetch_reminders(conn, "pinned")
        for r in pinned_reminders:
            r["owner_label"] = owner_display(str(r.get("owner") or "couple"), settings, labels)

    return {
        "today_iso": start_iso,
        "end_7_iso": end_iso,
        "today_label": today.strftime("%d/%m"),
        "end_7_label": end_7.strftime("%d/%m"),
        "week_start_iso": week_start_iso,
        "upcoming_events": upcoming_events,
        "upcoming_bills": upcoming_bills,
        "upcoming_dates": upcoming_dates,
        "week_house_items": week_house_items,
        "grocery_preview": grocery_preview,
        "menu_preview": menu_preview[:6],
        "pinned_reminders": pinned_reminders[:5],
        "settings": settings,
        "labels": labels,
        "error": "",
        "focus_text": "",
        "focus_owner": "couple",
    }
