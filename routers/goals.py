from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse

from repositories.connection import db_session
from repositories.goals import (
    GoalMonthLockedError,
    clear_goal_month_override,
    create_goal,
    delete_goal,
    fetch_goal,
    set_goal_month_amount,
    toggle_goal_contributed,
    update_goal,
)
from repositories.settings import get_settings
from routers.web import parse_history_months, templates
from services.finance import build_workspace_context
from services.formatting import (
    MONTH_RE,
    amount_to_input,
    parse_amount,
    parse_amount_allow_zero,
    valid_month,
)

router = APIRouter()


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
        errors["target_amount"] = "Informe a meta total (maior que zero, ex: 10.000)."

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


@router.get("/modal/goal/new", response_class=HTMLResponse)
def modal_new_goal(
    request: Request,
    month: str | None = Query(default=None),
    filter: str = Query(default="all"),
    day: int | None = Query(default=None),
    title: str = Query(default=""),
    monthly: str = Query(default=""),
    owner: str = Query(default="couple"),
    macro: str = Query(default=""),
    status: str = Query(default="all"),
    q: str = Query(default=""),
    h: str = Query(default="6"),
) -> HTMLResponse:
    target_month = valid_month(month)
    clean_owner = owner if owner in ("p1", "p2", "couple") else "couple"
    with db_session() as conn:
        settings = get_settings(conn)
    return templates.TemplateResponse(
        request,
        "partials/goal_modal.html",
        {
            "mode": "create",
            "goal_id": None,
            "month": target_month,
            "filter_mode": filter,
            "macro_filter": macro,
            "status_filter": status,
            "search_q": q,
            "history_months": parse_history_months(h),
            "selected_day": day or 1,
            "settings": settings,
            "form": {
                "title": title[:60],
                "target_amount": "",
                "saved_amount": "0,00",
                "monthly_planned": monthly,
                "owner": clean_owner,
                "due_month": "",
                "notes": "",
            },
            "errors": {},
        },
    )


@router.get("/modal/goal/{goal_id}/edit", response_class=HTMLResponse)
def modal_edit_goal(
    request: Request,
    goal_id: int,
    month: str | None = Query(default=None),
    filter: str = Query(default="all"),
    day: int | None = Query(default=None),
    macro: str = Query(default=""),
    status: str = Query(default="all"),
    q: str = Query(default=""),
    h: str = Query(default="6"),
) -> HTMLResponse:
    target_month = valid_month(month)
    with db_session() as conn:
        goal = fetch_goal(conn, goal_id)
        if not goal:
            raise HTTPException(status_code=404, detail="Objetivo não encontrado.")
        settings = get_settings(conn)
    return templates.TemplateResponse(
        request,
        "partials/goal_modal.html",
        {
            "mode": "edit",
            "goal_id": goal_id,
            "month": target_month,
            "filter_mode": filter,
            "macro_filter": macro,
            "status_filter": status,
            "search_q": q,
            "history_months": parse_history_months(h),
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


@router.post("/goals", response_class=HTMLResponse)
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
    macro: str = Form(""),
    status: str = Form("all"),
    q: str = Form(""),
    h: str = Form("6"),
) -> HTMLResponse:
    cleaned, errors = _validate_goal_form(
        title, target_amount, saved_amount, monthly_planned, owner, due_month, notes
    )
    target_month = valid_month(view_month)
    hist_months = parse_history_months(h)
    if errors:
        with db_session() as conn:
            settings = get_settings(conn)
        resp = templates.TemplateResponse(
            request,
            "partials/goal_modal.html",
            {
                "mode": "create",
                "goal_id": None,
                "month": target_month,
                "filter_mode": filter_mode,
                "macro_filter": macro,
                "status_filter": status,
                "search_q": q,
                "history_months": hist_months,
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

    create_goal(
        title=cleaned["title"],
        target_amount=cleaned["target_amount"],
        saved_amount=cleaned["saved_amount"],
        monthly_planned=cleaned["monthly_planned"],
        owner=cleaned["owner"],
        due_month=cleaned["due_month"] or None,
        notes=cleaned["notes"],
    )
    ctx = build_workspace_context(
        target_month,
        filter_mode,
        selected_day,
        macro_filter=macro,
        status_filter=status,
        search_q=q,
        history_months=hist_months,
    )
    response = templates.TemplateResponse(request, "partials/workspace.html", ctx)
    response.headers["HX-Trigger"] = "closeModal"
    return response


@router.post("/goals/{goal_id}", response_class=HTMLResponse)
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
    macro: str = Form(""),
    status: str = Form("all"),
    q: str = Form(""),
    h: str = Form("6"),
) -> HTMLResponse:
    cleaned, errors = _validate_goal_form(
        title, target_amount, saved_amount, monthly_planned, owner, due_month, notes
    )
    target_month = valid_month(view_month)
    hist_months = parse_history_months(h)
    if errors:
        with db_session() as conn:
            settings = get_settings(conn)
        resp = templates.TemplateResponse(
            request,
            "partials/goal_modal.html",
            {
                "mode": "edit",
                "goal_id": goal_id,
                "month": target_month,
                "filter_mode": filter_mode,
                "macro_filter": macro,
                "status_filter": status,
                "search_q": q,
                "history_months": hist_months,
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

    ok = update_goal(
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
    ctx = build_workspace_context(
        target_month,
        filter_mode,
        selected_day,
        macro_filter=macro,
        status_filter=status,
        search_q=q,
        history_months=hist_months,
    )
    response = templates.TemplateResponse(request, "partials/workspace.html", ctx)
    response.headers["HX-Trigger"] = "closeModal"
    return response


@router.post("/goals/{goal_id}/month-amount", response_class=HTMLResponse)
def goal_month_amount_route(
    request: Request,
    goal_id: int,
    amount: str = Form("0"),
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
    parsed = parse_amount_allow_zero(amount)
    if parsed is None:
        ctx = build_workspace_context(
            target_month,
            filter_mode,
            selected_day,
            macro_filter=macro,
            status_filter=status,
            search_q=q,
            history_months=hist_months,
        )
        ctx["goal_errors"] = {goal_id: "Informe um valor válido (0 ou maior, ex: 500,00)."}
        return templates.TemplateResponse(request, "partials/workspace.html", ctx, status_code=422)

    try:
        ok = set_goal_month_amount(goal_id, target_month, parsed)
    except GoalMonthLockedError as exc:
        ctx = build_workspace_context(
            target_month,
            filter_mode,
            selected_day,
            macro_filter=macro,
            status_filter=status,
            search_q=q,
            history_months=hist_months,
        )
        ctx["goal_errors"] = {goal_id: str(exc)}
        return templates.TemplateResponse(request, "partials/workspace.html", ctx, status_code=422)

    if not ok:
        raise HTTPException(status_code=404, detail="Objetivo não encontrado.")
    ctx = build_workspace_context(
        target_month,
        filter_mode,
        selected_day,
        macro_filter=macro,
        status_filter=status,
        search_q=q,
        history_months=hist_months,
    )
    return templates.TemplateResponse(request, "partials/workspace.html", ctx)


@router.delete("/goals/{goal_id}/month-amount", response_class=HTMLResponse)
def reset_goal_month_amount_route(
    request: Request,
    goal_id: int,
    month: str = Query(""),
    filter: str = Query("all"),
    day: int | None = Query(None),
    macro: str = Query(""),
    status: str = Query("all"),
    q: str = Query(""),
    h: str = Query("6"),
) -> HTMLResponse:
    target_month = valid_month(month)
    hist_months = parse_history_months(h)
    try:
        clear_goal_month_override(goal_id, target_month)
    except GoalMonthLockedError as exc:
        ctx = build_workspace_context(
            target_month,
            filter,
            day,
            macro_filter=macro,
            status_filter=status,
            search_q=q,
            history_months=hist_months,
        )
        ctx["goal_errors"] = {goal_id: str(exc)}
        return templates.TemplateResponse(request, "partials/workspace.html", ctx, status_code=422)
    ctx = build_workspace_context(
        target_month,
        filter,
        day,
        macro_filter=macro,
        status_filter=status,
        search_q=q,
        history_months=hist_months,
    )
    return templates.TemplateResponse(request, "partials/workspace.html", ctx)


@router.post("/goals/{goal_id}/toggle-contributed", response_class=HTMLResponse)
def goal_toggle_contributed_route(
    request: Request,
    goal_id: int,
    month: str = Form(""),
    filter_mode: str = Form("all"),
    selected_day: int | None = Form(None),
    macro: str = Form(""),
    status: str = Form("all"),
    q: str = Form(""),
    h: str = Form("6"),
) -> HTMLResponse:
    target_month = valid_month(month)
    res = toggle_goal_contributed(goal_id, target_month)
    if res is None:
        raise HTTPException(status_code=404, detail="Objetivo não encontrado.")
    ctx = build_workspace_context(
        target_month,
        filter_mode,
        selected_day,
        macro_filter=macro,
        status_filter=status,
        search_q=q,
        history_months=parse_history_months(h),
    )
    return templates.TemplateResponse(request, "partials/workspace.html", ctx)


@router.delete("/goals/{goal_id}", response_class=HTMLResponse)
def delete_goal_route(
    request: Request,
    goal_id: int,
    month: str = Query(""),
    filter: str = Query("all"),
    day: int | None = Query(None),
    macro: str = Query(""),
    status: str = Query("all"),
    q: str = Query(""),
    h: str = Query("6"),
) -> HTMLResponse:
    ok = delete_goal(goal_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Objetivo não encontrado.")
    ctx = build_workspace_context(
        valid_month(month),
        filter,
        day,
        macro_filter=macro,
        status_filter=status,
        search_q=q,
        history_months=parse_history_months(h),
    )
    response = templates.TemplateResponse(request, "partials/workspace.html", ctx)
    response.headers["HX-Trigger"] = "closeModal"
    return response
