from __future__ import annotations

import random
import sqlite3
from datetime import date

from fastapi import APIRouter, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse

from repositories.connection import db_session
from repositories.plans import (
    add_ingredients_to_grocery,
    clear_weekly_menu_slot,
    create_date_idea,
    create_media_item,
    create_recipe,
    create_trip,
    create_trip_day,
    create_trip_packing,
    delete_date_idea,
    delete_media_item,
    delete_recipe,
    delete_trip,
    delete_trip_day,
    delete_trip_packing,
    get_date_idea,
    get_recipe,
    get_trip,
    list_date_ideas,
    mark_date_idea_done,
    schedule_date_idea,
    set_media_status,
    toggle_recipe_favorite,
    toggle_trip_packing,
    update_date_idea,
    update_media_item,
    update_recipe,
    update_trip,
    update_trip_day,
    upsert_weekly_menu_slot,
)
from routers.web import templates
from services.plans import (
    TIME_RE,
    build_cozinha_context,
    build_passeios_context,
    build_plans_page_context,
    build_trip_detail_context,
    build_viagens_context,
    normalize_iso_date,
    parse_ingredients,
    parse_optional_money,
    parse_positive_decimal,
)
from services.undo import make_toast_header

router = APIRouter()

_VALID_COST_TIERS = ("free", "low", "medium", "special")
_VALID_WEATHERS = ("any", "sun", "rain", "home")
_VALID_DURATIONS = ("quick", "half_day", "full_day", "weekend")
_VALID_TRIP_KINDS = ("trip", "project")
_VALID_TRIP_STATUSES = ("planning", "active", "done")
_VALID_SPLIT_MODES = ("proportional", "equal", "custom")
_VALID_OWNERS = ("p1", "p2", "couple")
_VALID_MEAL_KINDS = ("breakfast", "lunch", "dinner", "snack", "dessert")
_VALID_MEDIA_STATUSES = ("want", "doing", "done")
_VALID_MEAL_SLOTS = ("lunch", "dinner")


def _tab_template(tab: str) -> str:
    if tab == "viagens":
        return "plans/tab_viagens.html"
    if tab == "cozinha":
        return "plans/tab_cozinha_cultura.html"
    return "plans/tab_passeios.html"


# ---------------------------------------------------------------------------
# Pagina principal (/planos)
# ---------------------------------------------------------------------------


@router.get("/planos", response_class=HTMLResponse)
def plans_page(
    request: Request,
    tab: str = Query(default="passeios"),
    cost_tier: str = Query(default=""),
    weather: str = Query(default=""),
    status: str = Query(default=""),
    trip_kind: str = Query(default=""),
    trip_status: str = Query(default=""),
    week: str = Query(default=""),
    meal_kind: str = Query(default=""),
    media_kind: str = Query(default=""),
    media_status: str = Query(default=""),
) -> HTMLResponse:
    ctx = build_plans_page_context(
        tab=tab,
        cost_tier=cost_tier,
        weather=weather,
        status_filter=status,
        trip_kind=trip_kind,
        trip_status=trip_status,
        week_start=week,
        meal_kind=meal_kind,
        media_kind=media_kind,
        media_status=media_status,
    )
    if (
        request.headers.get("hx-request") == "true"
        and request.headers.get("hx-target") == "plans-tab-body"
    ):
        resp = templates.TemplateResponse(request, _tab_template(ctx["plans_tab"]), ctx)
        resp.headers["HX-Push-Url"] = f"/planos?tab={ctx['plans_tab']}"
        return resp
    return templates.TemplateResponse(request, "plans/page.html", ctx)


# ---------------------------------------------------------------------------
# 1. PASSEIOS & DATES
# ---------------------------------------------------------------------------


@router.post("/planos/passeios", response_class=HTMLResponse)
def create_date_idea_route(
    request: Request,
    title: str = Form(""),
    cost_tier: str = Form("low"),
    weather: str = Form("any"),
    duration: str = Form("half_day"),
    neighborhood: str = Form(""),
    estimated_cost: str = Form(""),
    memory_note: str = Form(""),
    filter_cost_tier: str = Form(""),
    filter_weather: str = Form(""),
) -> HTMLResponse:
    clean_title = title.strip()[:120]
    c_tier = cost_tier if cost_tier in _VALID_COST_TIERS else "low"
    c_weather = weather if weather in _VALID_WEATHERS else "any"
    c_duration = duration if duration in _VALID_DURATIONS else "half_day"
    clean_neigh = neighborhood.strip()[:80]
    clean_note = memory_note.strip()[:500]
    form_echo = {
        "title": title,
        "cost_tier": c_tier,
        "weather": c_weather,
        "duration": c_duration,
        "neighborhood": neighborhood,
        "estimated_cost": estimated_cost,
        "memory_note": memory_note,
    }
    if not clean_title:
        return templates.TemplateResponse(
            request,
            "plans/tab_passeios.html",
            build_passeios_context(
                cost_tier=filter_cost_tier,
                weather=filter_weather,
                error_message="Escreva um nome para a ideia de passeio.",
                form_data=form_echo,
            ),
            status_code=422,
        )
    ok_amt, est_val = parse_optional_money(estimated_cost)
    if not ok_amt:
        return templates.TemplateResponse(
            request,
            "plans/tab_passeios.html",
            build_passeios_context(
                cost_tier=filter_cost_tier,
                weather=filter_weather,
                error_message="Custo estimado inválido (ex: 80 ou 120,50).",
                form_data=form_echo,
            ),
            status_code=422,
        )
    create_date_idea(
        title=clean_title,
        cost_tier=c_tier,
        weather=c_weather,
        duration=c_duration,
        neighborhood=clean_neigh,
        estimated_cost=est_val,
        memory_note=clean_note,
    )
    resp = templates.TemplateResponse(
        request,
        "plans/tab_passeios.html",
        build_passeios_context(cost_tier=filter_cost_tier, weather=filter_weather),
    )
    resp.headers["HX-Trigger"] = make_toast_header("Ideia de passeio anotada.")
    return resp


@router.post("/planos/passeios/sortear", response_class=HTMLResponse)
def draw_date_idea_route(
    request: Request,
    filter_cost_tier: str = Form(""),
    filter_weather: str = Form(""),
) -> HTMLResponse:
    with db_session() as conn:
        candidates = [
            r
            for r in list_date_ideas(conn, cost_tier=filter_cost_tier, weather=filter_weather)
            if r["status"] != "done"
        ]
        if not candidates:
            candidates = list_date_ideas(conn, cost_tier=filter_cost_tier, weather=filter_weather)

    if not candidates:
        return templates.TemplateResponse(
            request,
            "plans/tab_passeios.html",
            build_passeios_context(
                cost_tier=filter_cost_tier,
                weather=filter_weather,
                notice="Nenhuma ideia corresponde aos filtros atuais para sortear.",
            ),
        )
    chosen = random.choice(candidates)
    return templates.TemplateResponse(
        request,
        "plans/tab_passeios.html",
        build_passeios_context(
            cost_tier=filter_cost_tier,
            weather=filter_weather,
            drawn_idea=chosen,
        ),
    )


@router.post("/planos/passeios/{idea_id}", response_class=HTMLResponse)
def update_date_idea_route(
    request: Request,
    idea_id: int,
    title: str = Form(""),
    cost_tier: str = Form("low"),
    weather: str = Form("any"),
    duration: str = Form("half_day"),
    neighborhood: str = Form(""),
    estimated_cost: str = Form(""),
    memory_note: str = Form(""),
    filter_cost_tier: str = Form(""),
    filter_weather: str = Form(""),
) -> HTMLResponse:
    clean_title = title.strip()[:120]
    c_tier = cost_tier if cost_tier in _VALID_COST_TIERS else "low"
    c_weather = weather if weather in _VALID_WEATHERS else "any"
    c_duration = duration if duration in _VALID_DURATIONS else "half_day"
    if not clean_title:
        return templates.TemplateResponse(
            request,
            "plans/tab_passeios.html",
            build_passeios_context(
                cost_tier=filter_cost_tier,
                weather=filter_weather,
                error_message="O título do passeio não pode ficar vazio.",
            ),
            status_code=422,
        )
    ok_amt, est_val = parse_optional_money(estimated_cost)
    if not ok_amt:
        return templates.TemplateResponse(
            request,
            "plans/tab_passeios.html",
            build_passeios_context(
                cost_tier=filter_cost_tier,
                weather=filter_weather,
                error_message="Custo estimado inválido.",
            ),
            status_code=422,
        )
    updated = update_date_idea(
        idea_id,
        title=clean_title,
        cost_tier=c_tier,
        weather=c_weather,
        duration=c_duration,
        neighborhood=neighborhood.strip()[:80],
        estimated_cost=est_val,
        memory_note=memory_note.strip()[:500],
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Passeio não encontrado")
    resp = templates.TemplateResponse(
        request,
        "plans/tab_passeios.html",
        build_passeios_context(cost_tier=filter_cost_tier, weather=filter_weather),
    )
    resp.headers["HX-Trigger"] = make_toast_header("Passeio atualizado.")
    return resp


@router.delete("/planos/passeios/{idea_id}", response_class=HTMLResponse)
def delete_date_idea_route(
    request: Request,
    idea_id: int,
    filter_cost_tier: str = Query(default=""),
    filter_weather: str = Query(default=""),
) -> HTMLResponse:
    delete_date_idea(idea_id)
    resp = templates.TemplateResponse(
        request,
        "plans/tab_passeios.html",
        build_passeios_context(cost_tier=filter_cost_tier, weather=filter_weather),
    )
    resp.headers["HX-Trigger"] = make_toast_header("Passeio removido.", level="info")
    return resp


@router.post("/planos/passeios/{idea_id}/schedule", response_class=HTMLResponse)
def schedule_date_idea_route(
    request: Request,
    idea_id: int,
    planned_date: str = Form(""),
    event_time: str = Form(""),
    location: str = Form(""),
    filter_cost_tier: str = Form(""),
    filter_weather: str = Form(""),
) -> HTMLResponse:
    iso = normalize_iso_date(planned_date)
    if not iso:
        return templates.TemplateResponse(
            request,
            "plans/tab_passeios.html",
            build_passeios_context(
                cost_tier=filter_cost_tier,
                weather=filter_weather,
                error_message="Escolha uma data válida para agendar na Agenda.",
            ),
            status_code=422,
        )
    clean_time = event_time.strip()[:5]
    if clean_time and not TIME_RE.match(clean_time):
        clean_time = ""
    event_id = schedule_date_idea(
        idea_id,
        planned_date=iso,
        event_time=clean_time,
        location=location.strip()[:100],
    )
    if event_id is None:
        raise HTTPException(status_code=404, detail="Passeio não encontrado")
    resp = templates.TemplateResponse(
        request,
        "plans/tab_passeios.html",
        build_passeios_context(cost_tier=filter_cost_tier, weather=filter_weather),
    )
    resp.headers["HX-Trigger"] = make_toast_header("Passeio agendado na folha Agenda.")
    return resp


@router.post("/planos/passeios/{idea_id}/done", response_class=HTMLResponse)
def mark_date_idea_done_route(
    request: Request,
    idea_id: int,
    done_date: str = Form(""),
    would_repeat: str = Form(""),
    actual_cost: str = Form(""),
    memory_note: str = Form(""),
    filter_cost_tier: str = Form(""),
    filter_weather: str = Form(""),
) -> HTMLResponse:
    with db_session() as conn:
        existing = get_date_idea(conn, idea_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Passeio não encontrado")
    iso_done = normalize_iso_date(done_date) or date.today().isoformat()
    ok_amt, act_val = parse_optional_money(actual_cost)
    if not ok_amt:
        return templates.TemplateResponse(
            request,
            "plans/tab_passeios.html",
            build_passeios_context(
                cost_tier=filter_cost_tier,
                weather=filter_weather,
                error_message="Valor gasto inválido.",
            ),
            status_code=422,
        )
    repeat_val: int | None = None
    if would_repeat == "1":
        repeat_val = 1
    elif would_repeat == "0":
        repeat_val = 0
    note = memory_note.strip()[:500] or str(existing.get("memory_note") or "")
    mark_date_idea_done(
        idea_id,
        done_date=iso_done,
        would_repeat=repeat_val,
        actual_cost=act_val,
        memory_note=note,
    )
    resp = templates.TemplateResponse(
        request,
        "plans/tab_passeios.html",
        build_passeios_context(cost_tier=filter_cost_tier, weather=filter_weather),
    )
    resp.headers["HX-Trigger"] = make_toast_header("Registrado no Diário de lugares que fomos.")
    return resp


# ---------------------------------------------------------------------------
# 2. VIAGENS & PROJETOS
# ---------------------------------------------------------------------------


def _parse_trip_form(
    title: str,
    kind: str,
    start_date: str,
    end_date: str,
    budget_total: str,
    currency_code: str,
    fx_rate_to_brl: str,
    split_mode: str,
    custom_p1_pct: str,
    tag_name: str,
    status: str,
    notes: str,
) -> tuple[dict | None, str]:
    clean_title = title.strip()[:120]
    if not clean_title:
        return None, "Informe um título para a viagem ou projeto."
    c_kind = kind if kind in _VALID_TRIP_KINDS else "trip"
    c_status = status if status in _VALID_TRIP_STATUSES else "planning"
    c_split = split_mode if split_mode in _VALID_SPLIT_MODES else "equal"
    s_date = normalize_iso_date(start_date) if start_date.strip() else None
    e_date = normalize_iso_date(end_date) if end_date.strip() else None
    if start_date.strip() and s_date is None:
        return None, "Data de início inválida."
    if end_date.strip() and e_date is None:
        return None, "Data de término inválida."
    if s_date and e_date and e_date < s_date:
        return None, "A data de término não pode ser anterior ao início."

    ok_budget, bud_val = parse_optional_money(budget_total)
    if not ok_budget:
        return None, "Orçamento inválido (ex: 3500 ou 3500,50)."

    c_currency = (currency_code or "BRL").strip().upper()[:6] or "BRL"
    fx_dec = parse_positive_decimal(fx_rate_to_brl, default=parse_positive_decimal("1"))
    if fx_dec is None:
        return None, "Cotação de câmbio inválida (use número maior que zero, ex: 5,45)."
    if c_currency == "BRL":
        fx_val = 1.0
    else:
        fx_val = float(fx_dec)

    pct_dec = parse_positive_decimal(custom_p1_pct, default=parse_positive_decimal("50"))
    if custom_p1_pct.strip() in ("0", "0,0", "0.0"):
        pct_val = 0.0
    elif pct_dec is None or float(pct_dec) > 100.0:
        return None, "Percentual personalizado deve ficar entre 0 e 100."
    else:
        pct_val = round(float(pct_dec), 1)

    return {
        "title": clean_title,
        "kind": c_kind,
        "start_date": s_date,
        "end_date": e_date,
        "budget_total": bud_val,
        "currency_code": c_currency,
        "fx_rate_to_brl": fx_val,
        "split_mode": c_split,
        "custom_p1_pct": pct_val,
        "tag_name": tag_name.strip()[:40],
        "status": c_status,
        "notes": notes.strip()[:800],
    }, ""


@router.post("/planos/viagens", response_class=HTMLResponse)
def create_trip_route(
    request: Request,
    title: str = Form(""),
    kind: str = Form("trip"),
    start_date: str = Form(""),
    end_date: str = Form(""),
    budget_total: str = Form(""),
    currency_code: str = Form("BRL"),
    fx_rate_to_brl: str = Form("1"),
    split_mode: str = Form("equal"),
    custom_p1_pct: str = Form("50"),
    tag_name: str = Form(""),
    status: str = Form("planning"),
    notes: str = Form(""),
    filter_trip_kind: str = Form(""),
    filter_trip_status: str = Form(""),
) -> HTMLResponse:
    parsed, err = _parse_trip_form(
        title,
        kind,
        start_date,
        end_date,
        budget_total,
        currency_code,
        fx_rate_to_brl,
        split_mode,
        custom_p1_pct,
        tag_name,
        status,
        notes,
    )
    if err or parsed is None:
        return templates.TemplateResponse(
            request,
            "plans/tab_viagens.html",
            build_viagens_context(
                trip_kind=filter_trip_kind,
                trip_status=filter_trip_status,
                error_message=err,
                form_data={
                    "title": title,
                    "kind": kind,
                    "start_date": start_date,
                    "end_date": end_date,
                    "budget_total": budget_total,
                    "currency_code": currency_code,
                    "fx_rate_to_brl": fx_rate_to_brl,
                    "split_mode": split_mode,
                    "custom_p1_pct": custom_p1_pct,
                    "tag_name": tag_name,
                    "status": status,
                    "notes": notes,
                },
            ),
            status_code=422,
        )
    create_trip(**parsed)
    msg = "Viagem ou projeto criado."
    if parsed["tag_name"]:
        msg = f"Criado com tag '{parsed['tag_name']}' pronta para uso."
    resp = templates.TemplateResponse(
        request,
        "plans/tab_viagens.html",
        build_viagens_context(trip_kind=filter_trip_kind, trip_status=filter_trip_status),
    )
    resp.headers["HX-Trigger"] = make_toast_header(msg)
    return resp


@router.get("/planos/viagens/{trip_id}", response_class=HTMLResponse)
def trip_detail_page(
    request: Request,
    trip_id: int,
    packing_owner: str = Query(default="all"),
) -> HTMLResponse:
    ctx = build_trip_detail_context(trip_id, packing_owner=packing_owner)
    if ctx is None:
        raise HTTPException(status_code=404, detail="Viagem ou projeto não encontrado")
    return templates.TemplateResponse(request, "plans/trip_detail.html", ctx)


@router.post("/planos/viagens/{trip_id}", response_class=HTMLResponse)
def update_trip_route(
    request: Request,
    trip_id: int,
    title: str = Form(""),
    kind: str = Form("trip"),
    start_date: str = Form(""),
    end_date: str = Form(""),
    budget_total: str = Form(""),
    currency_code: str = Form("BRL"),
    fx_rate_to_brl: str = Form("1"),
    split_mode: str = Form("equal"),
    custom_p1_pct: str = Form("50"),
    tag_name: str = Form(""),
    status: str = Form("planning"),
    notes: str = Form(""),
    packing_owner: str = Form("all"),
) -> HTMLResponse:
    parsed, err = _parse_trip_form(
        title,
        kind,
        start_date,
        end_date,
        budget_total,
        currency_code,
        fx_rate_to_brl,
        split_mode,
        custom_p1_pct,
        tag_name,
        status,
        notes,
    )
    if err or parsed is None:
        ctx = build_trip_detail_context(trip_id, packing_owner=packing_owner, error_message=err)
        if ctx is None:
            raise HTTPException(status_code=404, detail="Viagem ou projeto não encontrado")
        return templates.TemplateResponse(request, "plans/trip_detail.html", ctx, status_code=422)
    ok = update_trip(trip_id, **parsed)
    if not ok:
        raise HTTPException(status_code=404, detail="Viagem ou projeto não encontrado")
    ctx = build_trip_detail_context(trip_id, packing_owner=packing_owner)
    resp = templates.TemplateResponse(request, "plans/trip_detail.html", ctx)
    resp.headers["HX-Trigger"] = make_toast_header("Dados salvos.")
    return resp


@router.delete("/planos/viagens/{trip_id}", response_class=HTMLResponse)
def delete_trip_route(
    request: Request,
    trip_id: int,
    from_detail: str = Query(default=""),
    filter_trip_kind: str = Query(default=""),
    filter_trip_status: str = Query(default=""),
) -> HTMLResponse:
    delete_trip(trip_id)
    if from_detail == "1" and request.headers.get("hx-request") == "true":
        resp = HTMLResponse("", status_code=200)
        resp.headers["HX-Redirect"] = "/planos?tab=viagens"
        return resp
    resp = templates.TemplateResponse(
        request,
        "plans/tab_viagens.html",
        build_viagens_context(trip_kind=filter_trip_kind, trip_status=filter_trip_status),
    )
    resp.headers["HX-Trigger"] = make_toast_header("Removido.", level="info")
    return resp


@router.post("/planos/viagens/{trip_id}/dias", response_class=HTMLResponse)
def create_trip_day_route(
    request: Request,
    trip_id: int,
    day_order: str = Form("1"),
    day_date: str = Form(""),
    title: str = Form(""),
    details: str = Form(""),
    packing_owner: str = Form("all"),
) -> HTMLResponse:
    with db_session() as conn:
        if not get_trip(conn, trip_id):
            raise HTTPException(status_code=404, detail="Viagem não encontrada")
    clean_title = title.strip()[:120]
    if not clean_title:
        ctx = build_trip_detail_context(
            trip_id,
            packing_owner=packing_owner,
            error_message="Escreva o título do dia no roteiro.",
        )
        return templates.TemplateResponse(request, "plans/trip_detail.html", ctx, status_code=422)
    try:
        order_int = max(1, min(365, int(day_order or "1")))
    except ValueError:
        order_int = 1
    iso_date = normalize_iso_date(day_date) if day_date.strip() else None
    create_trip_day(
        trip_id,
        day_order=order_int,
        day_date=iso_date,
        title=clean_title,
        details=details.strip()[:800],
    )
    ctx = build_trip_detail_context(trip_id, packing_owner=packing_owner)
    resp = templates.TemplateResponse(request, "plans/trip_detail.html", ctx)
    resp.headers["HX-Trigger"] = make_toast_header("Dia adicionado ao roteiro.")
    return resp


@router.post("/planos/viagens/{trip_id}/dias/{day_id}", response_class=HTMLResponse)
def update_trip_day_route(
    request: Request,
    trip_id: int,
    day_id: int,
    day_order: str = Form("1"),
    day_date: str = Form(""),
    title: str = Form(""),
    details: str = Form(""),
    packing_owner: str = Form("all"),
) -> HTMLResponse:
    clean_title = title.strip()[:120]
    if not clean_title:
        ctx = build_trip_detail_context(
            trip_id,
            packing_owner=packing_owner,
            error_message="O título do dia não pode ficar vazio.",
        )
        return templates.TemplateResponse(request, "plans/trip_detail.html", ctx, status_code=422)
    try:
        order_int = max(1, min(365, int(day_order or "1")))
    except ValueError:
        order_int = 1
    iso_date = normalize_iso_date(day_date) if day_date.strip() else None
    update_trip_day(
        trip_id,
        day_id,
        day_order=order_int,
        day_date=iso_date,
        title=clean_title,
        details=details.strip()[:800],
    )
    ctx = build_trip_detail_context(trip_id, packing_owner=packing_owner)
    resp = templates.TemplateResponse(request, "plans/trip_detail.html", ctx)
    resp.headers["HX-Trigger"] = make_toast_header("Dia atualizado.")
    return resp


@router.delete("/planos/viagens/{trip_id}/dias/{day_id}", response_class=HTMLResponse)
def delete_trip_day_route(
    request: Request,
    trip_id: int,
    day_id: int,
    packing_owner: str = Query(default="all"),
) -> HTMLResponse:
    delete_trip_day(trip_id, day_id)
    ctx = build_trip_detail_context(trip_id, packing_owner=packing_owner)
    return templates.TemplateResponse(request, "plans/trip_detail.html", ctx)


@router.post("/planos/viagens/{trip_id}/mala", response_class=HTMLResponse)
def create_trip_packing_route(
    request: Request,
    trip_id: int,
    item_text: str = Form(""),
    owner: str = Form("couple"),
    packing_owner: str = Form("all"),
) -> HTMLResponse:
    with db_session() as conn:
        if not get_trip(conn, trip_id):
            raise HTTPException(status_code=404, detail="Viagem não encontrada")
    clean_item = item_text.strip()[:120]
    if not clean_item:
        ctx = build_trip_detail_context(
            trip_id,
            packing_owner=packing_owner,
            error_message="Escreva o item da mala antes de adicionar.",
        )
        return templates.TemplateResponse(request, "plans/trip_detail.html", ctx, status_code=422)
    c_owner = owner if owner in _VALID_OWNERS else "couple"
    create_trip_packing(trip_id, item_text=clean_item, owner=c_owner)
    ctx = build_trip_detail_context(trip_id, packing_owner=packing_owner)
    return templates.TemplateResponse(request, "plans/trip_detail.html", ctx)


@router.post("/planos/viagens/{trip_id}/mala/{item_id}/toggle", response_class=HTMLResponse)
def toggle_trip_packing_route(
    request: Request,
    trip_id: int,
    item_id: int,
    packing_owner: str = Form("all"),
) -> HTMLResponse:
    toggle_trip_packing(trip_id, item_id)
    ctx = build_trip_detail_context(trip_id, packing_owner=packing_owner)
    return templates.TemplateResponse(request, "plans/trip_detail.html", ctx)


@router.delete("/planos/viagens/{trip_id}/mala/{item_id}", response_class=HTMLResponse)
def delete_trip_packing_route(
    request: Request,
    trip_id: int,
    item_id: int,
    packing_owner: str = Query(default="all"),
) -> HTMLResponse:
    delete_trip_packing(trip_id, item_id)
    ctx = build_trip_detail_context(trip_id, packing_owner=packing_owner)
    return templates.TemplateResponse(request, "plans/trip_detail.html", ctx)


# ---------------------------------------------------------------------------
# 3. COZINHA & CULTURA
# ---------------------------------------------------------------------------


@router.post("/planos/cardapio", response_class=HTMLResponse)
def save_weekly_menu_route(
    request: Request,
    week_start_date: str = Form(""),
    weekday_num: str = Form("0"),
    meal_slot: str = Form("lunch"),
    recipe_id: str = Form(""),
    custom_meal: str = Form(""),
    filter_meal_kind: str = Form(""),
    filter_media_kind: str = Form(""),
    filter_media_status: str = Form(""),
) -> HTMLResponse:
    iso_week = normalize_iso_date(week_start_date) or ""
    try:
        wd = int(weekday_num)
    except ValueError:
        wd = 0
    wd = max(0, min(6, wd))
    slot = meal_slot if meal_slot in _VALID_MEAL_SLOTS else "lunch"
    rec_id: int | None = None
    if recipe_id.strip().isdigit():
        rec_id = int(recipe_id.strip())
    ctx_base = build_cozinha_context(
        week_start=iso_week,
        meal_kind=filter_meal_kind,
        media_kind=filter_media_kind,
        media_status=filter_media_status,
    )
    upsert_weekly_menu_slot(
        week_start_date=ctx_base["week_start_date"],
        weekday_num=wd,
        meal_slot=slot,
        recipe_id=rec_id,
        custom_meal=custom_meal.strip()[:100],
    )
    ctx = build_cozinha_context(
        week_start=ctx_base["week_start_date"],
        meal_kind=filter_meal_kind,
        media_kind=filter_media_kind,
        media_status=filter_media_status,
    )
    resp = templates.TemplateResponse(request, "plans/tab_cozinha_cultura.html", ctx)
    resp.headers["HX-Trigger"] = make_toast_header("Cardápio atualizado.")
    return resp


@router.post("/planos/cardapio/limpar", response_class=HTMLResponse)
def clear_weekly_menu_route(
    request: Request,
    week_start_date: str = Form(""),
    weekday_num: str = Form("0"),
    meal_slot: str = Form("lunch"),
    filter_meal_kind: str = Form(""),
    filter_media_kind: str = Form(""),
    filter_media_status: str = Form(""),
) -> HTMLResponse:
    try:
        wd = max(0, min(6, int(weekday_num)))
    except ValueError:
        wd = 0
    slot = meal_slot if meal_slot in _VALID_MEAL_SLOTS else "lunch"
    ctx_base = build_cozinha_context(week_start=week_start_date)
    clear_weekly_menu_slot(
        week_start_date=ctx_base["week_start_date"],
        weekday_num=wd,
        meal_slot=slot,
    )
    return templates.TemplateResponse(
        request,
        "plans/tab_cozinha_cultura.html",
        build_cozinha_context(
            week_start=ctx_base["week_start_date"],
            meal_kind=filter_meal_kind,
            media_kind=filter_media_kind,
            media_status=filter_media_status,
        ),
    )


@router.post("/planos/receitas", response_class=HTMLResponse)
def create_recipe_route(
    request: Request,
    title: str = Form(""),
    meal_kind: str = Form("dinner"),
    prep_minutes: str = Form("30"),
    ingredients_raw: str = Form(""),
    instructions: str = Form(""),
    is_favorite: str = Form(""),
    week_start_date: str = Form(""),
    filter_meal_kind: str = Form(""),
    filter_media_kind: str = Form(""),
    filter_media_status: str = Form(""),
) -> HTMLResponse:
    clean_title = title.strip()[:100]
    c_meal = meal_kind if meal_kind in _VALID_MEAL_KINDS else "dinner"
    try:
        prep = max(1, min(1440, int(prep_minutes or "30")))
    except ValueError:
        prep = 30
    form_echo = {
        "recipe_title": title,
        "meal_kind": c_meal,
        "prep_minutes": prep_minutes,
        "ingredients_raw": ingredients_raw,
        "instructions": instructions,
    }
    if not clean_title:
        return templates.TemplateResponse(
            request,
            "plans/tab_cozinha_cultura.html",
            build_cozinha_context(
                week_start=week_start_date,
                meal_kind=filter_meal_kind,
                media_kind=filter_media_kind,
                media_status=filter_media_status,
                error_message="Informe o nome da receita.",
                form_data=form_echo,
            ),
            status_code=422,
        )
    ingredients = parse_ingredients(ingredients_raw)
    try:
        create_recipe(
            title=clean_title,
            meal_kind=c_meal,
            prep_minutes=prep,
            ingredients=ingredients,
            instructions=instructions.strip()[:2000],
            is_favorite=bool(is_favorite),
        )
    except sqlite3.IntegrityError:
        return templates.TemplateResponse(
            request,
            "plans/tab_cozinha_cultura.html",
            build_cozinha_context(
                week_start=week_start_date,
                meal_kind=filter_meal_kind,
                media_kind=filter_media_kind,
                media_status=filter_media_status,
                error_message="Já existe uma receita com esse nome.",
                form_data=form_echo,
            ),
            status_code=422,
        )
    resp = templates.TemplateResponse(
        request,
        "plans/tab_cozinha_cultura.html",
        build_cozinha_context(
            week_start=week_start_date,
            meal_kind=filter_meal_kind,
            media_kind=filter_media_kind,
            media_status=filter_media_status,
        ),
    )
    resp.headers["HX-Trigger"] = make_toast_header("Receita salva no caderninho.")
    return resp


@router.post("/planos/receitas/{recipe_id}", response_class=HTMLResponse)
def update_recipe_route(
    request: Request,
    recipe_id: int,
    title: str = Form(""),
    meal_kind: str = Form("dinner"),
    prep_minutes: str = Form("30"),
    ingredients_raw: str = Form(""),
    instructions: str = Form(""),
    is_favorite: str = Form(""),
    week_start_date: str = Form(""),
    filter_meal_kind: str = Form(""),
    filter_media_kind: str = Form(""),
    filter_media_status: str = Form(""),
) -> HTMLResponse:
    clean_title = title.strip()[:100]
    if not clean_title:
        return templates.TemplateResponse(
            request,
            "plans/tab_cozinha_cultura.html",
            build_cozinha_context(
                week_start=week_start_date,
                meal_kind=filter_meal_kind,
                media_kind=filter_media_kind,
                media_status=filter_media_status,
                error_message="O nome da receita não pode ficar vazio.",
            ),
            status_code=422,
        )
    c_meal = meal_kind if meal_kind in _VALID_MEAL_KINDS else "dinner"
    try:
        prep = max(1, min(1440, int(prep_minutes or "30")))
    except ValueError:
        prep = 30
    ingredients = parse_ingredients(ingredients_raw)
    try:
        updated = update_recipe(
            recipe_id,
            title=clean_title,
            meal_kind=c_meal,
            prep_minutes=prep,
            ingredients=ingredients,
            instructions=instructions.strip()[:2000],
            is_favorite=bool(is_favorite),
        )
    except sqlite3.IntegrityError:
        return templates.TemplateResponse(
            request,
            "plans/tab_cozinha_cultura.html",
            build_cozinha_context(
                week_start=week_start_date,
                meal_kind=filter_meal_kind,
                media_kind=filter_media_kind,
                media_status=filter_media_status,
                error_message="Já existe outra receita com esse nome.",
            ),
            status_code=422,
        )
    if not updated:
        raise HTTPException(status_code=404, detail="Receita não encontrada")
    resp = templates.TemplateResponse(
        request,
        "plans/tab_cozinha_cultura.html",
        build_cozinha_context(
            week_start=week_start_date,
            meal_kind=filter_meal_kind,
            media_kind=filter_media_kind,
            media_status=filter_media_status,
        ),
    )
    resp.headers["HX-Trigger"] = make_toast_header("Receita atualizada.")
    return resp


@router.post("/planos/receitas/{recipe_id}/favorito", response_class=HTMLResponse)
def toggle_recipe_favorite_route(
    request: Request,
    recipe_id: int,
    week_start_date: str = Form(""),
    filter_meal_kind: str = Form(""),
    filter_media_kind: str = Form(""),
    filter_media_status: str = Form(""),
) -> HTMLResponse:
    toggle_recipe_favorite(recipe_id)
    return templates.TemplateResponse(
        request,
        "plans/tab_cozinha_cultura.html",
        build_cozinha_context(
            week_start=week_start_date,
            meal_kind=filter_meal_kind,
            media_kind=filter_media_kind,
            media_status=filter_media_status,
        ),
    )


@router.delete("/planos/receitas/{recipe_id}", response_class=HTMLResponse)
def delete_recipe_route(
    request: Request,
    recipe_id: int,
    week_start_date: str = Query(default=""),
    filter_meal_kind: str = Query(default=""),
    filter_media_kind: str = Query(default=""),
    filter_media_status: str = Query(default=""),
) -> HTMLResponse:
    delete_recipe(recipe_id)
    resp = templates.TemplateResponse(
        request,
        "plans/tab_cozinha_cultura.html",
        build_cozinha_context(
            week_start=week_start_date,
            meal_kind=filter_meal_kind,
            media_kind=filter_media_kind,
            media_status=filter_media_status,
        ),
    )
    resp.headers["HX-Trigger"] = make_toast_header("Receita removida.", level="info")
    return resp


@router.post("/planos/receitas/{recipe_id}/to-grocery", response_class=HTMLResponse)
def recipe_to_grocery_route(
    request: Request,
    recipe_id: int,
    week_start_date: str = Form(""),
    filter_meal_kind: str = Form(""),
    filter_media_kind: str = Form(""),
    filter_media_status: str = Form(""),
) -> HTMLResponse:
    with db_session() as conn:
        rec = get_recipe(conn, recipe_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Receita não encontrada")
    ingredients = parse_ingredients(rec.get("ingredients_json"))
    if not ingredients:
        ctx = build_cozinha_context(
            week_start=week_start_date,
            meal_kind=filter_meal_kind,
            media_kind=filter_media_kind,
            media_status=filter_media_status,
            notice="Esta receita ainda não tem ingredientes cadastrados.",
        )
        return templates.TemplateResponse(request, "plans/tab_cozinha_cultura.html", ctx)
    res = add_ingredients_to_grocery(ingredients, recipe_title=str(rec["title"]))
    added = res["added_count"]
    skipped = res["skipped_count"]
    if added > 0 and skipped > 0:
        msg = f"{added} ingrediente(s) enviados ao Mercado ({skipped} já estavam na lista)."
    elif added > 0:
        msg = f"{added} ingrediente(s) enviados ao Mercado."
    else:
        msg = f"Todos os {skipped} ingredientes já estavam ativos no Mercado."
    ctx = build_cozinha_context(
        week_start=week_start_date,
        meal_kind=filter_meal_kind,
        media_kind=filter_media_kind,
        media_status=filter_media_status,
        notice=msg,
    )
    resp = templates.TemplateResponse(request, "plans/tab_cozinha_cultura.html", ctx)
    resp.headers["HX-Trigger"] = make_toast_header(msg)
    return resp


@router.post("/planos/estante", response_class=HTMLResponse)
def create_media_route(
    request: Request,
    title: str = Form(""),
    kind: str = Form("Filme"),
    suggested_by: str = Form("couple"),
    status: str = Form("want"),
    rating_note: str = Form(""),
    week_start_date: str = Form(""),
    filter_meal_kind: str = Form(""),
    filter_media_kind: str = Form(""),
    filter_media_status: str = Form(""),
) -> HTMLResponse:
    clean_title = title.strip()[:120]
    clean_kind = kind.strip()[:40] or "Outro"
    c_sugg = suggested_by if suggested_by in _VALID_OWNERS else "couple"
    c_status = status if status in _VALID_MEDIA_STATUSES else "want"
    if not clean_title:
        return templates.TemplateResponse(
            request,
            "plans/tab_cozinha_cultura.html",
            build_cozinha_context(
                week_start=week_start_date,
                meal_kind=filter_meal_kind,
                media_kind=filter_media_kind,
                media_status=filter_media_status,
                error_message="Informe o título para adicionar à Estante a Dois.",
            ),
            status_code=422,
        )
    create_media_item(
        kind=clean_kind,
        title=clean_title,
        suggested_by=c_sugg,
        status=c_status,
        rating_note=rating_note.strip()[:400],
    )
    resp = templates.TemplateResponse(
        request,
        "plans/tab_cozinha_cultura.html",
        build_cozinha_context(
            week_start=week_start_date,
            meal_kind=filter_meal_kind,
            media_kind=filter_media_kind,
            media_status=filter_media_status,
        ),
    )
    resp.headers["HX-Trigger"] = make_toast_header("Adicionado à Estante a Dois.")
    return resp


@router.post("/planos/estante/{item_id}", response_class=HTMLResponse)
def update_media_route(
    request: Request,
    item_id: int,
    title: str = Form(""),
    kind: str = Form("Filme"),
    suggested_by: str = Form("couple"),
    status: str = Form("want"),
    rating_note: str = Form(""),
    week_start_date: str = Form(""),
    filter_meal_kind: str = Form(""),
    filter_media_kind: str = Form(""),
    filter_media_status: str = Form(""),
) -> HTMLResponse:
    clean_title = title.strip()[:120]
    if not clean_title:
        return templates.TemplateResponse(
            request,
            "plans/tab_cozinha_cultura.html",
            build_cozinha_context(
                week_start=week_start_date,
                meal_kind=filter_meal_kind,
                media_kind=filter_media_kind,
                media_status=filter_media_status,
                error_message="O título não pode ficar vazio.",
            ),
            status_code=422,
        )
    c_sugg = suggested_by if suggested_by in _VALID_OWNERS else "couple"
    c_status = status if status in _VALID_MEDIA_STATUSES else "want"
    update_media_item(
        item_id,
        kind=kind.strip()[:40] or "Outro",
        title=clean_title,
        suggested_by=c_sugg,
        status=c_status,
        rating_note=rating_note.strip()[:400],
    )
    resp = templates.TemplateResponse(
        request,
        "plans/tab_cozinha_cultura.html",
        build_cozinha_context(
            week_start=week_start_date,
            meal_kind=filter_meal_kind,
            media_kind=filter_media_kind,
            media_status=filter_media_status,
        ),
    )
    resp.headers["HX-Trigger"] = make_toast_header("Item atualizado.")
    return resp


@router.post("/planos/estante/{item_id}/status", response_class=HTMLResponse)
def status_media_route(
    request: Request,
    item_id: int,
    status: str = Form("want"),
    week_start_date: str = Form(""),
    filter_meal_kind: str = Form(""),
    filter_media_kind: str = Form(""),
    filter_media_status: str = Form(""),
) -> HTMLResponse:
    c_status = status if status in _VALID_MEDIA_STATUSES else "want"
    set_media_status(item_id, c_status)
    return templates.TemplateResponse(
        request,
        "plans/tab_cozinha_cultura.html",
        build_cozinha_context(
            week_start=week_start_date,
            meal_kind=filter_meal_kind,
            media_kind=filter_media_kind,
            media_status=filter_media_status,
        ),
    )


@router.delete("/planos/estante/{item_id}", response_class=HTMLResponse)
def delete_media_route(
    request: Request,
    item_id: int,
    week_start_date: str = Query(default=""),
    filter_meal_kind: str = Query(default=""),
    filter_media_kind: str = Query(default=""),
    filter_media_status: str = Query(default=""),
) -> HTMLResponse:
    delete_media_item(item_id)
    resp = templates.TemplateResponse(
        request,
        "plans/tab_cozinha_cultura.html",
        build_cozinha_context(
            week_start=week_start_date,
            meal_kind=filter_meal_kind,
            media_kind=filter_media_kind,
            media_status=filter_media_status,
        ),
    )
    resp.headers["HX-Trigger"] = make_toast_header("Item removido da Estante.", level="info")
    return resp
