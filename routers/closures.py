from __future__ import annotations

from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Form, Query, Request
from fastapi.responses import HTMLResponse

from repositories.closures import VALID_MOODS, close_month, fetch_closure, reopen_month
from repositories.connection import db_session
from repositories.settlements import fetch_settlements_for_month
from routers.web import parse_history_months, templates
from services.finance import build_workspace_context
from services.formatting import money_decimal, owner_label, valid_month
from services.undo import make_toast_header

router = APIRouter()

MOOD_LABELS: dict[str, str] = {
    "light": "Leve",
    "balanced": "Equilibrado",
    "tight": "Apertado",
    "stressed": "Estressante",
}

MOOD_OPTIONS = [
    ("light", "Leve"),
    ("balanced", "Equilibrado"),
    ("tight", "Apertado"),
    ("stressed", "Estressante"),
]


def _parse_day(raw: str | int | None) -> int | None:
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None
    try:
        val = int(s)
        return val if 1 <= val <= 31 else None
    except ValueError:
        return None


def _pick_cut_suggestion(ctx: dict[str, Any]) -> dict[str, Any] | None:
    notes = ctx.get("notes_items") or []
    active_cuts = [n for n in notes if not n.get("is_done") and n.get("kind") == "cut"]
    if active_cuts:
        active_cuts.sort(
            key=lambda n: float(money_decimal(n.get("estimated_saving"))),
            reverse=True,
        )
        top = active_cuts[0]
        return {
            "source": "note",
            "title": top["text"],
            "amount": float(money_decimal(top.get("estimated_saving"))),
            "hint": "Sugestão trazida do seu caderno de cortes pendentes.",
        }

    cats = ctx.get("expense_categories") or []
    over_cats = [c for c in cats if c.get("budget_status") == "over" and c.get("total", 0) > 0]
    if over_cats:
        top_cat = sorted(over_cats, key=lambda c: c.get("total", 0), reverse=True)[0]
        return {
            "source": "category_over",
            "title": f"Revisar {top_cat['name']}",
            "amount": float(money_decimal(abs(top_cat.get("budget_diff", 0)))),
            "hint": "Esta categoria passou da meta neste mês.",
        }

    active_cats = [c for c in cats if c.get("total", 0) > 0]
    if active_cats:
        top_cat = sorted(active_cats, key=lambda c: c.get("total", 0), reverse=True)[0]
        return {
            "source": "category",
            "title": f"Olhar com carinho para {top_cat['name']}",
            "amount": float(money_decimal(top_cat.get("total", 0))),
            "hint": "É a maior fatia de gastos do mês.",
        }

    return None


def _build_closure_bundle(
    month: str,
    filter_mode: str = "all",
    selected_day: int | None = None,
    *,
    macro_filter: str = "",
    status_filter: str = "all",
    search_q: str = "",
    history_months: int = 6,
) -> dict[str, Any]:
    target_month = valid_month(month)
    ctx = build_workspace_context(
        target_month,
        filter_mode,
        selected_day,
        macro_filter=macro_filter,
        status_filter=status_filter,
        search_q=search_q,
        history_months=history_months,
    )
    settings = ctx["settings"]
    with db_session() as conn:
        closure = fetch_closure(conn, target_month)
        raw_settlements = fetch_settlements_for_month(conn, target_month)

    settlements_month: list[dict[str, Any]] = []
    settled_total_d = Decimal("0.00")
    for s in raw_settlements:
        amt_d = money_decimal(s["amount"])
        settled_total_d += amt_d
        settlements_month.append(
            {
                **s,
                "from_label": owner_label(s["from_partner"], settings),
                "to_label": owner_label(s["to_partner"], settings),
            }
        )

    pending_entries = [e for e in ctx["entries"] if not e["is_done"]]
    pending_expense_total = float(
        sum((money_decimal(e["amount"]) for e in pending_entries if e["kind"] == "expense"), Decimal("0.00"))
    )
    pending_income_total = float(
        sum((money_decimal(e["amount"]) for e in pending_entries if e["kind"] == "income"), Decimal("0.00"))
    )

    cut_suggestion = _pick_cut_suggestion(ctx)

    inc_d = money_decimal(ctx["total_income"])
    exp_d = money_decimal(ctx["total_expenses"])
    gol_d = money_decimal(ctx["goals_monthly_total"])
    if inc_d > 0:
        bar_exp_pct = min(100.0, float(exp_d / inc_d * Decimal("100")))
        bar_gol_pct = min(max(0.0, 100.0 - bar_exp_pct), float(gol_d / inc_d * Decimal("100")))
        bar_free_pct = max(0.0, 100.0 - bar_exp_pct - bar_gol_pct)
    else:
        bar_exp_pct = 0.0
        bar_gol_pct = 0.0
        bar_free_pct = 0.0

    closure_mood_p1 = closure.get("mood_p1") if closure else ""
    closure_mood_p2 = closure.get("mood_p2") if closure else ""

    ctx.update(
        {
            "closure": closure,
            "is_month_closed": bool(closure and closure.get("is_locked")),
            "settlements_month": settlements_month,
            "settlements_month_total": float(settled_total_d),
            "pending_entries": pending_entries,
            "pending_count": len(pending_entries),
            "pending_expense_total": pending_expense_total,
            "pending_income_total": pending_income_total,
            "cut_suggestion": cut_suggestion,
            "mood_options": MOOD_OPTIONS,
            "mood_labels": MOOD_LABELS,
            "closure_mood_p1_label": MOOD_LABELS.get(closure_mood_p1 or "", ""),
            "closure_mood_p2_label": MOOD_LABELS.get(closure_mood_p2 or "", ""),
            "bar_exp_pct": round(bar_exp_pct, 1),
            "bar_gol_pct": round(bar_gol_pct, 1),
            "bar_free_pct": round(bar_free_pct, 1),
        }
    )
    return ctx


@router.get("/modal/close-month", response_class=HTMLResponse)
def modal_close_month(
    request: Request,
    month: str = Query(""),
    filter: str = Query("all"),
    day: int | None = Query(None),
    macro: str = Query(""),
    status: str = Query("all"),
    q: str = Query(""),
    h: str = Query("6"),
) -> HTMLResponse:
    ctx = _build_closure_bundle(
        month,
        filter,
        day,
        macro_filter=macro,
        status_filter=status,
        search_q=q,
        history_months=parse_history_months(h),
    )
    return templates.TemplateResponse(request, "partials/close_month_modal.html", ctx)


@router.post("/months/{month}/close", response_class=HTMLResponse)
def close_month_route(
    request: Request,
    month: str,
    mood_p1: str = Form(""),
    mood_p2: str = Form(""),
    focus_next_month: str = Form(""),
    reflection_note: str = Form(""),
    approved_treat: str = Form(""),
    filter_mode: str = Form("all"),
    selected_day: str = Form(""),
    macro: str = Form(""),
    status: str = Form("all"),
    q: str = Form(""),
    h: str = Form("6"),
) -> HTMLResponse:
    target_month = valid_month(month)
    day_val = _parse_day(selected_day)
    hist_months = parse_history_months(h)

    ctx_before = build_workspace_context(
        target_month,
        filter_mode,
        day_val,
        macro_filter=macro,
        status_filter=status,
        search_q=q,
        history_months=hist_months,
    )

    clean_m1 = mood_p1.strip() if mood_p1.strip() in VALID_MOODS else None
    clean_m2 = mood_p2.strip() if mood_p2.strip() in VALID_MOODS else None

    snapshot = {
        "month": target_month,
        "total_income": ctx_before["total_income"],
        "total_expenses": ctx_before["total_expenses"],
        "total_goals": ctx_before["goals_monthly_total"],
        "free_balance": ctx_before["free_after_goals"],
        "balance": ctx_before["balance"],
        "split_mode": ctx_before["split_mode"],
        "split_p1_pct": ctx_before["split_p1_pct"],
        "split_p2_pct": ctx_before["split_p2_pct"],
        "settlement_amount": ctx_before["settlement_amount"],
        "settlement_from": ctx_before["settlement_from"],
        "settlement_to": ctx_before["settlement_to"],
        "categories": [
            {
                "name": c["name"],
                "total": c["total"],
                "target_pct": c["target_pct"],
                "pct_income": round(float(c["pct_income"]), 1),
            }
            for c in ctx_before["expense_categories"]
        ],
    }

    close_month(
        target_month,
        mood_p1=clean_m1,
        mood_p2=clean_m2,
        focus_next_month=focus_next_month,
        reflection_note=reflection_note,
        approved_treat=approved_treat,
        total_income=ctx_before["total_income"],
        total_expenses=ctx_before["total_expenses"],
        total_goals=ctx_before["goals_monthly_total"],
        free_balance=ctx_before["free_after_goals"],
        snapshot_dict=snapshot,
    )

    ctx_after = build_workspace_context(
        target_month,
        filter_mode,
        day_val,
        macro_filter=macro,
        status_filter=status,
        search_q=q,
        history_months=hist_months,
    )
    response = templates.TemplateResponse(request, "partials/workspace.html", ctx_after)
    response.headers["HX-Trigger"] = make_toast_header(
        f"Mês de {ctx_after['month_label']} selado com carinho!",
        level="ok",
        close_modal=True,
    )
    return response


@router.post("/months/{month}/reopen", response_class=HTMLResponse)
def reopen_month_route(
    request: Request,
    month: str,
    filter_mode: str = Form("all"),
    selected_day: str = Form(""),
    macro: str = Form(""),
    status: str = Form("all"),
    q: str = Form(""),
    h: str = Form("6"),
) -> HTMLResponse:
    target_month = valid_month(month)
    day_val = _parse_day(selected_day)
    hist_months = parse_history_months(h)

    reopen_month(target_month)

    ctx = build_workspace_context(
        target_month,
        filter_mode,
        day_val,
        macro_filter=macro,
        status_filter=status,
        search_q=q,
        history_months=hist_months,
    )
    response = templates.TemplateResponse(request, "partials/workspace.html", ctx)
    response.headers["HX-Trigger"] = make_toast_header(
        f"Mês de {ctx['month_label']} reaberto para ajustes.",
        level="info",
    )
    return response


@router.get("/financas/encontro", response_class=HTMLResponse)
def encontro_page(
    request: Request,
    month: str = Query(""),
) -> HTMLResponse:
    ctx = _build_closure_bundle(month)
    return templates.TemplateResponse(request, "financas/encontro.html", ctx)
