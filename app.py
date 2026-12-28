from __future__ import annotations

import calendar
import csv
import io
import math
import re
from collections import defaultdict
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Any, AsyncIterator

from fastapi import FastAPI, Form, HTTPException, Query, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

import db

BASE_DIR = Path(__file__).resolve().parent


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    db.init_db()
    yield


app = FastAPI(title="Nossas Finanças", docs_url=None, redoc_url=None, lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=500)


@app.middleware("http")
async def cache_static_headers(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "public, max-age=3600"
    return response


app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
MONTH_NAMES = [
    "",
    "Janeiro",
    "Fevereiro",
    "Março",
    "Abril",
    "Maio",
    "Junho",
    "Julho",
    "Agosto",
    "Setembro",
    "Outubro",
    "Novembro",
    "Dezembro",
]
MONTH_NAMES_SHORT = [
    "",
    "Jan",
    "Fev",
    "Mar",
    "Abr",
    "Mai",
    "Jun",
    "Jul",
    "Ago",
    "Set",
    "Out",
    "Nov",
    "Dez",
]
WEEKDAYS_SHORT = ["Dom", "Seg", "Ter", "Qua", "Qui", "Sex", "Sáb"]
WEEKDAYS_FULL = [
    "Segunda",
    "Terça",
    "Quarta",
    "Quinta",
    "Sexta",
    "Sábado",
    "Domingo",
]


def format_brl(value: float, show_sign: bool = False) -> str:
    sign = ""
    if value < -0.004:
        sign = "-"
    elif show_sign and value > 0.004:
        sign = "+"
    abs_val = abs(value)
    formatted = f"{abs_val:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{sign}R$ {formatted}"


def format_brl_compact(value: float) -> str:
    abs_val = abs(value)
    sign = "-" if value < -0.004 else ""
    if abs_val >= 10000:
        short = f"{abs_val / 1000:.1f}".replace(".", ",")
        if short.endswith(",0"):
            short = short[:-2]
        return f"{sign}R$ {short}k"
    if abs_val == int(abs_val):
        num = f"{int(abs_val):,}".replace(",", ".")
        return f"{sign}R$ {num}"
    num = f"{abs_val:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{sign}R$ {num}"


def format_pct(value: float) -> str:
    text = f"{value:.1f}".replace(".", ",")
    if text.endswith(",0"):
        text = text[:-2]
    return f"{text}%"


def month_label(month: str) -> str:
    year, mon = map(int, month.split("-"))
    return f"{MONTH_NAMES[mon]} {year}"


def month_label_short(month: str) -> str:
    year, mon = map(int, month.split("-"))
    return f"{MONTH_NAMES_SHORT[mon]}/{str(year)[2:]}"


def valid_month(raw: str | None) -> str:
    if raw and MONTH_RE.match(raw):
        return raw
    return db.current_month_str()


def parse_amount(raw: str) -> float | None:
    cleaned = raw.strip().replace("R$", "").replace(" ", "").replace("\u00a0", "")
    if not cleaned:
        return None
    if "," in cleaned and "." in cleaned:
        cleaned = cleaned.replace(".", "").replace(",", ".")
    elif "," in cleaned:
        cleaned = cleaned.replace(",", ".")
    elif cleaned.count(".") > 1:
        cleaned = cleaned.replace(".", "")
    try:
        value = float(cleaned)
    except ValueError:
        return None
    if not math.isfinite(value) or value <= 0 or value > 99_999_999:
        return None
    return round(value, 2)


def parse_amount_allow_zero(raw: str) -> float | None:
    cleaned = raw.strip().replace("R$", "").replace(" ", "").replace("\u00a0", "")
    if not cleaned:
        return None
    if "," in cleaned and "." in cleaned:
        cleaned = cleaned.replace(".", "").replace(",", ".")
    elif "," in cleaned:
        cleaned = cleaned.replace(",", ".")
    elif cleaned.count(".") > 1:
        cleaned = cleaned.replace(".", "")
    try:
        value = float(cleaned)
    except ValueError:
        return None
    if not math.isfinite(value) or value < 0 or value > 99_999_999:
        return None
    return round(value, 2)


def amount_to_input(value: float | None) -> str:
    if value is None:
        return ""
    return f"{value:.2f}".replace(".", ",")


def owner_label(owner: str, settings: dict[str, Any]) -> str:
    if owner == "p1":
        return settings["partner1_name"]
    if owner == "p2":
        return settings["partner2_name"]
    return "Casal"


def stroke_weight(amount: float, reference_total: float, min_px: float = 2.5, max_px: float = 18.0) -> float:
    if reference_total <= 0 or amount <= 0:
        return min_px
    ratio = min(1.0, max(0.0, amount / reference_total))
    return round(min_px + ratio * (max_px - min_px), 1)


def build_calendar_data(
    month: str,
    entries: list[dict[str, Any]],
    filter_mode: str,
) -> tuple[list[list[dict[str, Any]]], dict[int, list[dict[str, Any]]], dict[str, Any]]:
    year, mon = map(int, month.split("-"))
    today = date.today()
    cal = calendar.Calendar(firstweekday=6)  # Sunday first (BR standard)
    raw_weeks = cal.monthdatescalendar(year, mon)

    filtered: list[dict[str, Any]] = []
    for item in entries:
        if filter_mode == "income" and item["kind"] != "income":
            continue
        if filter_mode == "expense" and item["kind"] != "expense":
            continue
        if filter_mode in ("p1", "p2", "couple") and item["owner"] != filter_mode:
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
            income_sum = sum(x["amount"] for x in day_items if x["kind"] == "income")
            expense_sum = sum(x["amount"] for x in day_items if x["kind"] == "expense")
            all_done = bool(day_items) and all(x["is_done"] for x in day_items)
            row.append(
                {
                    "date_iso": d.isoformat(),
                    "day": d.day,
                    "in_month": in_month,
                    "is_today": d == today,
                    "items": day_items,
                    "income_sum": income_sum,
                    "expense_sum": expense_sum,
                    "income_count": sum(1 for x in day_items if x["kind"] == "income"),
                    "expense_count": sum(1 for x in day_items if x["kind"] == "expense"),
                    "all_done": all_done,
                }
            )
        weeks.append(row)

    income_days: dict[int, float] = defaultdict(float)
    expense_days: dict[int, float] = defaultdict(float)
    for item in entries:
        if item["kind"] == "income":
            income_days[item["display_day"]] += item["amount"]
        else:
            expense_days[item["display_day"]] += item["amount"]

    biggest_income_day = max(income_days.items(), key=lambda kv: kv[1]) if income_days else None
    heaviest_expense_day = max(expense_days.items(), key=lambda kv: kv[1]) if expense_days else None

    insights = {
        "filtered_count": len(filtered),
        "biggest_income_day": biggest_income_day,
        "heaviest_expense_day": heaviest_expense_day,
    }
    return weeks, by_day, insights


def build_workspace_context(
    month: str,
    filter_mode: str = "all",
    selected_day: int | None = None,
) -> dict[str, Any]:
    month = valid_month(month)
    if filter_mode not in ("all", "income", "expense", "couple", "p1", "p2"):
        filter_mode = "all"

    year, mon = map(int, month.split("-"))
    last_day = calendar.monthrange(year, mon)[1]
    today = date.today()
    if selected_day is None:
        if today.year == year and today.month == mon:
            selected_day = today.day
        else:
            selected_day = 1
    else:
        selected_day = max(1, min(last_day, selected_day))

    with db.db_session() as conn:
        settings = db.get_settings(conn)
        entries = db.fetch_entries_for_month(conn, month)
        raw_goals = db.fetch_goals_for_month(conn, month)

    for item in entries:
        item["owner_label"] = owner_label(item["owner"], settings)

    incomes = [e for e in entries if e["kind"] == "income"]
    expenses = [e for e in entries if e["kind"] == "expense"]

    p1_incomes = [e for e in incomes if e["owner"] == "p1"]
    p2_incomes = [e for e in incomes if e["owner"] == "p2"]
    couple_incomes = [e for e in incomes if e["owner"] == "couple"]

    p1_income_total = round(sum(e["amount"] for e in p1_incomes), 2)
    p2_income_total = round(sum(e["amount"] for e in p2_incomes), 2)
    couple_income_total = round(sum(e["amount"] for e in couple_incomes), 2)
    total_income = round(p1_income_total + p2_income_total + couple_income_total, 2)

    total_expenses = round(sum(e["amount"] for e in expenses), 2)
    shared_expenses = round(sum(e["amount"] for e in expenses if e["owner"] == "couple"), 2)
    p1_personal_expenses = round(sum(e["amount"] for e in expenses if e["owner"] == "p1"), 2)
    p2_personal_expenses = round(sum(e["amount"] for e in expenses if e["owner"] == "p2"), 2)
    balance = round(total_income - total_expenses, 2)

    partner_income_base = p1_income_total + p2_income_total
    p1_income_pct = (p1_income_total / total_income * 100.0) if total_income > 0 else 0.0
    p2_income_pct = (p2_income_total / total_income * 100.0) if total_income > 0 else 0.0
    couple_income_pct = (couple_income_total / total_income * 100.0) if total_income > 0 else 0.0

    expenses_pct_income = (total_expenses / total_income * 100.0) if total_income > 0 else 0.0
    balance_pct_income = (balance / total_income * 100.0) if total_income > 0 else 0.0

    split_mode = settings["split_mode"]
    if split_mode == "equal":
        split_p1_pct = 50.0
    elif split_mode == "custom":
        split_p1_pct = float(settings["custom_p1_pct"])
    else:
        if partner_income_base > 0:
            split_p1_pct = round(p1_income_total / partner_income_base * 100.0, 1)
        else:
            split_p1_pct = 50.0
    split_p2_pct = round(100.0 - split_p1_pct, 1)

    p1_shared_share = round(shared_expenses * (split_p1_pct / 100.0), 2)
    p2_shared_share = round(shared_expenses - p1_shared_share, 2)
    p1_total_out = round(p1_shared_share + p1_personal_expenses, 2)
    p2_total_out = round(p2_shared_share + p2_personal_expenses, 2)
    p1_leftover = round(p1_income_total - p1_total_out, 2)
    p2_leftover = round(p2_income_total - p2_total_out, 2)

    income_ref = max(total_income, 1.0)
    for group in (p1_incomes, p2_incomes, couple_incomes):
        for item in group:
            item["pct_income"] = (item["amount"] / total_income * 100.0) if total_income > 0 else 0.0
            item["flow_width"] = stroke_weight(item["amount"], income_ref, 2.5, 16.0)

    cat_map: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in expenses:
        cat_map[item["category"]].append(item)

    flow_ref = max(total_income, total_expenses, 1.0)
    expense_categories: list[dict[str, Any]] = []
    for cat_name, items in cat_map.items():
        cat_total = round(sum(i["amount"] for i in items), 2)
        owners_set = {i["owner"] for i in items}
        if len(owners_set) == 1:
            sole_owner = next(iter(owners_set))
            owners_badge = owner_label(sole_owner, settings)
        else:
            owners_badge = "Misto"
        done_count = sum(1 for i in items if i["is_done"])
        for i in items:
            i["pct_income"] = (i["amount"] / total_income * 100.0) if total_income > 0 else 0.0
            i["pct_expenses"] = (i["amount"] / total_expenses * 100.0) if total_expenses > 0 else 0.0
        expense_categories.append(
            {
                "name": cat_name,
                "slug": re.sub(r"[^a-z0-9]+", "-", cat_name.lower()).strip("-") or "cat",
                "total": cat_total,
                "pct_income": (cat_total / total_income * 100.0) if total_income > 0 else 0.0,
                "pct_expenses": (cat_total / total_expenses * 100.0) if total_expenses > 0 else 0.0,
                "entries": sorted(items, key=lambda x: (x["display_day"], -x["amount"])),
                "entry_count": len(items),
                "done_count": done_count,
                "all_done": done_count == len(items),
                "owners_badge": owners_badge,
                "flow_width": stroke_weight(cat_total, flow_ref, 2.5, 18.0),
            }
        )
    expense_categories.sort(key=lambda c: (-c["total"], c["name"].lower()))

    balance_flow_width = stroke_weight(max(balance, 0.0), flow_ref, 2.5, 18.0)

    # Objetivos do casal
    goals: list[dict[str, Any]] = []
    for g in raw_goals:
        target_amt = float(g["target_amount"])
        current_saved = float(g["current_saved"])
        monthly_amt = float(g["monthly_this_month"])
        is_contrib = bool(g["is_contributed"])
        saved_pct_real = (current_saved / target_amt * 100.0) if target_amt > 0 else 0.0
        saved_pct_bar = min(100.0, max(0.0, saved_pct_real))
        extra_amt = 0.0 if is_contrib else monthly_amt
        extra_pct_bar = min(100.0 - saved_pct_bar, (extra_amt / target_amt * 100.0) if target_amt > 0 else 0.0)
        remaining = round(max(0.0, target_amt - current_saved), 2)
        if remaining <= 0.004:
            eta_label = "Meta atingida"
            months_needed = 0
        elif monthly_amt > 0:
            months_needed = math.ceil(remaining / monthly_amt)
            eta_month_code = db.shift_month(month, max(0, months_needed - (1 if not is_contrib else 0)))
            m_word = "mês" if months_needed == 1 else "meses"
            eta_label = f"~{months_needed} {m_word} ({month_label_short(eta_month_code)})"
        else:
            months_needed = None
            eta_label = "Defina um aporte mensal"

        due_label = month_label_short(g["due_month"]) if g.get("due_month") else ""
        goals.append(
            {
                **g,
                "owner_label": owner_label(g["owner"], settings),
                "saved_pct_real": saved_pct_real,
                "saved_pct_bar": saved_pct_bar,
                "extra_pct_bar": extra_pct_bar,
                "remaining": remaining,
                "is_reached": remaining <= 0.004,
                "months_needed": months_needed,
                "eta_label": eta_label,
                "due_label": due_label,
                "monthly_input": amount_to_input(monthly_amt),
                "pct_income": (monthly_amt / total_income * 100.0) if total_income > 0 else 0.0,
            }
        )

    goals_monthly_total = round(sum(g["monthly_this_month"] for g in goals), 2)
    goals_contributed_total = round(sum(g["monthly_this_month"] for g in goals if g["is_contributed"]), 2)
    goals_saved_overall = round(sum(g["current_saved"] for g in goals), 2)
    goals_target_overall = round(sum(g["target_amount"] for g in goals), 2)
    goals_overall_pct = (goals_saved_overall / goals_target_overall * 100.0) if goals_target_overall > 0 else 0.0
    goals_pct_income = (goals_monthly_total / total_income * 100.0) if total_income > 0 else 0.0
    free_after_goals = round(balance - goals_monthly_total, 2)
    free_after_goals_pct = (free_after_goals / total_income * 100.0) if total_income > 0 else 0.0
    goals_surplus_pct = (goals_monthly_total / balance * 100.0) if balance > 0 else 0.0
    goals_flow_width = stroke_weight(goals_monthly_total, flow_ref, 2.5, 18.0)
    free_flow_width = stroke_weight(max(free_after_goals, 0.0), flow_ref, 2.5, 18.0)
    goals_done_count = sum(1 for g in goals if g["is_contributed"])

    weeks, by_day, insights = build_calendar_data(month, entries, filter_mode)
    selected_date_obj = date(year, mon, selected_day)
    selected_day_items = by_day.get(selected_day, [])
    selected_day_all_items = [e for e in entries if e["display_day"] == selected_day]
    selected_day_income = sum(e["amount"] for e in selected_day_all_items if e["kind"] == "income")
    selected_day_expense = sum(e["amount"] for e in selected_day_all_items if e["kind"] == "expense")

    upcoming_pending = [
        e for e in sorted(entries, key=lambda x: (x["display_day"], x["kind"] == "income"))
        if not e["is_done"]
    ]
    if today.year == year and today.month == mon:
        upcoming_pending = [e for e in upcoming_pending if e["display_day"] >= today.day] + [
            e for e in upcoming_pending if e["display_day"] < today.day
        ]
    upcoming_pending = upcoming_pending[:5]

    done_income_total = sum(e["amount"] for e in incomes if e["is_done"])
    done_expense_total = sum(e["amount"] for e in expenses if e["is_done"])

    return {
        "month": month,
        "month_label": month_label(month),
        "month_label_short": month_label_short(month),
        "prev_month": db.shift_month(month, -1),
        "next_month": db.shift_month(month, 1),
        "current_month": db.current_month_str(),
        "is_current_month": month == db.current_month_str(),
        "last_day": last_day,
        "filter_mode": filter_mode,
        "settings": settings,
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
        "goals": goals,
        "has_any_goal": bool(goals),
        "goals_count": len(goals),
        "goals_done_count": goals_done_count,
        "goals_monthly_total": goals_monthly_total,
        "goals_contributed_total": goals_contributed_total,
        "goals_saved_overall": goals_saved_overall,
        "goals_target_overall": goals_target_overall,
        "goals_overall_pct": goals_overall_pct,
        "goals_pct_income": goals_pct_income,
        "goals_surplus_pct": goals_surplus_pct,
        "goals_flow_width": goals_flow_width,
        "free_after_goals": free_after_goals,
        "free_after_goals_pct": free_after_goals_pct,
        "free_flow_width": free_flow_width,
        "split_mode": split_mode,
        "split_p1_pct": split_p1_pct,
        "split_p2_pct": split_p2_pct,
        "p1_shared_share": p1_shared_share,
        "p2_shared_share": p2_shared_share,
        "p1_total_out": p1_total_out,
        "p2_total_out": p2_total_out,
        "p1_leftover": p1_leftover,
        "p2_leftover": p2_leftover,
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
        "upcoming_pending": upcoming_pending,
    }


templates.env.filters["brl"] = format_brl
templates.env.filters["brl_compact"] = format_brl_compact
templates.env.filters["pct"] = format_pct


@app.get("/health")
def health() -> JSONResponse:
    return JSONResponse({"status": "ok"})


@app.get("/", response_class=HTMLResponse)
def index(
    request: Request,
    month: str | None = Query(default=None),
    filter: str = Query(default="all"),
    day: int | None = Query(default=None),
) -> HTMLResponse:
    ctx = build_workspace_context(valid_month(month), filter, day)
    return templates.TemplateResponse(request, "index.html", ctx)


@app.get("/workspace", response_class=HTMLResponse)
def workspace_partial(
    request: Request,
    month: str | None = Query(default=None),
    filter: str = Query(default="all"),
    day: int | None = Query(default=None),
) -> HTMLResponse:
    ctx = build_workspace_context(valid_month(month), filter, day)
    return templates.TemplateResponse(request, "partials/workspace.html", ctx)


@app.get("/calendar-day", response_class=HTMLResponse)
def calendar_day_partial(
    request: Request,
    month: str = Query(...),
    day: int = Query(...),
    filter: str = Query(default="all"),
) -> HTMLResponse:
    ctx = build_workspace_context(valid_month(month), filter, day)
    return templates.TemplateResponse(request, "partials/day_panel.html", ctx)


@app.get("/modal/entry/new", response_class=HTMLResponse)
def modal_new_entry(
    request: Request,
    month: str | None = Query(default=None),
    kind: str = Query(default="expense"),
    owner: str | None = Query(default=None),
    category: str = Query(default=""),
    day: int | None = Query(default=None),
    filter: str = Query(default="all"),
) -> HTMLResponse:
    target_month = valid_month(month)
    if kind not in ("income", "expense"):
        kind = "expense"
    if owner not in ("p1", "p2", "couple"):
        owner = "p1" if kind == "income" else "couple"

    with db.db_session() as conn:
        settings = db.get_settings(conn)
        income_cats = db.list_all_categories(conn, "income")
        expense_cats = db.list_all_categories(conn, "expense")

    today = date.today()
    default_day = day if (day and 1 <= day <= 31) else today.day

    ctx = {
        "mode": "create",
        "entry_id": None,
        "month": target_month,
        "filter_mode": filter,
        "selected_day": day or today.day,
        "settings": settings,
        "income_categories": income_cats,
        "expense_categories": expense_cats,
        "form": {
            "kind": kind,
            "title": "",
            "category": category or (income_cats[0] if kind == "income" else expense_cats[0]),
            "owner": owner,
            "amount": "",
            "due_day": default_day,
            "is_recurring": True,
            "start_month": target_month,
            "notes": "",
        },
        "errors": {},
    }
    return templates.TemplateResponse(request, "partials/entry_modal.html", ctx)


@app.get("/modal/entry/{entry_id}/edit", response_class=HTMLResponse)
def modal_edit_entry(
    request: Request,
    entry_id: int,
    month: str | None = Query(default=None),
    filter: str = Query(default="all"),
    day: int | None = Query(default=None),
) -> HTMLResponse:
    target_month = valid_month(month)
    with db.db_session() as conn:
        entry = db.fetch_entry(conn, entry_id)
        if not entry:
            raise HTTPException(status_code=404, detail="Lançamento não encontrado.")
        settings = db.get_settings(conn)
        income_cats = db.list_all_categories(conn, "income")
        expense_cats = db.list_all_categories(conn, "expense")

    ctx = {
        "mode": "edit",
        "entry_id": entry_id,
        "month": target_month,
        "filter_mode": filter,
        "selected_day": day or entry["due_day"],
        "settings": settings,
        "income_categories": income_cats,
        "expense_categories": expense_cats,
        "form": {
            "kind": entry["kind"],
            "title": entry["title"],
            "category": entry["category"],
            "owner": entry["owner"],
            "amount": amount_to_input(entry["amount"]),
            "due_day": entry["due_day"],
            "is_recurring": entry["is_recurring"],
            "start_month": entry["start_month"],
            "notes": entry["notes"],
        },
        "errors": {},
    }
    return templates.TemplateResponse(request, "partials/entry_modal.html", ctx)


def _validate_entry_form(
    kind: str,
    title: str,
    category: str,
    owner: str,
    amount_raw: str,
    due_day_raw: str,
    start_month: str,
    notes: str,
) -> tuple[dict[str, Any], dict[str, str]]:
    errors: dict[str, str] = {}
    clean_kind = kind if kind in ("income", "expense") else "expense"
    clean_title = title.strip()
    clean_category = category.strip()
    clean_owner = owner if owner in ("p1", "p2", "couple") else ("p1" if clean_kind == "income" else "couple")
    clean_notes = notes.strip()

    if not clean_title:
        errors["title"] = "Informe um nome para este lançamento."
    elif len(clean_title) > 60:
        errors["title"] = "Use no máximo 60 caracteres."

    if not clean_category:
        clean_category = "Extra" if clean_kind == "income" else "Outros"
    elif len(clean_category) > 40:
        errors["category"] = "Use no máximo 40 caracteres."

    parsed_amount = parse_amount(amount_raw)
    if parsed_amount is None:
        errors["amount"] = "Digite um valor maior que zero (ex: 1500 ou 1500,50)."

    try:
        due_day = int(due_day_raw)
        if not 1 <= due_day <= 31:
            raise ValueError()
    except ValueError:
        due_day = 1
        errors["due_day"] = "Escolha um dia entre 1 e 31."

    clean_start_month = start_month.strip()
    if not MONTH_RE.match(clean_start_month):
        errors["start_month"] = "Selecione um mês válido."
        clean_start_month = db.current_month_str()

    if len(clean_notes) > 200:
        errors["notes"] = "A observação pode ter até 200 caracteres."

    cleaned = {
        "kind": clean_kind,
        "title": clean_title,
        "category": clean_category,
        "owner": clean_owner,
        "amount": parsed_amount,
        "due_day": due_day,
        "start_month": clean_start_month,
        "notes": clean_notes,
    }
    return cleaned, errors


@app.post("/entries", response_class=HTMLResponse)
def create_entry_route(
    request: Request,
    kind: str = Form("expense"),
    title: str = Form(""),
    category: str = Form(""),
    owner: str = Form("couple"),
    amount: str = Form(""),
    due_day: str = Form("1"),
    is_recurring: str | None = Form(None),
    start_month: str = Form(""),
    notes: str = Form(""),
    view_month: str = Form(""),
    filter_mode: str = Form("all"),
    selected_day: int | None = Form(None),
) -> HTMLResponse:
    cleaned, errors = _validate_entry_form(
        kind, title, category, owner, amount, due_day, start_month, notes
    )
    recurring_flag = is_recurring in ("1", "true", "on", "yes")
    target_month = valid_month(view_month or cleaned["start_month"])

    if errors:
        with db.db_session() as conn:
            settings = db.get_settings(conn)
            income_cats = db.list_all_categories(conn, "income")
            expense_cats = db.list_all_categories(conn, "expense")
        resp = templates.TemplateResponse(
            request,
            "partials/entry_modal.html",
            {
                "mode": "create",
                "entry_id": None,
                "month": target_month,
                "filter_mode": filter_mode,
                "selected_day": selected_day or cleaned["due_day"],
                "settings": settings,
                "income_categories": income_cats,
                "expense_categories": expense_cats,
                "form": {
                    **cleaned,
                    "amount": amount,
                    "is_recurring": recurring_flag,
                },
                "errors": errors,
            },
            status_code=422,
        )
        resp.headers["HX-Retarget"] = "#dialog-content"
        resp.headers["HX-Reswap"] = "innerHTML"
        return resp

    db.create_entry(
        kind=cleaned["kind"],
        title=cleaned["title"],
        category=cleaned["category"],
        owner=cleaned["owner"],
        amount=cleaned["amount"],
        due_day=cleaned["due_day"],
        is_recurring=recurring_flag,
        start_month=cleaned["start_month"],
        notes=cleaned["notes"],
    )

    ctx = build_workspace_context(target_month, filter_mode, selected_day or cleaned["due_day"])
    response = templates.TemplateResponse(request, "partials/workspace.html", ctx)
    response.headers["HX-Trigger"] = "closeModal"
    return response


@app.post("/entries/{entry_id}", response_class=HTMLResponse)
def update_entry_route(
    request: Request,
    entry_id: int,
    kind: str = Form("expense"),
    title: str = Form(""),
    category: str = Form(""),
    owner: str = Form("couple"),
    amount: str = Form(""),
    due_day: str = Form("1"),
    is_recurring: str | None = Form(None),
    start_month: str = Form(""),
    notes: str = Form(""),
    view_month: str = Form(""),
    filter_mode: str = Form("all"),
    selected_day: int | None = Form(None),
) -> HTMLResponse:
    cleaned, errors = _validate_entry_form(
        kind, title, category, owner, amount, due_day, start_month, notes
    )
    recurring_flag = is_recurring in ("1", "true", "on", "yes")
    target_month = valid_month(view_month or cleaned["start_month"])

    if errors:
        with db.db_session() as conn:
            settings = db.get_settings(conn)
            income_cats = db.list_all_categories(conn, "income")
            expense_cats = db.list_all_categories(conn, "expense")
        resp = templates.TemplateResponse(
            request,
            "partials/entry_modal.html",
            {
                "mode": "edit",
                "entry_id": entry_id,
                "month": target_month,
                "filter_mode": filter_mode,
                "selected_day": selected_day or cleaned["due_day"],
                "settings": settings,
                "income_categories": income_cats,
                "expense_categories": expense_cats,
                "form": {
                    **cleaned,
                    "amount": amount,
                    "is_recurring": recurring_flag,
                },
                "errors": errors,
            },
            status_code=422,
        )
        resp.headers["HX-Retarget"] = "#dialog-content"
        resp.headers["HX-Reswap"] = "innerHTML"
        return resp

    ok = db.update_entry(
        entry_id,
        kind=cleaned["kind"],
        title=cleaned["title"],
        category=cleaned["category"],
        owner=cleaned["owner"],
        amount=cleaned["amount"],
        due_day=cleaned["due_day"],
        is_recurring=recurring_flag,
        start_month=cleaned["start_month"],
        notes=cleaned["notes"],
    )
    if not ok:
        raise HTTPException(status_code=404, detail="Lançamento não encontrado.")

    ctx = build_workspace_context(target_month, filter_mode, selected_day or cleaned["due_day"])
    response = templates.TemplateResponse(request, "partials/workspace.html", ctx)
    response.headers["HX-Trigger"] = "closeModal"
    return response


@app.post("/entries/{entry_id}/toggle-done", response_class=HTMLResponse)
def toggle_done_route(
    request: Request,
    entry_id: int,
    month: str = Form(""),
    filter_mode: str = Form("all"),
    selected_day: int | None = Form(None),
) -> HTMLResponse:
    target_month = valid_month(month)
    res = db.toggle_entry_done(entry_id, target_month)
    if res is None:
        raise HTTPException(status_code=404, detail="Lançamento não encontrado.")
    ctx = build_workspace_context(target_month, filter_mode, selected_day)
    return templates.TemplateResponse(request, "partials/workspace.html", ctx)


@app.delete("/entries/{entry_id}", response_class=HTMLResponse)
def delete_entry_route(
    request: Request,
    entry_id: int,
    month: str = Query(""),
    scope: str = Query("all"),
    filter: str = Query("all"),
    day: int | None = Query(None),
) -> HTMLResponse:
    if scope not in ("all", "this_month", "from_month"):
        scope = "all"
    target_month = valid_month(month)
    ok = db.delete_entry(entry_id, target_month, scope=scope)
    if not ok:
        raise HTTPException(status_code=404, detail="Lançamento não encontrado.")
    ctx = build_workspace_context(target_month, filter, day)
    response = templates.TemplateResponse(request, "partials/workspace.html", ctx)
    response.headers["HX-Trigger"] = "closeModal"
    return response


@app.get("/modal/settings", response_class=HTMLResponse)
def modal_settings(
    request: Request,
    month: str | None = Query(default=None),
    filter: str = Query(default="all"),
    day: int | None = Query(default=None),
) -> HTMLResponse:
    target_month = valid_month(month)
    with db.db_session() as conn:
        settings = db.get_settings(conn)
    return templates.TemplateResponse(
        request,
        "partials/settings_modal.html",
        {
            "month": target_month,
            "filter_mode": filter,
            "selected_day": day or 1,
            "settings": settings,
            "errors": {},
        },
    )


@app.post("/settings", response_class=HTMLResponse)
def update_settings_route(
    request: Request,
    partner1_name: str = Form(""),
    partner2_name: str = Form(""),
    split_mode: str = Form("proportional"),
    custom_p1_pct: str = Form("50"),
    view_month: str = Form(""),
    filter_mode: str = Form("all"),
    selected_day: int | None = Form(None),
) -> HTMLResponse:
    errors: dict[str, str] = {}
    p1 = partner1_name.strip()
    p2 = partner2_name.strip()
    if not p1:
        errors["partner1_name"] = "Informe o nome da pessoa 1."
    elif len(p1) > 28:
        errors["partner1_name"] = "Use até 28 caracteres."

    if not p2:
        errors["partner2_name"] = "Informe o nome da pessoa 2."
    elif len(p2) > 28:
        errors["partner2_name"] = "Use até 28 caracteres."

    mode = split_mode if split_mode in ("proportional", "equal", "custom") else "proportional"
    try:
        pct = float(custom_p1_pct.strip().replace(",", "."))
        if not 0.0 <= pct <= 100.0:
            raise ValueError()
    except ValueError:
        pct = 50.0
        if mode == "custom":
            errors["custom_p1_pct"] = "Digite um percentual entre 0 e 100."

    target_month = valid_month(view_month)
    if errors:
        resp = templates.TemplateResponse(
            request,
            "partials/settings_modal.html",
            {
                "month": target_month,
                "filter_mode": filter_mode,
                "selected_day": selected_day or 1,
                "settings": {
                    "partner1_name": p1,
                    "partner2_name": p2,
                    "split_mode": mode,
                    "custom_p1_pct": pct,
                },
                "errors": errors,
            },
            status_code=422,
        )
        resp.headers["HX-Retarget"] = "#dialog-content"
        resp.headers["HX-Reswap"] = "innerHTML"
        return resp

    db.update_settings(p1, p2, mode, round(pct, 1))
    ctx = build_workspace_context(target_month, filter_mode, selected_day)
    response = templates.TemplateResponse(request, "partials/workspace.html", ctx)
    response.headers["HX-Trigger"] = "closeModal"
    return response


@app.post("/settings/split", response_class=HTMLResponse)
def quick_split_route(
    request: Request,
    split_mode: str = Form("proportional"),
    month: str = Form(""),
    filter_mode: str = Form("all"),
    selected_day: int | None = Form(None),
) -> HTMLResponse:
    mode = split_mode if split_mode in ("proportional", "equal", "custom") else "proportional"
    db.update_split_mode(mode)
    ctx = build_workspace_context(valid_month(month), filter_mode, selected_day)
    return templates.TemplateResponse(request, "partials/workspace.html", ctx)


@app.get("/export.csv")
def export_csv(month: str | None = Query(default=None)) -> StreamingResponse:
    target_month = valid_month(month)
    with db.db_session() as conn:
        settings = db.get_settings(conn)
        entries = db.fetch_entries_for_month(conn, target_month)
        goals = db.fetch_goals_for_month(conn, target_month)

    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";")
    writer.writerow(["Mês", "Dia", "Tipo", "Título", "Categoria", "Responsável", "Valor (BRL)", "Recorrente", "Status", "Observações"])
    for item in entries:
        kind_pt = "Entrada" if item["kind"] == "income" else "Gasto"
        status_pt = ("Recebido" if item["kind"] == "income" else "Pago") if item["is_done"] else "Pendente"
        writer.writerow(
            [
                target_month,
                f"{item['display_day']:02d}",
                kind_pt,
                item["title"],
                item["category"],
                owner_label(item["owner"], settings),
                f"{item['amount']:.2f}".replace(".", ","),
                "Mensal" if item["is_recurring"] else "Avulso",
                status_pt,
                item["notes"],
            ]
        )
    for g in goals:
        writer.writerow(
            [
                target_month,
                "-",
                "Objetivo",
                g["title"],
                f"Meta {format_brl(g['target_amount'])}",
                owner_label(g["owner"], settings),
                f"{g['monthly_this_month']:.2f}".replace(".", ","),
                "Mensal",
                "Guardado" if g["is_contributed"] else "Planejado",
                g["notes"],
            ]
        )

    data = ("\ufeff" + buffer.getvalue()).encode("utf-8")
    filename = f"nossas-financas-{target_month}.csv"
    return StreamingResponse(
        iter([data]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# =====================================================
# ROTAS DE OBJETIVOS
# =====================================================
def _validate_goal_form(
    title: str,
    target_amount_raw: str,
    saved_amount_raw: str,
    monthly_planned_raw: str,
    owner: str,
    due_month: str,
    notes: str,
) -> tuple[dict[str, Any], dict[str, str]]:
    errors: dict[str, str] = {}
    clean_title = title.strip()
    clean_owner = owner if owner in ("p1", "p2", "couple") else "couple"
    clean_due = due_month.strip()
    clean_notes = notes.strip()

    if not clean_title:
        errors["title"] = "Dê um nome para este objetivo."
    elif len(clean_title) > 60:
        errors["title"] = "Use no máximo 60 caracteres."

    target_val = parse_amount(target_amount_raw)
    if target_val is None:
        errors["target_amount"] = "Informe a meta total (maior que zero, ex: 10000)."

    saved_raw = saved_amount_raw.strip() or "0"
    saved_val = parse_amount_allow_zero(saved_raw)
    if saved_val is None:
        errors["saved_amount"] = "Digite um valor igual ou maior que zero."

    monthly_raw = monthly_planned_raw.strip() or "0"
    monthly_val = parse_amount_allow_zero(monthly_raw)
    if monthly_val is None:
        errors["monthly_planned"] = "Digite um aporte igual ou maior que zero."

    if clean_due and not MONTH_RE.match(clean_due):
        errors["due_month"] = "Escolha um mês válido ou deixe em branco."
        clean_due = ""

    if len(clean_notes) > 200:
        errors["notes"] = "A observação pode ter até 200 caracteres."

    return {
        "title": clean_title,
        "target_amount": target_val,
        "saved_amount": saved_val,
        "monthly_planned": monthly_val,
        "owner": clean_owner,
        "due_month": clean_due,
        "notes": clean_notes,
    }, errors


@app.get("/modal/goal/new", response_class=HTMLResponse)
def modal_new_goal(
    request: Request,
    month: str | None = Query(default=None),
    filter: str = Query(default="all"),
    day: int | None = Query(default=None),
) -> HTMLResponse:
    target_month = valid_month(month)
    with db.db_session() as conn:
        settings = db.get_settings(conn)
    return templates.TemplateResponse(
        request,
        "partials/goal_modal.html",
        {
            "mode": "create",
            "goal_id": None,
            "month": target_month,
            "filter_mode": filter,
            "selected_day": day or 1,
            "settings": settings,
            "form": {
                "title": "",
                "target_amount": "",
                "saved_amount": "0,00",
                "monthly_planned": "",
                "owner": "couple",
                "due_month": "",
                "notes": "",
            },
            "errors": {},
        },
    )


@app.get("/modal/goal/{goal_id}/edit", response_class=HTMLResponse)
def modal_edit_goal(
    request: Request,
    goal_id: int,
    month: str | None = Query(default=None),
    filter: str = Query(default="all"),
    day: int | None = Query(default=None),
) -> HTMLResponse:
    target_month = valid_month(month)
    with db.db_session() as conn:
        goal = db.fetch_goal(conn, goal_id)
        if not goal:
            raise HTTPException(status_code=404, detail="Objetivo não encontrado.")
        settings = db.get_settings(conn)
    return templates.TemplateResponse(
        request,
        "partials/goal_modal.html",
        {
            "mode": "edit",
            "goal_id": goal_id,
            "month": target_month,
            "filter_mode": filter,
            "selected_day": day or 1,
            "settings": settings,
            "form": {
                "title": goal["title"],
                "target_amount": amount_to_input(goal["target_amount"]),
                "saved_amount": amount_to_input(goal["saved_amount"]),
                "monthly_planned": amount_to_input(goal["monthly_planned"]),
                "owner": goal["owner"],
                "due_month": goal["due_month"] or "",
                "notes": goal["notes"],
            },
            "errors": {},
        },
    )


@app.post("/goals", response_class=HTMLResponse)
def create_goal_route(
    request: Request,
    title: str = Form(""),
    target_amount: str = Form(""),
    saved_amount: str = Form("0"),
    monthly_planned: str = Form("0"),
    owner: str = Form("couple"),
    due_month: str = Form(""),
    notes: str = Form(""),
    view_month: str = Form(""),
    filter_mode: str = Form("all"),
    selected_day: int | None = Form(None),
) -> HTMLResponse:
    cleaned, errors = _validate_goal_form(
        title, target_amount, saved_amount, monthly_planned, owner, due_month, notes
    )
    target_month = valid_month(view_month)
    if errors:
        with db.db_session() as conn:
            settings = db.get_settings(conn)
        resp = templates.TemplateResponse(
            request,
            "partials/goal_modal.html",
            {
                "mode": "create",
                "goal_id": None,
                "month": target_month,
                "filter_mode": filter_mode,
                "selected_day": selected_day or 1,
                "settings": settings,
                "form": {
                    **cleaned,
                    "target_amount": target_amount,
                    "saved_amount": saved_amount,
                    "monthly_planned": monthly_planned,
                },
                "errors": errors,
            },
            status_code=422,
        )
        resp.headers["HX-Retarget"] = "#dialog-content"
        resp.headers["HX-Reswap"] = "innerHTML"
        return resp

    db.create_goal(
        title=cleaned["title"],
        target_amount=cleaned["target_amount"],
        saved_amount=cleaned["saved_amount"],
        monthly_planned=cleaned["monthly_planned"],
        owner=cleaned["owner"],
        due_month=cleaned["due_month"] or None,
        notes=cleaned["notes"],
    )
    ctx = build_workspace_context(target_month, filter_mode, selected_day)
    response = templates.TemplateResponse(request, "partials/workspace.html", ctx)
    response.headers["HX-Trigger"] = "closeModal"
    return response


@app.post("/goals/{goal_id}", response_class=HTMLResponse)
def update_goal_route(
    request: Request,
    goal_id: int,
    title: str = Form(""),
    target_amount: str = Form(""),
    saved_amount: str = Form("0"),
    monthly_planned: str = Form("0"),
    owner: str = Form("couple"),
    due_month: str = Form(""),
    notes: str = Form(""),
    view_month: str = Form(""),
    filter_mode: str = Form("all"),
    selected_day: int | None = Form(None),
) -> HTMLResponse:
    cleaned, errors = _validate_goal_form(
        title, target_amount, saved_amount, monthly_planned, owner, due_month, notes
    )
    target_month = valid_month(view_month)
    if errors:
        with db.db_session() as conn:
            settings = db.get_settings(conn)
        resp = templates.TemplateResponse(
            request,
            "partials/goal_modal.html",
            {
                "mode": "edit",
                "goal_id": goal_id,
                "month": target_month,
                "filter_mode": filter_mode,
                "selected_day": selected_day or 1,
                "settings": settings,
                "form": {
                    **cleaned,
                    "target_amount": target_amount,
                    "saved_amount": saved_amount,
                    "monthly_planned": monthly_planned,
                },
                "errors": errors,
            },
            status_code=422,
        )
        resp.headers["HX-Retarget"] = "#dialog-content"
        resp.headers["HX-Reswap"] = "innerHTML"
        return resp

    ok = db.update_goal(
        goal_id,
        title=cleaned["title"],
        target_amount=cleaned["target_amount"],
        saved_amount=cleaned["saved_amount"],
        monthly_planned=cleaned["monthly_planned"],
        owner=cleaned["owner"],
        due_month=cleaned["due_month"] or None,
        notes=cleaned["notes"],
    )
    if not ok:
        raise HTTPException(status_code=404, detail="Objetivo não encontrado.")
    ctx = build_workspace_context(target_month, filter_mode, selected_day)
    response = templates.TemplateResponse(request, "partials/workspace.html", ctx)
    response.headers["HX-Trigger"] = "closeModal"
    return response


@app.post("/goals/{goal_id}/month-amount", response_class=HTMLResponse)
def goal_month_amount_route(
    request: Request,
    goal_id: int,
    amount: str = Form("0"),
    month: str = Form(""),
    filter_mode: str = Form("all"),
    selected_day: int | None = Form(None),
) -> HTMLResponse:
    target_month = valid_month(month)
    parsed = parse_amount_allow_zero(amount)
    if parsed is None:
        return Response("Informe um valor válido (0 ou maior).", status_code=400)
    ok = db.set_goal_month_amount(goal_id, target_month, parsed)
    if not ok:
        raise HTTPException(status_code=404, detail="Objetivo não encontrado.")
    ctx = build_workspace_context(target_month, filter_mode, selected_day)
    return templates.TemplateResponse(request, "partials/workspace.html", ctx)


@app.post("/goals/{goal_id}/toggle-contributed", response_class=HTMLResponse)
def goal_toggle_contributed_route(
    request: Request,
    goal_id: int,
    month: str = Form(""),
    filter_mode: str = Form("all"),
    selected_day: int | None = Form(None),
) -> HTMLResponse:
    target_month = valid_month(month)
    res = db.toggle_goal_contributed(goal_id, target_month)
    if res is None:
        raise HTTPException(status_code=404, detail="Objetivo não encontrado.")
    ctx = build_workspace_context(target_month, filter_mode, selected_day)
    return templates.TemplateResponse(request, "partials/workspace.html", ctx)


@app.delete("/goals/{goal_id}", response_class=HTMLResponse)
def delete_goal_route(
    request: Request,
    goal_id: int,
    month: str = Query(""),
    filter: str = Query("all"),
    day: int | None = Query(None),
) -> HTMLResponse:
    ok = db.delete_goal(goal_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Objetivo não encontrado.")
    ctx = build_workspace_context(valid_month(month), filter, day)
    response = templates.TemplateResponse(request, "partials/workspace.html", ctx)
    response.headers["HX-Trigger"] = "closeModal"
    return response
