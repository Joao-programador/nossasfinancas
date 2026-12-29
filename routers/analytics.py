from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse, Response

from repositories.categories import fetch_categories
from repositories.connection import db_session
from repositories.goals import fetch_goals_for_month
from routers.web import build_shell_context, templates
from services.analytics import (
    build_category_evolution,
    build_heatmap_365,
    build_retrospective,
    build_sankey_svg,
    compare_two_months,
)
from services.formatting import money_decimal, shift_month, valid_month
from services.intelligence import (
    build_pomar_svg_spec,
    compute_cafezinho_effect,
    compute_financial_health,
    compute_personal_inflation,
    detect_anomalies,
)
from services.reports import render_standalone_html
from services.simulator import LIFE_PHASE_PACKAGES, run_simulation

router = APIRouter()


def _parse_year(raw: int | str | None, fallback_month: str) -> int:
    try:
        if raw is not None and str(raw).strip():
            return max(2020, min(2100, int(str(raw).strip())))
    except (TypeError, ValueError):
        pass
    try:
        return int(fallback_month.split("-")[0])
    except (TypeError, ValueError):
        return date.today().year


def _build_analises_context(
    month: str,
    span: int = 12,
    year: int | None = None,
    month_a: str | None = None,
    month_b: str | None = None,
) -> dict[str, Any]:
    target = valid_month(month)
    safe_span = 1 if span <= 1 else (3 if span == 3 else (6 if span == 6 else 12))
    safe_year = _parse_year(year, target)
    cmp_a = valid_month(month_a) if month_a else shift_month(target, -1)
    cmp_b = valid_month(month_b) if month_b else target

    with db_session() as conn:
        health = compute_financial_health(conn, target)
        anomalies = detect_anomalies(conn, target)
        inflation = compute_personal_inflation(conn, target)
        cafezinho = compute_cafezinho_effect(conn, target, max_ticket=50.0)
        sankey = build_sankey_svg(conn, target, span_months=safe_span)
        heatmap = build_heatmap_365(conn, safe_year)
        evolution = build_category_evolution(conn, target, months_count=12 if safe_span >= 12 else 6)
        comparison = compare_two_months(conn, cmp_a, cmp_b)
        goals = fetch_goals_for_month(conn, target)

    goal_pomars = []
    for g in goals:
        t_amt = money_decimal(g["target_amount"])
        s_amt = money_decimal(g["current_saved"])
        pct = float((s_amt / t_amt * money_decimal(100))) if t_amt > money_decimal(0) else 0.0
        goal_pomars.append(
            {
                "id": g["id"],
                "title": g["title"],
                "current_saved": float(s_amt),
                "target_amount": float(t_amt),
                "spec": build_pomar_svg_spec(pct),
            }
        )

    tot_t = sum((money_decimal(g["target_amount"]) for g in goals), money_decimal(0))
    tot_s = sum((money_decimal(g["current_saved"]) for g in goals), money_decimal(0))
    overall_pct = float((tot_s / tot_t * money_decimal(100))) if tot_t > money_decimal(0) else 0.0
    overall_pomar = build_pomar_svg_spec(overall_pct)

    shell = build_shell_context("financas", month=target, show_month_nav=False)
    return {
        **shell,
        "month": target,
        "span": safe_span,
        "year": safe_year,
        "health": health,
        "anomalies": anomalies,
        "inflation": inflation,
        "cafezinho": cafezinho,
        "sankey": sankey,
        "heatmap": heatmap,
        "evolution": evolution,
        "comparison": comparison,
        "month_a": cmp_a,
        "month_b": cmp_b,
        "goal_pomars": goal_pomars,
        "overall_pomar": overall_pomar,
    }


@router.get("/financas/analises", response_class=HTMLResponse)
def analises_page(
    request: Request,
    month: str | None = Query(default=None),
    span: int = Query(default=12),
    year: int | None = Query(default=None),
) -> HTMLResponse:
    target = valid_month(month)
    ctx = _build_analises_context(target, span=span, year=year)
    return templates.TemplateResponse(request, "financas/analises.html", ctx)


@router.get("/financas/analises/compare", response_class=HTMLResponse)
def analises_compare(
    request: Request,
    month_a: str | None = Query(default=None),
    month_b: str | None = Query(default=None),
    span: int = Query(default=12),
    year: int | None = Query(default=None),
) -> HTMLResponse:
    mb = valid_month(month_b)
    ma = valid_month(month_a) if month_a else shift_month(mb, -1)
    ctx = _build_analises_context(mb, span=span, year=year, month_a=ma, month_b=mb)
    ctx["focus_compare"] = True
    return templates.TemplateResponse(request, "financas/analises.html", ctx)


@router.get("/financas/retrospectiva", response_class=HTMLResponse)
def retrospectiva_page(
    request: Request,
    year: int | None = Query(default=None),
) -> HTMLResponse:
    safe_year = _parse_year(year, f"{date.today().year:04d}-01")
    month_ref = f"{safe_year:04d}-{date.today().month:02d}"
    with db_session() as conn:
        retro = build_retrospective(conn, safe_year)
    shell = build_shell_context("financas", month=month_ref, show_month_nav=False)
    return templates.TemplateResponse(
        request,
        "financas/retrospectiva.html",
        {
            **shell,
            "year": safe_year,
            "prev_year": safe_year - 1,
            "next_year": safe_year + 1,
            "retro": retro,
        },
    )


def _simulator_modal_context(
    month: str,
    scenario: str = "installment",
    form: dict[str, Any] | None = None,
    result: dict[str, Any] | None = None,
    error_message: str = "",
) -> dict[str, Any]:
    target = valid_month(month)
    with db_session() as conn:
        cats = fetch_categories(conn)
    shell = build_shell_context("financas", month=target, show_month_nav=False)
    safe_scenario = scenario if scenario in ("installment", "boost_goals", "income_drop", "split_compare", "life_phase") else "installment"
    default_form = {
        "amount": "1200",
        "installments": "6",
        "owner": "couple",
        "category": "",
        "extra_monthly": "300",
        "partner": "p1",
        "drop_pct": "20",
        "manual_p1_pct": "60",
        "package": "morar_juntos",
    }
    if form:
        default_form.update(form)
    return {
        **shell,
        "month": target,
        "scenario": safe_scenario,
        "categories": cats,
        "life_packages": list(LIFE_PHASE_PACKAGES.values()),
        "form": default_form,
        "result": result,
        "error_message": error_message,
    }


@router.get("/modal/simulator", response_class=HTMLResponse)
def simulator_modal_get(
    request: Request,
    month: str | None = Query(default=None),
    scenario: str = Query(default="installment"),
) -> HTMLResponse:
    target = valid_month(month)
    ctx = _simulator_modal_context(target, scenario=scenario)
    return templates.TemplateResponse(request, "partials/simulator_modal.html", ctx)


@router.post("/simulator/run", response_class=HTMLResponse)
async def simulator_modal_run(request: Request) -> HTMLResponse:
    form_data = await request.form()
    raw = {k: str(v) for k, v in form_data.items()}
    target = valid_month(raw.get("month"))
    scenario = raw.get("scenario") or "installment"
    if scenario not in ("installment", "boost_goals", "income_drop", "split_compare", "life_phase"):
        ctx = _simulator_modal_context(
            target,
            scenario="installment",
            form=raw,
            error_message="Cenário de simulação inválido.",
        )
        return templates.TemplateResponse(
            request,
            "partials/simulator_modal.html",
            ctx,
            status_code=422,
            headers={"HX-Retarget": "#dialog-content", "HX-Reswap": "innerHTML"},
        )

    if scenario == "installment":
        try:
            inst = int(str(raw.get("installments") or "0").strip())
        except ValueError:
            inst = 0
        if inst < 1 or inst > 72:
            ctx = _simulator_modal_context(
                target,
                scenario=scenario,
                form=raw,
                error_message="Informe um número de parcelas entre 1 e 72.",
            )
            return templates.TemplateResponse(
                request,
                "partials/simulator_modal.html",
                ctx,
                status_code=422,
                headers={"HX-Retarget": "#dialog-content", "HX-Reswap": "innerHTML"},
            )

    result = run_simulation(scenario, raw, target)
    ctx = _simulator_modal_context(target, scenario=scenario, form=raw, result=result)
    return templates.TemplateResponse(request, "partials/simulator_modal.html", ctx)


@router.get("/report/month.html")
def report_month_download(month: str | None = Query(default=None)) -> Response:
    target = valid_month(month)
    html_body = render_standalone_html(target, kind="month")
    filename = f"relatorio-{target}.html"
    return Response(
        content=html_body,
        media_type="text/html; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/report/year.html")
def report_year_download(year: int | None = Query(default=None)) -> Response:
    safe_year = _parse_year(year, f"{date.today().year:04d}-01")
    html_body = render_standalone_html(f"{safe_year:04d}-01", kind="year")
    filename = f"retrospectiva-{safe_year}.html"
    return Response(
        content=html_body,
        media_type="text/html; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
