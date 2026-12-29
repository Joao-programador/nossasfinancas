from __future__ import annotations

import json
from datetime import date
from typing import Any

from fastapi import APIRouter, Form, Query, Request
from fastapi.responses import HTMLResponse

from repositories.categories import list_all_categories
from repositories.connection import db_session
from repositories.entries import fetch_card_names
from repositories.settings import get_settings
from routers.web import parse_history_months, templates
from services.alerts import build_local_alerts, count_active_alerts, dismiss_alert
from services.finance import build_workspace_context
from services.formatting import valid_month
from services.quick_add import VALID_TARGETS, commit_quick_add, parse_quick_add

router = APIRouter()

QUICK_ADD_CHIPS: list[tuple[str, str]] = [
    ("auto", "Auto"),
    ("expense", "Gasto"),
    ("income", "Receita"),
    ("note", "Nota"),
    ("buy", "Comprar"),
    ("grocery", "Mercado"),
    ("repair", "Conserto"),
    ("task", "Tarefa"),
    ("date_idea", "Passeio"),
    ("reminder", "Lembrete"),
]


def _load_lookups() -> tuple[dict[str, Any], list[str], list[str]]:
    with db_session() as conn:
        settings = get_settings(conn)
        expense_cats = list_all_categories(conn, "expense")
        income_cats = list_all_categories(conn, "income")
        seen: set[str] = set()
        merged_cats: list[str] = []
        for cat in [*expense_cats, *income_cats]:
            key = cat.strip().lower()
            if key and key not in seen:
                seen.add(key)
                merged_cats.append(cat.strip())
        card_names = fetch_card_names(conn)
    return settings, merged_cats, card_names


def _base_quick_add_context(
    *,
    raw_text: str,
    force_target: str,
    month: str,
    filter_mode: str = "all",
    macro_filter: str = "",
    status_filter: str = "all",
    search_q: str = "",
    history_months: int = 6,
    selected_day: int | None = None,
    error: str = "",
    preview_only: bool = False,
) -> dict[str, Any]:
    target_month = valid_month(month)
    clean_force = force_target if force_target in VALID_TARGETS else "auto"
    today_obj = date.today()
    today_iso = today_obj.isoformat()
    settings, categories, card_names = _load_lookups()
    parsed = parse_quick_add(
        raw_text,
        settings=settings,
        categories=categories,
        card_names=card_names,
        month=target_month,
        today_iso=today_iso,
        force_target=clean_force,
    )
    return {
        "preview_only": preview_only,
        "raw_text": raw_text,
        "force_target": clean_force,
        "type_chips": QUICK_ADD_CHIPS,
        "parsed": parsed,
        "error": error,
        "month": target_month,
        "today_iso": today_iso,
        "filter_mode": filter_mode,
        "macro_filter": macro_filter,
        "status_filter": status_filter,
        "search_q": search_q,
        "history_months": history_months,
        "selected_day": selected_day or today_obj.day,
        "settings": settings,
    }


@router.get("/modal/quick-add", response_class=HTMLResponse)
def modal_quick_add(
    request: Request,
    month: str | None = Query(default=None),
    target: str = Query(default="auto"),
    text: str = Query(default=""),
    filter: str = Query(default="all"),
    macro: str = Query(default=""),
    status: str = Query(default="all"),
    q: str = Query(default=""),
    h: str = Query(default="6"),
    day: int | None = Query(default=None),
) -> HTMLResponse:
    ctx = _base_quick_add_context(
        raw_text=text,
        force_target=target,
        month=valid_month(month),
        filter_mode=filter,
        macro_filter=macro,
        status_filter=status,
        search_q=q,
        history_months=parse_history_months(h),
        selected_day=day,
        preview_only=False,
    )
    return templates.TemplateResponse(request, "partials/quick_add_modal.html", ctx)


@router.post("/quick-add/preview", response_class=HTMLResponse)
def quick_add_preview(
    request: Request,
    raw_text: str = Form(""),
    force_target: str = Form("auto"),
    month: str = Form(""),
) -> HTMLResponse:
    ctx = _base_quick_add_context(
        raw_text=raw_text,
        force_target=force_target,
        month=valid_month(month),
        preview_only=True,
    )
    return templates.TemplateResponse(request, "partials/quick_add_modal.html", ctx)


@router.post("/quick-add/commit", response_class=HTMLResponse)
def quick_add_commit(
    request: Request,
    raw_text: str = Form(""),
    force_target: str = Form("auto"),
    month: str = Form(""),
    filter_mode: str = Form("all"),
    selected_day: int | None = Form(None),
    macro: str = Form(""),
    status: str = Form("all"),
    q: str = Form(""),
    h: str = Form("6"),
) -> HTMLResponse:
    target_month = valid_month(month)
    hist_months = parse_history_months(h)
    ctx = _base_quick_add_context(
        raw_text=raw_text,
        force_target=force_target,
        month=target_month,
        filter_mode=filter_mode,
        macro_filter=macro,
        status_filter=status,
        search_q=q,
        history_months=hist_months,
        selected_day=selected_day,
        preview_only=False,
    )
    parsed = ctx["parsed"]
    ok, msg, undo_id, redirect_url = commit_quick_add(parsed, target_month)

    if not ok:
        ctx["error"] = msg
        resp = templates.TemplateResponse(
            request,
            "partials/quick_add_modal.html",
            ctx,
            status_code=422,
        )
        resp.headers["HX-Retarget"] = "#dialog-content"
        resp.headers["HX-Reswap"] = "innerHTML"
        return resp

    alerts_count = count_active_alerts(target_month)
    trigger_data: dict[str, Any] = {
        "closeModal": True,
        "showToast": {"message": msg, "type": "success", "undoId": undo_id},
        "alertsUpdated": {"count": alerts_count},
    }

    if parsed["target"] in ("expense", "income", "note"):
        ws_ctx = build_workspace_context(
            target_month,
            filter_mode,
            selected_day or parsed.get("due_day"),
            macro_filter=macro,
            status_filter=status,
            search_q=q,
            history_months=hist_months,
        )
        response = templates.TemplateResponse(request, "partials/workspace.html", ws_ctx)
        response.headers["HX-Trigger"] = json.dumps(trigger_data, ensure_ascii=False)
        return response

    response = HTMLResponse("")
    response.headers["HX-Trigger"] = json.dumps(trigger_data, ensure_ascii=False)
    if redirect_url:
        response.headers["HX-Redirect"] = redirect_url
    return response


@router.get("/drawer/alerts", response_class=HTMLResponse)
def drawer_alerts(
    request: Request,
    month: str | None = Query(default=None),
) -> HTMLResponse:
    target_month = valid_month(month)
    alerts = build_local_alerts(month=target_month)
    return templates.TemplateResponse(
        request,
        "partials/alerts_drawer.html",
        {"alerts": alerts, "month": target_month},
    )


@router.post("/alerts/{alert_key:path}/dismiss", response_class=HTMLResponse)
def dismiss_alert_route(
    request: Request,
    alert_key: str,
    month: str = Form(""),
    snooze_until_month: str = Form(""),
) -> HTMLResponse:
    target_month = valid_month(month or request.query_params.get("month"))
    dismiss_alert(alert_key, snooze_until_month=snooze_until_month.strip() or None)
    alerts = build_local_alerts(month=target_month)
    response = templates.TemplateResponse(
        request,
        "partials/alerts_drawer.html",
        {"alerts": alerts, "month": target_month},
    )
    response.headers["HX-Trigger"] = json.dumps(
        {
            "alertsUpdated": {"count": alerts["total_count"]},
            "showToast": {"message": "Alerta silenciado.", "type": "info"},
        },
        ensure_ascii=False,
    )
    return response
