from __future__ import annotations

import calendar
import json
import re
import sqlite3
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Any
from urllib.parse import urlencode

from repositories.house import (
    list_home_assets,
    list_home_vault,
    list_house_checklists,
    list_house_repairs,
    list_house_tasks,
    list_maintenance_plans,
    list_service_providers,
    list_task_logs_since,
)
from services.formatting import amount_to_input, money_decimal

ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

VALID_SUBTABS = ("tarefas", "consertos", "cofre")

FREQUENCY_OPTIONS: list[tuple[str, str]] = [
    ("once", "Uma vez"),
    ("daily", "Diária"),
    ("twice_week", "2x por semana"),
    ("weekly", "Semanal"),
    ("biweekly", "Quinzenal"),
    ("monthly", "Mensal"),
]
FREQUENCY_LABELS: dict[str, str] = dict(FREQUENCY_OPTIONS)
FREQUENCY_DELTAS_DAYS: dict[str, int] = {
    "daily": 1,
    "twice_week": 3,
    "weekly": 7,
    "biweekly": 14,
    "monthly": 30,
}

ASSIGN_MODE_KEYS = ("p1", "p2", "rotate", "anyone", "together")

URGENCY_OPTIONS: list[tuple[str, str, str]] = [
    ("urgent", "Urgente", "is-red"),
    ("month", "Este mês", "is-amber"),
    ("later", "Quando der", "is-muted"),
]
URGENCY_MAP: dict[str, tuple[str, str]] = {k: (lbl, cls) for k, lbl, cls in URGENCY_OPTIONS}

REPAIR_STATUS_OPTIONS: list[tuple[str, str, str]] = [
    ("open", "Aberto", "is-red"),
    ("quoting", "Orçando", "is-amber"),
    ("scheduled", "Agendado", "is-rose"),
    ("done", "Concluído", "is-green"),
]
REPAIR_STATUS_MAP: dict[str, tuple[str, str]] = {k: (lbl, cls) for k, lbl, cls in REPAIR_STATUS_OPTIONS}

PROVIDER_RATING_OPTIONS: list[tuple[str, str, str]] = [
    ("favorite", "Favorito", "is-green"),
    ("recommended", "Indicado", "is-rose"),
    ("avoid", "Evitar", "is-red"),
]
PROVIDER_RATING_MAP: dict[str, tuple[str, str]] = {k: (lbl, cls) for k, lbl, cls in PROVIDER_RATING_OPTIONS}

VAULT_SECTION_OPTIONS: list[tuple[str, str]] = [
    ("house", "Casa & Imóvel"),
    ("contracts", "Contratos & Garantias"),
    ("utilities", "Contas & Acessos"),
    ("health", "Saúde"),
    ("pets", "Pets"),
    ("emergency", "Emergência"),
]
VAULT_SECTION_LABELS: dict[str, str] = dict(VAULT_SECTION_OPTIONS)


def parse_iso_date(raw: str | None) -> date | None:
    if not raw:
        return None
    text = str(raw).strip()[:10]
    if not ISO_DATE_RE.match(text):
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def format_date_br(raw: str | None) -> str:
    d = parse_iso_date(raw)
    if not d:
        return ""
    return d.strftime("%d/%m/%Y")


def add_months(base_date: date, months: int) -> date:
    total_months = (base_date.year * 12 + (base_date.month - 1)) + int(months)
    year, month_idx = divmod(total_months, 12)
    month = month_idx + 1
    last_day = calendar.monthrange(year, month)[1]
    day = min(base_date.day, last_day)
    return date(year, month, day)


def days_until(raw: str | None, today: date | None = None) -> int | None:
    target = parse_iso_date(raw)
    if not target:
        return None
    ref = today or date.today()
    return (target - ref).days


def compute_next_task_completion(
    task: dict[str, Any],
    done_by: str | None,
    today: date | None = None,
) -> dict[str, Any]:
    ref = today or date.today()
    freq = str(task.get("frequency") or "weekly")
    assign_mode = str(task.get("assign_mode") or "rotate")
    cur_assignee = str(task.get("current_assignee") or "p1")

    clean_done_by = done_by if done_by in ("p1", "p2", "couple") else ""
    if not clean_done_by:
        if assign_mode == "p1":
            clean_done_by = "p1"
        elif assign_mode == "p2":
            clean_done_by = "p2"
        elif assign_mode == "together":
            clean_done_by = "couple"
        elif cur_assignee in ("p1", "p2", "couple"):
            clean_done_by = cur_assignee
        else:
            clean_done_by = "couple"

    new_is_active = 1
    next_due_date: str | None
    if freq == "once":
        new_is_active = 0
        next_due_date = task.get("next_due_date") or ref.isoformat()
    else:
        delta = FREQUENCY_DELTAS_DAYS.get(freq, 7)
        next_due_date = (ref + timedelta(days=delta)).isoformat()

    new_assignee = cur_assignee
    if assign_mode == "rotate":
        if cur_assignee == "p1":
            new_assignee = "p2"
        elif cur_assignee == "p2":
            new_assignee = "p1"
        else:
            new_assignee = "p2" if clean_done_by == "p1" else "p1"
    elif assign_mode == "p1":
        new_assignee = "p1"
    elif assign_mode == "p2":
        new_assignee = "p2"
    elif assign_mode == "together":
        new_assignee = "couple"

    return {
        "done_by": clean_done_by,
        "done_date": ref.isoformat(),
        "next_due_date": next_due_date,
        "new_assignee": new_assignee,
        "new_is_active": new_is_active,
        "effort_minutes": max(1, int(task.get("effort_minutes") or 15)),
    }


def parse_checklist_items(raw_json: str | None) -> list[dict[str, Any]]:
    if not raw_json:
        return []
    try:
        parsed = json.loads(raw_json)
    except (TypeError, ValueError):
        return []
    if not isinstance(parsed, list):
        return []
    items: list[dict[str, Any]] = []
    for idx, entry in enumerate(parsed):
        if isinstance(entry, dict):
            text = str(entry.get("text") or "").strip()
            if not text:
                continue
            item_id = str(entry.get("id") or f"item-{idx + 1}")
            items.append({"id": item_id, "text": text, "done": bool(entry.get("done"))})
        elif isinstance(entry, str) and entry.strip():
            items.append({"id": f"item-{idx + 1}", "text": entry.strip(), "done": False})
    return items


def clean_tel_href(phone: str | None) -> str:
    if not phone:
        return ""
    raw = str(phone).strip()
    has_plus = raw.startswith("+")
    digits = "".join(ch for ch in raw if ch.isdigit())
    if not digits:
        return ""
    return f"tel:+{digits}" if has_plus else f"tel:{digits}"


def _person_label(code: str | None, p1_name: str, p2_name: str, couple_label: str) -> str:
    if code == "p1":
        return p1_name
    if code == "p2":
        return p2_name
    return couple_label


def _assign_mode_options(p1_name: str, p2_name: str) -> list[tuple[str, str]]:
    return [
        ("rotate", "Revezar"),
        ("p1", f"Só {p1_name}"),
        ("p2", f"Só {p2_name}"),
        ("anyone", "Quem puder"),
        ("together", "Juntos"),
    ]


def _due_indicator(days_left: int | None) -> tuple[str, str]:
    if days_left is None:
        return ("Sem data", "is-muted")
    if days_left < 0:
        late = abs(days_left)
        return (f"Atrasada {late}d", "is-red")
    if days_left == 0:
        return ("Hoje", "is-amber")
    if days_left <= 3:
        return (f"Em {days_left}d", "is-amber")
    return (f"Em {days_left}d", "is-green")


def _maintenance_indicator(days_left: int | None) -> tuple[str, str]:
    if days_left is None:
        return ("Sem data", "is-muted")
    if days_left < 0:
        return (f"Vencida ({abs(days_left)}d)", "is-red")
    if days_left <= 30:
        if days_left == 0:
            return ("Vence hoje", "is-amber")
        return (f"Em {days_left}d", "is-amber")
    return (f"Em dia ({days_left}d)", "is-green")


def _warranty_indicator(days_left: int | None) -> tuple[str, str]:
    if days_left is None:
        return ("Sem garantia", "is-muted")
    if days_left < 0:
        return ("Expirada", "is-red")
    if days_left <= 30:
        return (f"Vence em {days_left}d", "is-amber")
    return ("Ativa", "is-green")


def _vault_expiry_indicator(days_left: int | None) -> tuple[str, str]:
    if days_left is None:
        return ("", "is-muted")
    if days_left < 0:
        return (f"Vencido ({abs(days_left)}d)", "is-red")
    if days_left <= 30:
        return (f"Vence em {days_left}d", "is-amber")
    return ("Em dia", "is-green")


def build_tasks_context(
    conn: sqlite3.Connection,
    settings: dict[str, Any],
    labels: dict[str, str],
    custom_lists: dict[str, list[str]],
    today: date | None = None,
) -> dict[str, Any]:
    ref = today or date.today()
    p1_name = str(settings.get("partner1_name") or "Pessoa 1")
    p2_name = str(settings.get("partner2_name") or "Pessoa 2")
    couple_label = str(labels.get("couple_label") or "Casal")
    mode_opts = _assign_mode_options(p1_name, p2_name)
    mode_labels = dict(mode_opts)

    raw_tasks = list_house_tasks(conn, active_only=True)
    tasks: list[dict[str, Any]] = []
    overdue_count = 0
    due_today_count = 0

    for t in raw_tasks:
        dleft = days_until(t.get("next_due_date"), ref)
        due_label, due_cls = _due_indicator(dleft)
        if dleft is not None and dleft < 0:
            overdue_count += 1
        elif dleft == 0:
            due_today_count += 1
        amode = str(t.get("assign_mode") or "rotate")
        cur_a = str(t.get("current_assignee") or "p1")
        tasks.append(
            {
                **t,
                "frequency_label": FREQUENCY_LABELS.get(str(t.get("frequency")), "Semanal"),
                "assign_mode_label": mode_labels.get(amode, "Revezar"),
                "assignee_label": (
                    "Quem puder"
                    if amode == "anyone"
                    else (
                        "Juntos"
                        if amode == "together"
                        else _person_label(cur_a, p1_name, p2_name, couple_label)
                    )
                ),
                "last_done_by_label": (
                    _person_label(t.get("last_done_by"), p1_name, p2_name, couple_label)
                    if t.get("last_done_by")
                    else ""
                ),
                "due_date_br": format_date_br(t.get("next_due_date")),
                "last_done_date_br": format_date_br(t.get("last_done_date")),
                "days_left": dleft,
                "due_badge_label": due_label,
                "due_badge_cls": due_cls,
            }
        )

    archived_raw = list_house_tasks(conn, active_only=False)
    archived_tasks = [
        {
            **t,
            "last_done_date_br": format_date_br(t.get("last_done_date")),
            "last_done_by_label": (
                _person_label(t.get("last_done_by"), p1_name, p2_name, couple_label)
                if t.get("last_done_by")
                else ""
            ),
        }
        for t in archived_raw[:15]
    ]

    # Termometro colaborativo dos ultimos 7 dias (inclusive hoje)
    since_date = (ref - timedelta(days=6)).isoformat()
    logs = list_task_logs_since(conn, since_date)
    p1_min = 0
    p2_min = 0
    couple_min = 0
    for lg in logs:
        mins = max(0, int(lg.get("effort_minutes") or 0))
        who = str(lg.get("done_by") or "couple")
        if who == "p1":
            p1_min += mins
        elif who == "p2":
            p2_min += mins
        else:
            couple_min += mins

    total_min = p1_min + p2_min + couple_min
    if total_min > 0:
        d_total = Decimal(str(total_min))
        p1_pct = int((Decimal(str(p1_min)) * Decimal("100") / d_total).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        p2_pct = int((Decimal(str(p2_min)) * Decimal("100") / d_total).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        couple_pct = max(0, 100 - p1_pct - p2_pct)
    else:
        p1_pct = 0
        p2_pct = 0
        couple_pct = 0

    thermometer = {
        "since_br": format_date_br(since_date),
        "p1_name": p1_name,
        "p2_name": p2_name,
        "couple_label": couple_label,
        "p1_minutes": p1_min,
        "p2_minutes": p2_min,
        "couple_minutes": couple_min,
        "total_minutes": total_min,
        "p1_pct": p1_pct,
        "p2_pct": p2_pct,
        "couple_pct": couple_pct,
        "logs_count": len(logs),
    }

    # Checklists reutilizaveis
    raw_checklists = list_house_checklists(conn)
    checklists: list[dict[str, Any]] = []
    for cl in raw_checklists:
        items = parse_checklist_items(cl.get("items_json"))
        total_items = len(items)
        done_items = sum(1 for it in items if it["done"])
        pct = int((Decimal(str(done_items)) * Decimal("100") / Decimal(str(total_items))).quantize(Decimal("1"), rounding=ROUND_HALF_UP)) if total_items > 0 else 0
        checklists.append(
            {
                "id": cl["id"],
                "title": cl["title"],
                "description": cl["description"],
                "items": items,
                "total_count": total_items,
                "done_count": done_items,
                "progress_pct": pct,
            }
        )

    return {
        "tasks": tasks,
        "archived_tasks": archived_tasks,
        "overdue_count": overdue_count,
        "due_today_count": due_today_count,
        "thermometer": thermometer,
        "checklists": checklists,
        "rooms": custom_lists.get("rooms") or ["Geral"],
        "frequency_options": FREQUENCY_OPTIONS,
        "assign_mode_options": mode_opts,
        "today_iso": ref.isoformat(),
    }


def build_repairs_context(
    conn: sqlite3.Connection,
    settings: dict[str, Any],
    labels: dict[str, str],
    custom_lists: dict[str, list[str]],
    *,
    status_filter: str = "",
    room_filter: str = "",
    today: date | None = None,
) -> dict[str, Any]:
    ref = today or date.today()
    clean_status = status_filter if status_filter in REPAIR_STATUS_MAP else ""
    clean_room = room_filter.strip()

    raw_repairs = list_house_repairs(conn, status_filter=clean_status, room_filter=clean_room)
    all_repairs = list_house_repairs(conn)
    providers = list_service_providers(conn)

    est_total = Decimal("0.00")
    actual_total = Decimal("0.00")
    open_count = 0
    for ar in all_repairs:
        st = str(ar.get("status") or "open")
        if st != "done":
            open_count += 1
            if ar.get("estimated_cost") is not None:
                est_total += money_decimal(ar.get("estimated_cost"))
        else:
            if ar.get("actual_cost") is not None:
                actual_total += money_decimal(ar.get("actual_cost"))
            elif ar.get("estimated_cost") is not None:
                actual_total += money_decimal(ar.get("estimated_cost"))

    repairs: list[dict[str, Any]] = []
    for r in raw_repairs:
        urg_label, urg_cls = URGENCY_MAP.get(str(r.get("urgency")), ("Este mês", "is-amber"))
        st_label, st_cls = REPAIR_STATUS_MAP.get(str(r.get("status")), ("Aberto", "is-red"))
        launch_amount_val = r.get("actual_cost") if r.get("actual_cost") is not None else r.get("estimated_cost")
        launch_params = {
            "kind": "expense",
            "category": "Moradia",
            "owner": "couple",
            "title": str(r.get("title") or "")[:60],
            "amount": amount_to_input(launch_amount_val) if launch_amount_val is not None else "",
            "from_repair_id": str(r["id"]),
        }
        repairs.append(
            {
                **r,
                "urgency_label": urg_label,
                "urgency_cls": urg_cls,
                "status_label": st_label,
                "status_cls": st_cls,
                "scheduled_date_br": format_date_br(r.get("scheduled_date")),
                "estimated_cost_input": amount_to_input(r.get("estimated_cost")),
                "actual_cost_input": amount_to_input(r.get("actual_cost")),
                "provider_tel_href": clean_tel_href(r.get("provider_phone")),
                "launch_expense_url": "/modal/entry/new?" + urlencode(launch_params),
            }
        )

    raw_plans = list_maintenance_plans(conn)
    maintenance_plans: list[dict[str, Any]] = []
    overdue_plans = 0
    soon_plans = 0
    for mp in raw_plans:
        dleft = days_until(mp.get("next_due_date"), ref)
        ind_label, ind_cls = _maintenance_indicator(dleft)
        if dleft is not None and dleft < 0:
            overdue_plans += 1
        elif dleft is not None and dleft <= 30:
            soon_plans += 1
        maintenance_plans.append(
            {
                **mp,
                "last_done_date_br": format_date_br(mp.get("last_done_date")),
                "next_due_date_br": format_date_br(mp.get("next_due_date")),
                "estimated_cost_input": amount_to_input(mp.get("estimated_cost")),
                "days_left": dleft,
                "indicator_label": ind_label,
                "indicator_cls": ind_cls,
            }
        )

    return {
        "repairs": repairs,
        "repairs_summary": {
            "open_count": open_count,
            "total_estimated_cost": est_total,
            "total_actual_cost": actual_total,
            "overdue_plans": overdue_plans,
            "soon_plans": soon_plans,
        },
        "maintenance_plans": maintenance_plans,
        "providers": providers,
        "rooms": custom_lists.get("rooms") or ["Geral"],
        "urgency_options": URGENCY_OPTIONS,
        "repair_status_options": REPAIR_STATUS_OPTIONS,
        "filter_status": clean_status,
        "filter_room": clean_room,
        "today_iso": ref.isoformat(),
    }


def build_cofre_context(
    conn: sqlite3.Connection,
    settings: dict[str, Any],
    labels: dict[str, str],
    custom_lists: dict[str, list[str]],
    enabled_modules: dict[str, bool],
    *,
    provider_q: str = "",
    vault_section: str = "",
    today: date | None = None,
) -> dict[str, Any]:
    ref = today or date.today()
    clean_q = (provider_q or "").strip()
    clean_section = vault_section if vault_section in VAULT_SECTION_LABELS else ""

    raw_assets = list_home_assets(conn)
    assets: list[dict[str, Any]] = []
    assets_total_value = Decimal("0.00")
    for a in raw_assets:
        if a.get("purchase_price") is not None:
            assets_total_value += money_decimal(a.get("purchase_price"))
        wleft = days_until(a.get("warranty_until"), ref)
        wlabel, wcls = _warranty_indicator(wleft)
        assets.append(
            {
                **a,
                "purchase_date_br": format_date_br(a.get("purchase_date")),
                "warranty_until_br": format_date_br(a.get("warranty_until")),
                "purchase_price_input": amount_to_input(a.get("purchase_price")),
                "warranty_days_left": wleft,
                "warranty_badge_label": wlabel,
                "warranty_badge_cls": wcls,
            }
        )

    raw_providers = list_service_providers(conn, search_q=clean_q)
    providers: list[dict[str, Any]] = []
    for p in raw_providers:
        rlabel, rcls = PROVIDER_RATING_MAP.get(str(p.get("rating")), ("Indicado", "is-rose"))
        providers.append(
            {
                **p,
                "rating_label": rlabel,
                "rating_cls": rcls,
                "tel_href": clean_tel_href(p.get("phone")),
                "last_price_input": amount_to_input(p.get("last_price")),
            }
        )

    all_vault_raw = list_home_vault(conn)
    has_pet_items = any(str(item.get("section")) == "pets" for item in all_vault_raw)
    show_pets_section = bool(enabled_modules.get("pets")) or has_pet_items

    visible_section_options = [
        (sec_key, sec_lbl)
        for sec_key, sec_lbl in VAULT_SECTION_OPTIONS
        if sec_key != "pets" or show_pets_section
    ]

    filtered_vault_raw = list_home_vault(conn, section_filter=clean_section)
    vault_items: list[dict[str, Any]] = []
    vault_groups_map: dict[str, list[dict[str, Any]]] = {}
    for vi in filtered_vault_raw:
        sec = str(vi.get("section") or "house")
        if sec == "pets" and not show_pets_section:
            continue
        eleft = days_until(vi.get("expires_on"), ref)
        elabel, ecls = _vault_expiry_indicator(eleft)
        enriched = {
            **vi,
            "section_label": VAULT_SECTION_LABELS.get(sec, sec),
            "expires_on_br": format_date_br(vi.get("expires_on")),
            "expiry_days_left": eleft,
            "expiry_badge_label": elabel,
            "expiry_badge_cls": ecls,
            "is_sensitive_bool": bool(vi.get("is_sensitive")),
        }
        vault_items.append(enriched)
        vault_groups_map.setdefault(sec, []).append(enriched)

    vault_groups: list[dict[str, Any]] = []
    for sec_key, sec_lbl in visible_section_options:
        items_in_sec = vault_groups_map.get(sec_key, [])
        if items_in_sec:
            vault_groups.append({"key": sec_key, "label": sec_lbl, "items": items_in_sec})

    return {
        "assets": assets,
        "assets_total_value": assets_total_value,
        "providers": providers,
        "provider_q": clean_q,
        "vault_items": vault_items,
        "vault_groups": vault_groups,
        "vault_section": clean_section,
        "vault_section_options": visible_section_options,
        "show_pets_section": show_pets_section,
        "rooms": custom_lists.get("rooms") or ["Geral"],
        "provider_specialties": custom_lists.get("provider_specialties") or ["Outros"],
        "provider_rating_options": PROVIDER_RATING_OPTIONS,
        "today_iso": ref.isoformat(),
    }
