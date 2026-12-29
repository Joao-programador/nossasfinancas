from __future__ import annotations

from fastapi import APIRouter, Form, Query, Request
from fastapi.responses import HTMLResponse

from repositories.connection import db_session
from repositories.settings import (
    clear_month_split_override,
    get_effective_split,
    get_settings,
    parse_enabled_modules,
    set_month_split_override,
    update_extended_settings,
    update_settings,
    update_split_mode,
)
from routers.web import parse_history_months, templates
from services.finance import build_workspace_context
from services.formatting import month_label_short, valid_month

router = APIRouter()


@router.get("/modal/settings", response_class=HTMLResponse)
def modal_settings(
    request: Request,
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
        settings = get_settings(conn)
        eff = get_effective_split(conn, target_month, settings)
    return templates.TemplateResponse(
        request,
        "partials/settings_modal.html",
        {
            "month": target_month,
            "month_label_short": month_label_short(target_month),
            "filter_mode": filter,
            "macro_filter": macro,
            "status_filter": status,
            "search_q": q,
            "history_months": parse_history_months(h),
            "selected_day": day or 1,
            "settings": {
                **settings,
                "split_mode": eff["split_mode"],
                "custom_p1_pct": eff["custom_p1_pct"],
            },
            "enabled_modules": parse_enabled_modules(settings.get("enabled_modules_json")),
            "is_month_override": eff["is_month_override"],
            "errors": {},
        },
    )


@router.post("/settings", response_class=HTMLResponse)
def update_settings_route(
    request: Request,
    partner1_name: str = Form(""),
    partner2_name: str = Form(""),
    split_mode: str = Form("proportional"),
    custom_p1_pct: str = Form("50"),
    apply_scope: str = Form("global"),
    view_month: str = Form(""),
    filter_mode: str = Form("all"),
    selected_day: int | None = Form(None),
    macro: str = Form(""),
    status: str = Form("all"),
    q: str = Form(""),
    h: str = Form("6"),
    couple_income_policy: str | None = Form(None),
    default_home_tab: str | None = Form(None),
    p1_weekly_hours: str | None = Form(None),
    p2_weekly_hours: str | None = Form(None),
    emergency_target_months: str | None = Form(None),
    fun_money_pct: str | None = Form(None),
    mod_compras: str | None = Form(None),
    mod_casa: str | None = Form(None),
    mod_planos: str | None = Form(None),
    mod_agenda: str | None = Form(None),
    mod_cozinha: str | None = Form(None),
    mod_pets: str | None = Form(None),
    mod_patrimonio: str | None = Form(None),
    modules_form_present: str | None = Form(None),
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
    hist_months = parse_history_months(h)
    if errors:
        resp = templates.TemplateResponse(
            request,
            "partials/settings_modal.html",
            {
                "month": target_month,
                "month_label_short": month_label_short(target_month),
                "filter_mode": filter_mode,
                "macro_filter": macro,
                "status_filter": status,
                "search_q": q,
                "history_months": hist_months,
                "selected_day": selected_day or 1,
                "settings": {
                    "partner1_name": p1,
                    "partner2_name": p2,
                    "split_mode": mode,
                    "custom_p1_pct": pct,
                },
                "is_month_override": apply_scope == "month",
                "errors": errors,
            },
            status_code=422,
        )
        resp.headers["HX-Retarget"] = "#dialog-content"
        resp.headers["HX-Reswap"] = "innerHTML"
        return resp

    if apply_scope == "month":
        # Atualiza nomes globalmente, mas aplica a regra de divisao apenas neste mes
        with db_session() as conn:
            current = get_settings(conn)
        update_settings(p1, p2, current["split_mode"], float(current["custom_p1_pct"]))
        set_month_split_override(target_month, mode, round(pct, 1))
    else:
        update_settings(p1, p2, mode, round(pct, 1))
        clear_month_split_override(target_month)

    def _safe_float(raw: str | None) -> float | None:
        if raw is None or not raw.strip():
            return None
        try:
            return float(raw.strip().replace(",", "."))
        except ValueError:
            return None

    def _safe_int(raw: str | None) -> int | None:
        if raw is None or not raw.strip():
            return None
        try:
            return int(raw.strip())
        except ValueError:
            return None

    enabled_mods = None
    if modules_form_present is not None or any(
        v is not None for v in (mod_compras, mod_casa, mod_planos, mod_agenda, mod_cozinha, mod_pets, mod_patrimonio)
    ):
        enabled_mods = {
            "today": True,
            "financas": True,
            "compras": mod_compras in ("1", "true", "on", "yes"),
            "casa": mod_casa in ("1", "true", "on", "yes"),
            "planos": mod_planos in ("1", "true", "on", "yes"),
            "agenda": mod_agenda in ("1", "true", "on", "yes"),
            "cozinha": mod_cozinha in ("1", "true", "on", "yes"),
            "pets": mod_pets in ("1", "true", "on", "yes"),
            "patrimonio": mod_patrimonio in ("1", "true", "on", "yes"),
        }

    update_extended_settings(
        couple_income_policy=couple_income_policy,
        default_home_tab=default_home_tab,
        enabled_modules=enabled_mods,
        p1_weekly_hours=_safe_float(p1_weekly_hours),
        p2_weekly_hours=_safe_float(p2_weekly_hours),
        emergency_target_months=_safe_int(emergency_target_months),
        fun_money_pct=_safe_float(fun_money_pct),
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


@router.post("/settings/split", response_class=HTMLResponse)
def quick_split_route(
    request: Request,
    split_mode: str = Form("proportional"),
    apply_scope: str = Form("month"),
    month: str = Form(""),
    filter_mode: str = Form("all"),
    selected_day: int | None = Form(None),
    macro: str = Form(""),
    status: str = Form("all"),
    q: str = Form(""),
    h: str = Form("6"),
    couple_income_policy: str | None = Form(None),
    default_home_tab: str | None = Form(None),
    p1_weekly_hours: str | None = Form(None),
    p2_weekly_hours: str | None = Form(None),
    emergency_target_months: str | None = Form(None),
    fun_money_pct: str | None = Form(None),
    mod_compras: str | None = Form(None),
    mod_casa: str | None = Form(None),
    mod_planos: str | None = Form(None),
    mod_agenda: str | None = Form(None),
    mod_cozinha: str | None = Form(None),
    mod_pets: str | None = Form(None),
    mod_patrimonio: str | None = Form(None),
    modules_form_present: str | None = Form(None),
) -> HTMLResponse:
    target_month = valid_month(month)
    mode = split_mode if split_mode in ("proportional", "equal", "custom") else "proportional"
    if apply_scope == "month":
        with db_session() as conn:
            eff = get_effective_split(conn, target_month)
        set_month_split_override(target_month, mode, float(eff["custom_p1_pct"]))
    else:
        update_split_mode(mode)
        clear_month_split_override(target_month)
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


@router.delete("/settings/month-split", response_class=HTMLResponse)
def reset_month_split_route(
    request: Request,
    month: str = Query(""),
    filter: str = Query("all"),
    day: int | None = Query(None),
    macro: str = Query(""),
    status: str = Query("all"),
    q: str = Query(""),
    h: str = Query("6"),
) -> HTMLResponse:
    target_month = valid_month(month)
    clear_month_split_override(target_month)
    ctx = build_workspace_context(
        target_month,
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
