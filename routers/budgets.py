from __future__ import annotations

from fastapi import APIRouter, Form, Query, Request
from fastapi.responses import HTMLResponse

from repositories.categories import save_budgets, set_single_budget
from routers.web import parse_history_months, templates
from services.finance import (
    build_budget_modal_context,
    build_workspace_context,
    validate_category_budget_cap,
)
from services.formatting import format_pct, parse_pct, valid_month

router = APIRouter()


@router.get("/modal/budgets", response_class=HTMLResponse)
def modal_budgets(
    request: Request,
    month: str | None = Query(default=None),
    filter: str = Query(default="all"),
    day: int | None = Query(default=None),
    macro: str = Query(default=""),
    status: str = Query(default="all"),
    q: str = Query(default=""),
    h: str = Query(default="6"),
) -> HTMLResponse:
    ctx = build_budget_modal_context(valid_month(month), filter, day)
    ctx["macro_filter"] = macro
    ctx["status_filter"] = status
    ctx["search_q"] = q
    ctx["history_months"] = parse_history_months(h)
    return templates.TemplateResponse(request, "partials/budgets_modal.html", ctx)


@router.post("/budgets", response_class=HTMLResponse)
def save_budgets_route(
    request: Request,
    cat_name: list[str] = Form(default=[]),
    cat_pct: list[str] = Form(default=[]),
    cat_macro: list[str] = Form(default=[]),
    goals_target_pct: str = Form("0"),
    view_month: str = Form(""),
    filter_mode: str = Form("all"),
    selected_day: int | None = Form(None),
    macro: str = Form(""),
    status: str = Form("all"),
    q: str = Form(""),
    h: str = Form("6"),
) -> HTMLResponse:
    target_month = valid_month(view_month)
    hist_months = parse_history_months(h)
    error_message = ""
    budgets_map: dict[str, float] = {}
    rows_echo: list[dict[str, str]] = []

    for idx, (name, raw_pct) in enumerate(zip(cat_name, cat_pct)):
        clean_name = name.strip()[:40]
        if not clean_name:
            continue
        macro_label = cat_macro[idx] if idx < len(cat_macro) else "Sem macrocategoria"
        parsed = parse_pct(raw_pct)
        rows_echo.append({"name": clean_name, "pct": raw_pct.strip(), "macro_name": macro_label})
        if parsed is None:
            error_message = f"Percentual inválido em '{clean_name}'. Use valores entre 0 e 100."
        elif parsed > 0:
            budgets_map[clean_name] = parsed

    parsed_goals = parse_pct(goals_target_pct)
    if parsed_goals is None:
        if not error_message:
            error_message = "Percentual inválido em 'Objetivos'. Use um valor entre 0 e 100."
        goals_for_sum = 0.0
    else:
        goals_for_sum = parsed_goals

    total_sum = round(sum(budgets_map.values()) + goals_for_sum, 1)
    if not error_message and total_sum > 100.0:
        error_message = (
            f"A soma dos percentuais está em {format_pct(total_sum)} (passou de 100%). "
            "Ajuste alguma categoria para fechar em até 100%."
        )

    if error_message:
        err_ctx = build_budget_modal_context(target_month, filter_mode, selected_day)
        err_ctx["macro_filter"] = macro
        err_ctx["status_filter"] = status
        err_ctx["search_q"] = q
        err_ctx["history_months"] = hist_months
        err_ctx["rows"] = rows_echo
        err_ctx["goals_target_pct_input"] = goals_target_pct.strip()
        err_ctx["error_message"] = error_message
        resp = templates.TemplateResponse(
            request,
            "partials/budgets_modal.html",
            err_ctx,
            status_code=422,
        )
        resp.headers["HX-Retarget"] = "#dialog-content"
        resp.headers["HX-Reswap"] = "innerHTML"
        return resp

    save_budgets(budgets_map, goals_for_sum)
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


@router.post("/budgets/single", response_class=HTMLResponse)
def save_single_budget_route(
    request: Request,
    category: str = Form(""),
    target_pct: str = Form("0"),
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
    clean_cat = category.strip()[:40]
    ckey = clean_cat.lower()
    parsed = parse_pct(target_pct)
    if parsed is None:
        msg = "Digite um percentual válido entre 0 e 100."
        ctx = build_workspace_context(
            target_month,
            filter_mode,
            selected_day,
            macro_filter=macro,
            status_filter=status,
            search_q=q,
            history_months=hist_months,
        )
        ctx["cat_budget_errors"] = {ckey: msg}
        if not any(c["cat_key"] == ckey for c in ctx["expense_categories"]):
            ctx["cat_error"] = f"{clean_cat}: {msg}"
        return templates.TemplateResponse(request, "partials/workspace.html", ctx, status_code=422)

    cap_err = validate_category_budget_cap(new_pct=parsed, exclude_name=clean_cat)
    if cap_err:
        ctx = build_workspace_context(
            target_month,
            filter_mode,
            selected_day,
            macro_filter=macro,
            status_filter=status,
            search_q=q,
            history_months=hist_months,
        )
        ctx["cat_budget_errors"] = {ckey: cap_err}
        if not any(c["cat_key"] == ckey for c in ctx["expense_categories"]):
            ctx["cat_error"] = f"{clean_cat}: {cap_err}"
        return templates.TemplateResponse(request, "partials/workspace.html", ctx, status_code=422)

    set_single_budget(clean_cat, parsed)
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
