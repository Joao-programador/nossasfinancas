from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse

from repositories.agenda import (
    create_agreement,
    create_event,
    create_gift_shopping_item,
    create_important_date,
    create_milestone,
    create_reminder,
    delete_agreement,
    delete_event,
    delete_important_date,
    delete_milestone,
    delete_reminder,
    fetch_agreement,
    fetch_event,
    fetch_important_date,
    fetch_milestone,
    fetch_reminder,
    toggle_agreement_done,
    toggle_reminder_done,
    toggle_reminder_pin,
    update_important_date,
    update_reminder,
)
from repositories.connection import db_session
from routers.web import build_shell_context, templates
from services.agenda import (
    AGREEMENT_KIND_MAP,
    EVENT_CATEGORY_MAP,
    IMPORTANT_DATE_KIND_MAP,
    MILESTONE_KIND_MAP,
    VALID_AGENDA_TABS,
    VALID_OWNERS,
    VALID_REMINDER_FILTERS,
    build_agenda_page_context,
    build_calendar_month_context,
    build_datas_context,
    build_day_panel_context,
    build_lembretes_context,
    build_sunday_checkin_context,
    parse_date_mmdd,
    parse_flag,
    valid_iso_date,
    valid_time_str,
)
from services.alerts import count_active_alerts
from services.formatting import current_month_str, parse_amount_allow_zero, valid_month
from services.undo import make_toast_header

router = APIRouter()


def _parse_optional_year(raw: str | None) -> tuple[int | None, bool]:
    s = (raw or "").strip()
    if not s:
        return None, True
    if not s.isdigit():
        return None, False
    val = int(s)
    if 1900 <= val <= 2100:
        return val, True
    return None, False


def _merge_toast_and_alerts(
    message: str,
    month: str,
    *,
    level: str = "ok",
    close_modal: bool = False,
) -> str:
    import json

    clean_level = level if level in ("ok", "info", "warn", "error") else "ok"
    payload: dict = {
        "showToast": {
            "message": str(message or ""),
            "undo_id": None,
            "level": clean_level,
        },
        "alertsUpdated": {"count": count_active_alerts(month)},
    }
    if close_modal:
        payload["closeModal"] = True
    return json.dumps(payload, ensure_ascii=True)


@router.get("/agenda", response_class=HTMLResponse)
def agenda_page(
    request: Request,
    tab: str = Query(default="calendario"),
    month: str | None = Query(default=None),
    day: int | None = Query(default=None),
    layer_fin: str = Query(default="1"),
    layer_ev: str = Query(default="1"),
    layer_dt: str = Query(default="1"),
    layer_house: str = Query(default="1"),
    kind: str = Query(default="all"),
    rem_filter: str = Query(default="active"),
) -> HTMLResponse:
    clean_tab = tab if tab in VALID_AGENDA_TABS else "calendario"
    target_month = valid_month(month)
    lf = parse_flag(layer_fin, True)
    le = parse_flag(layer_ev, True)
    ld = parse_flag(layer_dt, True)
    lh = parse_flag(layer_house, True)

    ctx = build_shell_context("agenda", month=target_month)
    ctx.update(
        build_agenda_page_context(
            tab=clean_tab,
            month=target_month,
            day=day,
            layer_fin=lf,
            layer_ev=le,
            layer_dt=ld,
            layer_house=lh,
            kind_filter=kind,
            rem_filter=rem_filter,
        )
    )
    if request.headers.get("hx-request") == "true" and request.headers.get("hx-target") == "agenda-tab-panel":
        tpl = f"agenda/tab_{clean_tab}.html"
        return templates.TemplateResponse(request, tpl, ctx)
    return templates.TemplateResponse(request, "agenda/page.html", ctx)


@router.get("/agenda/day-panel", response_class=HTMLResponse)
def agenda_day_panel(
    request: Request,
    month: str = Query(...),
    day: int = Query(...),
    layer_fin: str = Query(default="1"),
    layer_ev: str = Query(default="1"),
    layer_dt: str = Query(default="1"),
    layer_house: str = Query(default="1"),
) -> HTMLResponse:
    ctx = build_day_panel_context(
        valid_month(month),
        day,
        layer_fin=parse_flag(layer_fin, True),
        layer_ev=parse_flag(layer_ev, True),
        layer_dt=parse_flag(layer_dt, True),
        layer_house=parse_flag(layer_house, True),
    )
    return templates.TemplateResponse(
        request,
        "agenda/tab_calendario.html",
        {**ctx, "render_day_panel_only": True},
    )


# =========================================================
# COMPROMISSOS (agenda_events)
# =========================================================


@router.post("/agenda/eventos", response_class=HTMLResponse)
def create_event_route(
    request: Request,
    title: str = Form(""),
    event_date: str = Form(""),
    event_time: str = Form(""),
    owner: str = Form("couple"),
    category: str = Form("personal"),
    location: str = Form(""),
    notes: str = Form(""),
    view_month: str = Form(""),
    layer_fin: str = Form("1"),
    layer_ev: str = Form("1"),
    layer_dt: str = Form("1"),
    layer_house: str = Form("1"),
) -> HTMLResponse:
    clean_title = title.strip()[:120]
    parsed_date = valid_iso_date(event_date)
    clean_time = valid_time_str(event_time)
    clean_owner = owner if owner in VALID_OWNERS else "couple"
    clean_cat = category if category in EVENT_CATEGORY_MAP else "personal"
    clean_loc = location.strip()[:120]
    clean_notes = notes.strip()[:300]
    target_month = valid_month(view_month or (parsed_date[:7] if parsed_date else None))
    lf = parse_flag(layer_fin, True)
    le = parse_flag(layer_ev, True)
    ld = parse_flag(layer_dt, True)
    lh = parse_flag(layer_house, True)

    errors: dict[str, str] = {}
    if not clean_title:
        errors["title"] = "Informe o nome do compromisso."
    if not parsed_date:
        errors["event_date"] = "Data inválida. Use AAAA-MM-DD."
    if event_time.strip() and not clean_time:
        errors["event_time"] = "Horário inválido. Use HH:MM."

    sel_day = int(parsed_date[8:10]) if parsed_date else 1
    if errors:
        ctx = build_calendar_month_context(
            target_month,
            selected_day=sel_day,
            layer_fin=lf,
            layer_ev=le,
            layer_dt=ld,
            layer_house=lh,
        )
        ctx["event_errors"] = errors
        ctx["event_form"] = {
            "title": title,
            "event_date": event_date,
            "event_time": event_time,
            "owner": clean_owner,
            "category": clean_cat,
            "location": location,
            "notes": notes,
        }
        return templates.TemplateResponse(request, "agenda/tab_calendario.html", ctx, status_code=422)

    create_event(
        title=clean_title,
        event_date=parsed_date,
        event_time=clean_time,
        owner=clean_owner,
        category=clean_cat,
        location=clean_loc,
        notes=clean_notes,
    )
    event_month = parsed_date[:7]
    ctx = build_calendar_month_context(
        event_month,
        selected_day=int(parsed_date[8:10]),
        layer_fin=lf,
        layer_ev=le,
        layer_dt=ld,
        layer_house=lh,
    )
    resp = templates.TemplateResponse(request, "agenda/tab_calendario.html", ctx)
    resp.headers["HX-Trigger"] = _merge_toast_and_alerts("Compromisso salvo na agenda.", event_month)
    return resp


@router.delete("/agenda/eventos/{event_id}", response_class=HTMLResponse)
def delete_event_route(
    request: Request,
    event_id: int,
    month: str = Query(default=""),
    day: int = Query(default=1),
    layer_fin: str = Query(default="1"),
    layer_ev: str = Query(default="1"),
    layer_dt: str = Query(default="1"),
    layer_house: str = Query(default="1"),
) -> HTMLResponse:
    with db_session() as conn:
        existing = fetch_event(conn, event_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Compromisso não encontrado.")
    delete_event(event_id)
    target_month = valid_month(month or str(existing.get("event_date") or "")[:7])
    ctx = build_calendar_month_context(
        target_month,
        selected_day=day,
        layer_fin=parse_flag(layer_fin, True),
        layer_ev=parse_flag(layer_ev, True),
        layer_dt=parse_flag(layer_dt, True),
        layer_house=parse_flag(layer_house, True),
    )
    resp = templates.TemplateResponse(request, "agenda/tab_calendario.html", ctx)
    resp.headers["HX-Trigger"] = _merge_toast_and_alerts("Compromisso removido.", target_month, level="info")
    return resp


# =========================================================
# DATAS IMPORTANTES & DOCUMENTOS (important_dates)
# =========================================================


@router.post("/agenda/datas", response_class=HTMLResponse)
def create_important_date_route(
    request: Request,
    title: str = Form(""),
    date_input: str = Form(""),
    date_mmdd: str = Form(""),
    origin_year: str = Form(""),
    kind: str = Form("birthday"),
    owner: str = Form("couple"),
    remind_days_before: str = Form("15"),
    is_annual: str = Form("1"),
    exact_year: str = Form(""),
    gift_budget: str = Form(""),
    notes: str = Form(""),
    kind_filter: str = Form("all"),
    month: str = Form(""),
) -> HTMLResponse:
    clean_title = title.strip()[:120]
    raw_date = date_input.strip() or date_mmdd.strip()
    mmdd, parsed_year = parse_date_mmdd(raw_date)
    clean_kind = kind if kind in IMPORTANT_DATE_KIND_MAP else "other"
    clean_owner = owner if owner in VALID_OWNERS else "couple"
    annual_flag = parse_flag(is_annual, True)

    orig_y, orig_ok = _parse_optional_year(origin_year)
    exact_y, exact_ok = _parse_optional_year(exact_year)
    if parsed_year is not None:
        if annual_flag and orig_y is None:
            orig_y = parsed_year
        elif not annual_flag and exact_y is None:
            exact_y = parsed_year

    try:
        remind_int = int((remind_days_before or "15").strip())
    except ValueError:
        remind_int = -1

    gift_val: float | None = None
    gift_ok = True
    if gift_budget.strip():
        parsed_gift = parse_amount_allow_zero(gift_budget)
        if parsed_gift is None:
            gift_ok = False
        else:
            gift_val = parsed_gift if parsed_gift > 0 else None

    errors: dict[str, str] = {}
    if not clean_title:
        errors["title"] = "Informe o título da data."
    if not mmdd:
        errors["date_input"] = "Data inválida. Use DD/MM, MM-DD ou AAAA-MM-DD."
    if not orig_ok:
        errors["origin_year"] = "Ano de origem inválido (1900 a 2100)."
    if not exact_ok:
        errors["exact_year"] = "Ano exato inválido (1900 a 2100)."
    if not (0 <= remind_int <= 180):
        errors["remind_days_before"] = "Antecedência deve ser entre 0 e 180 dias."
    if not gift_ok:
        errors["gift_budget"] = "Orçamento de presente inválido."

    target_month = valid_month(month)
    if errors:
        ctx = build_datas_context(
            target_month,
            kind_filter=kind_filter,
            errors=errors,
            form={
                "title": title,
                "date_input": raw_date,
                "origin_year": origin_year,
                "kind": clean_kind,
                "owner": clean_owner,
                "remind_days_before": remind_days_before,
                "is_annual": "1" if annual_flag else "0",
                "exact_year": exact_year,
                "gift_budget": gift_budget,
                "notes": notes,
            },
        )
        return templates.TemplateResponse(request, "agenda/tab_datas.html", ctx, status_code=422)

    create_important_date(
        title=clean_title,
        date_mmdd=mmdd,
        origin_year=orig_y,
        kind=clean_kind,
        owner=clean_owner,
        remind_days_before=remind_int,
        is_annual=annual_flag,
        exact_year=None if annual_flag else exact_y,
        gift_budget=gift_val,
        notes=notes.strip()[:300],
    )
    ctx = build_datas_context(target_month, kind_filter=kind_filter)
    resp = templates.TemplateResponse(request, "agenda/tab_datas.html", ctx)
    resp.headers["HX-Trigger"] = _merge_toast_and_alerts("Data importante adicionada.", target_month)
    return resp


@router.post("/agenda/datas/{date_id}", response_class=HTMLResponse)
def update_important_date_route(
    request: Request,
    date_id: int,
    title: str = Form(""),
    date_input: str = Form(""),
    date_mmdd: str = Form(""),
    origin_year: str = Form(""),
    kind: str = Form("birthday"),
    owner: str = Form("couple"),
    remind_days_before: str = Form("15"),
    is_annual: str = Form("1"),
    exact_year: str = Form(""),
    gift_budget: str = Form(""),
    notes: str = Form(""),
    kind_filter: str = Form("all"),
    month: str = Form(""),
) -> HTMLResponse:
    with db_session() as conn:
        existing = fetch_important_date(conn, date_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Data não encontrada.")

    clean_title = title.strip()[:120]
    raw_date = date_input.strip() or date_mmdd.strip() or str(existing.get("date_mmdd") or "")
    mmdd, parsed_year = parse_date_mmdd(raw_date)
    clean_kind = kind if kind in IMPORTANT_DATE_KIND_MAP else "other"
    clean_owner = owner if owner in VALID_OWNERS else "couple"
    annual_flag = parse_flag(is_annual, True)

    orig_y, orig_ok = _parse_optional_year(origin_year)
    exact_y, exact_ok = _parse_optional_year(exact_year)
    if parsed_year is not None:
        if annual_flag and orig_y is None:
            orig_y = parsed_year
        elif not annual_flag and exact_y is None:
            exact_y = parsed_year

    try:
        remind_int = int((remind_days_before or "15").strip())
    except ValueError:
        remind_int = -1

    gift_val: float | None = None
    gift_ok = True
    if gift_budget.strip():
        parsed_gift = parse_amount_allow_zero(gift_budget)
        if parsed_gift is None:
            gift_ok = False
        else:
            gift_val = parsed_gift if parsed_gift > 0 else None

    target_month = valid_month(month)
    if not clean_title or not mmdd or not orig_ok or not exact_ok or not (0 <= remind_int <= 180) or not gift_ok:
        ctx = build_datas_context(
            target_month,
            kind_filter=kind_filter,
            errors={"edit": "Verifique os campos da data editada (título, formato DD/MM ou MM-DD, anos e valores)."},
        )
        return templates.TemplateResponse(request, "agenda/tab_datas.html", ctx, status_code=422)

    update_important_date(
        date_id,
        title=clean_title,
        date_mmdd=mmdd,
        origin_year=orig_y,
        kind=clean_kind,
        owner=clean_owner,
        remind_days_before=remind_int,
        is_annual=annual_flag,
        exact_year=None if annual_flag else exact_y,
        gift_budget=gift_val,
        notes=notes.strip()[:300],
    )
    ctx = build_datas_context(target_month, kind_filter=kind_filter)
    resp = templates.TemplateResponse(request, "agenda/tab_datas.html", ctx)
    resp.headers["HX-Trigger"] = _merge_toast_and_alerts("Data atualizada.", target_month)
    return resp


@router.delete("/agenda/datas/{date_id}", response_class=HTMLResponse)
def delete_important_date_route(
    request: Request,
    date_id: int,
    kind_filter: str = Query(default="all"),
    month: str = Query(default=""),
) -> HTMLResponse:
    with db_session() as conn:
        existing = fetch_important_date(conn, date_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Data não encontrada.")
    delete_important_date(date_id)
    target_month = valid_month(month)
    ctx = build_datas_context(target_month, kind_filter=kind_filter)
    resp = templates.TemplateResponse(request, "agenda/tab_datas.html", ctx)
    resp.headers["HX-Trigger"] = _merge_toast_and_alerts("Data removida.", target_month, level="info")
    return resp


@router.post("/agenda/datas/{date_id}/to-gift", response_class=HTMLResponse)
def date_to_gift_route(
    request: Request,
    date_id: int,
    kind_filter: str = Form("all"),
    month: str = Form(""),
) -> HTMLResponse:
    target_month = valid_month(month)
    with db_session() as conn:
        item = fetch_important_date(conn, date_id)
        if not item:
            raise HTTPException(status_code=404, detail="Data não encontrada.")
        gift_title = f"Presente: {item['title']}"[:120]
        note_parts = []
        if item.get("date_mmdd"):
            parts = str(item["date_mmdd"]).split("-")
            if len(parts) == 2:
                note_parts.append(f"Data: {parts[1]}/{parts[0]}")
        if item.get("notes"):
            note_parts.append(str(item["notes"]).strip())
        _, created = create_gift_shopping_item(
            conn,
            title=gift_title,
            linked_date_id=date_id,
            estimated_price=item.get("gift_budget"),
            owner=str(item.get("owner") or "couple"),
            notes=" · ".join(note_parts)[:240],
        )

    if created:
        msg = f'"{gift_title}" enviado para Presentes em Compras.'
        notice = {
            "text": msg,
            "link_url": "/compras?tab=precisamos",
            "link_label": "Abrir Precisamos Comprar",
        }
    else:
        msg = f'Já existe um presente pendente vinculado a "{item["title"]}".'
        notice = {
            "text": msg,
            "link_url": "/compras?tab=precisamos",
            "link_label": "Ver na lista de Compras",
        }

    ctx = build_datas_context(target_month, kind_filter=kind_filter, gift_notice=notice)
    resp = templates.TemplateResponse(request, "agenda/tab_datas.html", ctx)
    resp.headers["HX-Trigger"] = make_toast_header(msg, level="ok" if created else "info")
    return resp


# =========================================================
# LEMBRETES (couple_reminders)
# =========================================================


@router.post("/agenda/lembretes", response_class=HTMLResponse)
def create_reminder_route(
    request: Request,
    text: str = Form(""),
    owner: str = Form("couple"),
    due_date: str = Form(""),
    priority: str = Form("normal"),
    is_pinned: str = Form("0"),
    rem_filter: str = Form("active"),
    month: str = Form(""),
    from_checkin: str = Form("0"),
) -> HTMLResponse:
    clean_text = text.strip()[:200]
    clean_owner = owner if owner in VALID_OWNERS else "couple"
    clean_priority = priority if priority in ("normal", "high") else "normal"
    pin_flag = parse_flag(is_pinned, False)
    parsed_due: str | None = None
    if due_date.strip():
        parsed_due = valid_iso_date(due_date)
    target_month = valid_month(month)

    if from_checkin == "1":
        if not clean_text:
            ctx = build_sunday_checkin_context()
            ctx["error"] = "Escreva um foco ou lembrete para a semana."
            ctx["focus_text"] = text
            ctx["focus_owner"] = clean_owner
            resp = templates.TemplateResponse(
                request, "agenda/sunday_checkin_modal.html", ctx, status_code=422
            )
            resp.headers["HX-Retarget"] = "#dialog-content"
            resp.headers["HX-Reswap"] = "innerHTML"
            return resp
        create_reminder(
            text=clean_text,
            owner=clean_owner,
            due_date=parsed_due or date.today().isoformat(),
            is_pinned=True,
            priority=clean_priority,
        )
        resp = HTMLResponse("", status_code=200)
        resp.headers["HX-Trigger"] = make_toast_header(
            "Foco da semana fixado na Geladeira de Hoje!", close_modal=True
        )
        return resp

    errors: dict[str, str] = {}
    if not clean_text:
        errors["text"] = "Escreva o lembrete."
    if due_date.strip() and not parsed_due:
        errors["due_date"] = "Data inválida."
    if errors:
        ctx = build_lembretes_context(
            target_month,
            rem_filter=rem_filter,
            rem_errors=errors,
            rem_form={"text": text, "owner": clean_owner, "due_date": due_date, "priority": clean_priority, "is_pinned": "1" if pin_flag else "0"},
        )
        return templates.TemplateResponse(request, "agenda/tab_lembretes.html", ctx, status_code=422)

    create_reminder(
        text=clean_text,
        owner=clean_owner,
        due_date=parsed_due,
        is_pinned=pin_flag,
        priority=clean_priority,
    )
    ctx = build_lembretes_context(target_month, rem_filter=rem_filter)
    resp = templates.TemplateResponse(request, "agenda/tab_lembretes.html", ctx)
    resp.headers["HX-Trigger"] = make_toast_header(
        "Lembrete fixado em Hoje!" if pin_flag else "Lembrete criado.", level="ok"
    )
    return resp


@router.post("/agenda/lembretes/{reminder_id}", response_class=HTMLResponse)
def update_reminder_route(
    request: Request,
    reminder_id: int,
    text: str = Form(""),
    owner: str = Form("couple"),
    due_date: str = Form(""),
    priority: str = Form("normal"),
    rem_filter: str = Form("active"),
    month: str = Form(""),
) -> HTMLResponse:
    with db_session() as conn:
        existing = fetch_reminder(conn, reminder_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Lembrete não encontrado.")
    clean_text = text.strip()[:200]
    if not clean_text:
        ctx = build_lembretes_context(
            valid_month(month),
            rem_filter=rem_filter,
            rem_errors={"edit": "O texto do lembrete não pode ficar vazio."},
        )
        return templates.TemplateResponse(request, "agenda/tab_lembretes.html", ctx, status_code=422)
    clean_owner = owner if owner in VALID_OWNERS else "couple"
    clean_priority = priority if priority in ("normal", "high") else "normal"
    parsed_due = valid_iso_date(due_date) if due_date.strip() else None
    update_reminder(
        reminder_id,
        text=clean_text,
        owner=clean_owner,
        due_date=parsed_due,
        priority=clean_priority,
    )
    ctx = build_lembretes_context(valid_month(month), rem_filter=rem_filter)
    resp = templates.TemplateResponse(request, "agenda/tab_lembretes.html", ctx)
    resp.headers["HX-Trigger"] = make_toast_header("Lembrete atualizado.")
    return resp


@router.post("/agenda/lembretes/{reminder_id}/toggle", response_class=HTMLResponse)
def toggle_reminder_route(
    request: Request,
    reminder_id: int,
    rem_filter: str = Form("active"),
    month: str = Form(""),
) -> HTMLResponse:
    res = toggle_reminder_done(reminder_id)
    if res is None:
        raise HTTPException(status_code=404, detail="Lembrete não encontrado.")
    ctx = build_lembretes_context(valid_month(month), rem_filter=rem_filter)
    return templates.TemplateResponse(request, "agenda/tab_lembretes.html", ctx)


@router.post("/agenda/lembretes/{reminder_id}/pin", response_class=HTMLResponse)
def pin_reminder_route(
    request: Request,
    reminder_id: int,
    rem_filter: str = Form("active"),
    month: str = Form(""),
) -> HTMLResponse:
    res = toggle_reminder_pin(reminder_id)
    if res is None:
        raise HTTPException(status_code=404, detail="Lembrete não encontrado.")
    ctx = build_lembretes_context(valid_month(month), rem_filter=rem_filter)
    resp = templates.TemplateResponse(request, "agenda/tab_lembretes.html", ctx)
    msg = "Fixado na Geladeira de Hoje." if res else "Desfixado da Geladeira."
    resp.headers["HX-Trigger"] = make_toast_header(msg, level="info")
    return resp


@router.delete("/agenda/lembretes/{reminder_id}", response_class=HTMLResponse)
def delete_reminder_route(
    request: Request,
    reminder_id: int,
    rem_filter: str = Query(default="active"),
    month: str = Query(default=""),
) -> HTMLResponse:
    with db_session() as conn:
        existing = fetch_reminder(conn, reminder_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Lembrete não encontrado.")
    delete_reminder(reminder_id)
    ctx = build_lembretes_context(valid_month(month), rem_filter=rem_filter)
    resp = templates.TemplateResponse(request, "agenda/tab_lembretes.html", ctx)
    resp.headers["HX-Trigger"] = make_toast_header("Lembrete excluído.", level="info")
    return resp


# =========================================================
# COMBINADOS, SONHOS & MARCOS (couple_agreements / couple_milestones)
# =========================================================


@router.post("/agenda/combinados", response_class=HTMLResponse)
def create_agreement_route(
    request: Request,
    kind: str = Form("agreement"),
    title: str = Form(""),
    details: str = Form(""),
    target_year: str = Form(""),
    rem_filter: str = Form("active"),
    month: str = Form(""),
) -> HTMLResponse:
    clean_kind = kind if kind in AGREEMENT_KIND_MAP else "agreement"
    clean_title = title.strip()[:140]
    ty_val, ty_ok = _parse_optional_year(target_year)
    target_month = valid_month(month)

    errors: dict[str, str] = {}
    if not clean_title:
        errors["title"] = "Escreva o título do combinado ou sonho."
    if not ty_ok:
        errors["target_year"] = "Ano inválido (1900 a 2100)."
    if errors:
        ctx = build_lembretes_context(
            target_month,
            rem_filter=rem_filter,
            agr_errors=errors,
            agr_form={"kind": clean_kind, "title": title, "details": details, "target_year": target_year},
        )
        return templates.TemplateResponse(request, "agenda/tab_lembretes.html", ctx, status_code=422)

    create_agreement(
        kind=clean_kind,
        title=clean_title,
        details=details.strip()[:300],
        target_year=ty_val,
    )
    ctx = build_lembretes_context(target_month, rem_filter=rem_filter)
    resp = templates.TemplateResponse(request, "agenda/tab_lembretes.html", ctx)
    resp.headers["HX-Trigger"] = make_toast_header("Adicionado ao caderno do casal.")
    return resp


@router.post("/agenda/combinados/{agreement_id}/toggle", response_class=HTMLResponse)
def toggle_agreement_route(
    request: Request,
    agreement_id: int,
    create_milestone_flag: str = Form("0"),
    rem_filter: str = Form("active"),
    month: str = Form(""),
) -> HTMLResponse:
    is_now_done, item = toggle_agreement_done(agreement_id)
    if is_now_done is None or not item:
        raise HTTPException(status_code=404, detail="Combinado não encontrado.")

    target_month = valid_month(month)
    toast_msg = "Atualizado."
    if is_now_done and parse_flag(create_milestone_flag, False) and item.get("kind") in ("year_dream", "bucket_list"):
        create_milestone(
            month=current_month_str(),
            title=str(item["title"])[:140],
            description=str(item.get("details") or f"Realizado: {AGREEMENT_KIND_MAP.get(item['kind'], '')}")[:300],
            kind="life_event",
        )
        toast_msg = "Concluído e registrado como marco do casal!"
    elif is_now_done:
        toast_msg = "Marcado como concluído!"

    ctx = build_lembretes_context(target_month, rem_filter=rem_filter)
    resp = templates.TemplateResponse(request, "agenda/tab_lembretes.html", ctx)
    resp.headers["HX-Trigger"] = make_toast_header(toast_msg)
    return resp


@router.delete("/agenda/combinados/{agreement_id}", response_class=HTMLResponse)
def delete_agreement_route(
    request: Request,
    agreement_id: int,
    rem_filter: str = Query(default="active"),
    month: str = Query(default=""),
) -> HTMLResponse:
    with db_session() as conn:
        existing = fetch_agreement(conn, agreement_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Combinado não encontrado.")
    delete_agreement(agreement_id)
    ctx = build_lembretes_context(valid_month(month), rem_filter=rem_filter)
    resp = templates.TemplateResponse(request, "agenda/tab_lembretes.html", ctx)
    resp.headers["HX-Trigger"] = make_toast_header("Item removido.", level="info")
    return resp


@router.post("/agenda/marcos", response_class=HTMLResponse)
def create_milestone_route(
    request: Request,
    title: str = Form(""),
    milestone_month: str = Form(""),
    kind: str = Form("manual"),
    description: str = Form(""),
    rem_filter: str = Form("active"),
    month: str = Form(""),
) -> HTMLResponse:
    clean_title = title.strip()[:140]
    clean_month = valid_month(milestone_month or month)
    clean_kind = kind if kind in MILESTONE_KIND_MAP else "manual"
    target_month = valid_month(month)

    if not clean_title:
        ctx = build_lembretes_context(
            target_month,
            rem_filter=rem_filter,
            ms_errors={"title": "Informe o título do marco."},
            ms_form={"title": title, "milestone_month": milestone_month, "kind": clean_kind, "description": description},
        )
        return templates.TemplateResponse(request, "agenda/tab_lembretes.html", ctx, status_code=422)

    create_milestone(
        month=clean_month,
        title=clean_title,
        description=description.strip()[:300],
        kind=clean_kind,
    )
    ctx = build_lembretes_context(target_month, rem_filter=rem_filter)
    resp = templates.TemplateResponse(request, "agenda/tab_lembretes.html", ctx)
    resp.headers["HX-Trigger"] = make_toast_header("Marco registrado na linha do tempo.")
    return resp


@router.delete("/agenda/marcos/{milestone_id}", response_class=HTMLResponse)
def delete_milestone_route(
    request: Request,
    milestone_id: int,
    rem_filter: str = Query(default="active"),
    month: str = Query(default=""),
) -> HTMLResponse:
    with db_session() as conn:
        existing = fetch_milestone(conn, milestone_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Marco não encontrado.")
    delete_milestone(milestone_id)
    ctx = build_lembretes_context(valid_month(month), rem_filter=rem_filter)
    resp = templates.TemplateResponse(request, "agenda/tab_lembretes.html", ctx)
    resp.headers["HX-Trigger"] = make_toast_header("Marco removido.", level="info")
    return resp


# =========================================================
# MODAL CHECK-IN DE DOMINGO
# =========================================================


@router.get("/modal/sunday-checkin", response_class=HTMLResponse)
def modal_sunday_checkin(request: Request) -> HTMLResponse:
    ctx = build_sunday_checkin_context()
    return templates.TemplateResponse(request, "agenda/sunday_checkin_modal.html", ctx)
