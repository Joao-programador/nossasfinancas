from __future__ import annotations

import sqlite3
import uuid
from datetime import date
from typing import Any
from urllib.parse import urlencode

from fastapi import APIRouter, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from repositories.connection import db_session
from repositories.house import (
    create_home_asset,
    create_home_vault_item,
    create_house_checklist,
    create_house_repair,
    create_house_task,
    create_service_provider,
    delete_home_asset,
    delete_home_vault_item,
    delete_house_checklist,
    delete_house_repair,
    delete_house_task,
    delete_service_provider,
    get_home_asset,
    get_home_vault_item,
    get_house_checklist,
    get_house_repair,
    get_house_task,
    get_maintenance_plan,
    get_service_provider,
    mark_house_task_done,
    mark_maintenance_plan_done,
    reactivate_house_task,
    update_home_asset,
    update_home_vault_item,
    update_house_checklist_items,
    update_house_repair,
    update_house_repair_status,
    update_house_task,
    update_service_provider,
    create_maintenance_plan,
    update_maintenance_plan,
    delete_maintenance_plan,
)
from routers.web import build_shell_context, templates
from services.formatting import parse_brl_amount
from services.house import (
    ASSIGN_MODE_KEYS,
    FREQUENCY_LABELS,
    PROVIDER_RATING_MAP,
    REPAIR_STATUS_MAP,
    URGENCY_MAP,
    VALID_SUBTABS,
    VAULT_SECTION_LABELS,
    add_months,
    build_cofre_context,
    build_repairs_context,
    build_tasks_context,
    compute_next_task_completion,
    parse_checklist_items,
    parse_iso_date,
)
from services.undo import make_toast_header

router = APIRouter()


def _valid_subtab(raw: str | None) -> str:
    val = (raw or "tarefas").strip().lower()
    return val if val in VALID_SUBTABS else "tarefas"


def _parse_optional_amount(raw: str | None) -> tuple[float | None, bool]:
    text = (raw or "").strip()
    if not text:
        return None, True
    dec = parse_brl_amount(text, allow_zero=True)
    if dec is None:
        return None, False
    return float(dec), True


def _parse_optional_int(raw: str | None) -> int | None:
    text = (raw or "").strip()
    if not text:
        return None
    try:
        return int(text)
    except ValueError:
        return None


def _build_house_context(
    active_subtab: str,
    *,
    status_filter: str = "",
    room_filter: str = "",
    provider_q: str = "",
    vault_section: str = "",
    error_msg: str = "",
) -> dict[str, Any]:
    tab = _valid_subtab(active_subtab)
    ctx = build_shell_context("casa", show_month_nav=False)
    ctx["active_subtab"] = tab
    ctx["error_msg"] = error_msg
    with db_session() as conn:
        if tab == "tarefas":
            ctx.update(
                build_tasks_context(conn, ctx["settings"], ctx["labels"], ctx["custom_lists"])
            )
        elif tab == "consertos":
            ctx.update(
                build_repairs_context(
                    conn,
                    ctx["settings"],
                    ctx["labels"],
                    ctx["custom_lists"],
                    status_filter=status_filter,
                    room_filter=room_filter,
                )
            )
        else:
            ctx.update(
                build_cofre_context(
                    conn,
                    ctx["settings"],
                    ctx["labels"],
                    ctx["custom_lists"],
                    ctx["enabled_modules"],
                    provider_q=provider_q,
                    vault_section=vault_section,
                )
            )
    return ctx


def _tab_template(tab: str) -> str:
    if tab == "consertos":
        return "house/tab_consertos.html"
    if tab == "cofre":
        return "house/tab_cofre.html"
    return "house/tab_tarefas.html"


def _render_tab_response(
    request: Request,
    tab: str,
    *,
    status_code: int = 200,
    toast_msg: str = "",
    toast_level: str = "ok",
    error_msg: str = "",
    status_filter: str = "",
    room_filter: str = "",
    provider_q: str = "",
    vault_section: str = "",
    push_url: bool = False,
) -> HTMLResponse:
    ctx = _build_house_context(
        tab,
        status_filter=status_filter,
        room_filter=room_filter,
        provider_q=provider_q,
        vault_section=vault_section,
        error_msg=error_msg,
    )
    is_htmx = request.headers.get("hx-request") == "true"
    tpl = _tab_template(tab) if is_htmx else "house/page.html"
    resp = templates.TemplateResponse(request, tpl, ctx, status_code=status_code)
    if is_htmx and toast_msg:
        resp.headers["HX-Trigger"] = make_toast_header(toast_msg, level=toast_level)
    if is_htmx and push_url:
        params: dict[str, str] = {"tab": tab}
        if tab == "consertos":
            if status_filter:
                params["status"] = status_filter
            if room_filter:
                params["room"] = room_filter
        elif tab == "cofre":
            if provider_q:
                params["q"] = provider_q
            if vault_section:
                params["section"] = vault_section
        resp.headers["HX-Push-Url"] = "/casa?" + urlencode(params)
    return resp


def _redirect_or_tab(
    request: Request,
    tab: str,
    *,
    toast_msg: str = "",
    toast_level: str = "ok",
    status_filter: str = "",
    room_filter: str = "",
    provider_q: str = "",
    vault_section: str = "",
):
    if request.headers.get("hx-request") == "true":
        return _render_tab_response(
            request,
            tab,
            toast_msg=toast_msg,
            toast_level=toast_level,
            status_filter=status_filter,
            room_filter=room_filter,
            provider_q=provider_q,
            vault_section=vault_section,
        )
    params: dict[str, str] = {"tab": tab}
    if status_filter:
        params["status"] = status_filter
    if room_filter:
        params["room"] = room_filter
    if provider_q:
        params["q"] = provider_q
    if vault_section:
        params["section"] = vault_section
    return RedirectResponse("/casa?" + urlencode(params), status_code=303)


def _initial_assignee_for_mode(assign_mode: str, fallback: str = "p1") -> str:
    if assign_mode == "p1":
        return "p1"
    if assign_mode == "p2":
        return "p2"
    if assign_mode == "together":
        return "couple"
    return fallback if fallback in ("p1", "p2", "couple") else "p1"


# ---------------------------------------------------------------------------
# Pagina principal /casa
# ---------------------------------------------------------------------------


@router.get("/casa", response_class=HTMLResponse)
def house_page(
    request: Request,
    tab: str = Query(default="tarefas"),
    status: str = Query(default=""),
    room: str = Query(default=""),
    q: str = Query(default=""),
    section: str = Query(default=""),
) -> HTMLResponse:
    clean_tab = _valid_subtab(tab)
    if request.headers.get("hx-request") == "true" and request.headers.get("hx-target") == "house-tab-panel":
        return _render_tab_response(
            request,
            clean_tab,
            status_filter=status,
            room_filter=room,
            provider_q=q,
            vault_section=section,
            push_url=True,
        )
    ctx = _build_house_context(
        clean_tab,
        status_filter=status,
        room_filter=room,
        provider_q=q,
        vault_section=section,
    )
    return templates.TemplateResponse(request, "house/page.html", ctx)


# ---------------------------------------------------------------------------
# 1. Tarefas & Rotina
# ---------------------------------------------------------------------------


@router.post("/casa/tarefas", response_class=HTMLResponse)
def create_task_route(
    request: Request,
    title: str = Form(default=""),
    room: str = Form(default="Geral"),
    frequency: str = Form(default="weekly"),
    assign_mode: str = Form(default="rotate"),
    current_assignee: str = Form(default="p1"),
    effort_minutes: str = Form(default="15"),
    next_due_date: str = Form(default=""),
    notes: str = Form(default=""),
):
    clean_title = title.strip()[:80]
    if not clean_title:
        return _render_tab_response(
            request,
            "tarefas",
            status_code=422,
            error_msg="Informe um nome para a tarefa.",
            toast_msg="Informe um nome para a tarefa.",
            toast_level="error",
        )
    clean_room = room.strip()[:40] or "Geral"
    clean_freq = frequency if frequency in FREQUENCY_LABELS else "weekly"
    clean_mode = assign_mode if assign_mode in ASSIGN_MODE_KEYS else "rotate"
    clean_assignee = _initial_assignee_for_mode(clean_mode, current_assignee)
    try:
        mins = max(1, min(480, int(effort_minutes)))
    except ValueError:
        mins = 15
    due_iso = parse_iso_date(next_due_date).isoformat() if parse_iso_date(next_due_date) else None
    clean_notes = notes.strip()[:300]

    with db_session() as conn:
        create_house_task(
            conn,
            title=clean_title,
            room=clean_room,
            frequency=clean_freq,
            assign_mode=clean_mode,
            current_assignee=clean_assignee,
            effort_minutes=mins,
            next_due_date=due_iso,
            notes=clean_notes,
        )
    return _redirect_or_tab(request, "tarefas", toast_msg=f"Tarefa criada: {clean_title}.")


@router.post("/casa/tarefas/{task_id}", response_class=HTMLResponse)
def update_task_route(
    request: Request,
    task_id: int,
    title: str = Form(default=""),
    room: str = Form(default="Geral"),
    frequency: str = Form(default="weekly"),
    assign_mode: str = Form(default="rotate"),
    current_assignee: str = Form(default="p1"),
    effort_minutes: str = Form(default="15"),
    next_due_date: str = Form(default=""),
    notes: str = Form(default=""),
):
    clean_title = title.strip()[:80]
    if not clean_title:
        return _render_tab_response(
            request,
            "tarefas",
            status_code=422,
            error_msg="O nome da tarefa não pode ficar vazio.",
            toast_msg="O nome da tarefa não pode ficar vazio.",
            toast_level="error",
        )
    with db_session() as conn:
        existing = get_house_task(conn, task_id)
        if not existing:
            raise HTTPException(status_code=404, detail="Tarefa não encontrada.")
        clean_room = room.strip()[:40] or "Geral"
        clean_freq = frequency if frequency in FREQUENCY_LABELS else "weekly"
        clean_mode = assign_mode if assign_mode in ASSIGN_MODE_KEYS else "rotate"
        clean_assignee = _initial_assignee_for_mode(
            clean_mode,
            current_assignee or str(existing.get("current_assignee") or "p1"),
        )
        try:
            mins = max(1, min(480, int(effort_minutes)))
        except ValueError:
            mins = int(existing.get("effort_minutes") or 15)
        due_iso = parse_iso_date(next_due_date).isoformat() if parse_iso_date(next_due_date) else None
        update_house_task(
            conn,
            task_id,
            title=clean_title,
            room=clean_room,
            frequency=clean_freq,
            assign_mode=clean_mode,
            current_assignee=clean_assignee,
            effort_minutes=mins,
            next_due_date=due_iso,
            notes=notes.strip()[:300],
        )
    return _redirect_or_tab(request, "tarefas", toast_msg=f"Tarefa atualizada: {clean_title}.")


@router.post("/casa/tarefas/{task_id}/done", response_class=HTMLResponse)
def complete_task_route(
    request: Request,
    task_id: int,
    done_by: str = Form(default=""),
):
    with db_session() as conn:
        task = get_house_task(conn, task_id)
        if not task:
            raise HTTPException(status_code=404, detail="Tarefa não encontrada.")
        plan = compute_next_task_completion(task, done_by.strip() or None)
        mark_house_task_done(
            conn,
            task_id,
            done_by=plan["done_by"],
            done_date=plan["done_date"],
            effort_minutes=plan["effort_minutes"],
            next_due_date=plan["next_due_date"],
            new_assignee=plan["new_assignee"],
            new_is_active=plan["new_is_active"],
        )
        title = str(task.get("title") or "Tarefa")
    msg = f"Feita: {title}."
    return _redirect_or_tab(request, "tarefas", toast_msg=msg)


@router.post("/casa/tarefas/{task_id}/reactivate", response_class=HTMLResponse)
def reactivate_task_route(request: Request, task_id: int):
    with db_session() as conn:
        task = get_house_task(conn, task_id)
        if not task:
            raise HTTPException(status_code=404, detail="Tarefa não encontrada.")
        reactivate_house_task(conn, task_id, next_due_date=date.today().isoformat())
    return _redirect_or_tab(request, "tarefas", toast_msg="Tarefa reativada.")


@router.delete("/casa/tarefas/{task_id}", response_class=HTMLResponse)
def delete_task_route(request: Request, task_id: int):
    with db_session() as conn:
        task = get_house_task(conn, task_id)
        if not task:
            raise HTTPException(status_code=404, detail="Tarefa não encontrada.")
        delete_house_task(conn, task_id)
    return _redirect_or_tab(request, "tarefas", toast_msg="Tarefa excluída.", toast_level="info")


# ---------------------------------------------------------------------------
# Checklists reutilizaveis
# ---------------------------------------------------------------------------


@router.post("/casa/checklists", response_class=HTMLResponse)
def create_checklist_route(
    request: Request,
    title: str = Form(default=""),
    description: str = Form(default=""),
    initial_items: str = Form(default=""),
):
    clean_title = title.strip()[:60]
    if not clean_title:
        return _render_tab_response(
            request,
            "tarefas",
            status_code=422,
            error_msg="Informe um título para a checklist.",
            toast_msg="Informe um título para a checklist.",
            toast_level="error",
        )
    items: list[dict[str, Any]] = []
    for line in (initial_items or "").replace("\r", "\n").split("\n"):
        txt = line.strip()[:120]
        if txt:
            items.append({"id": uuid.uuid4().hex[:8], "text": txt, "done": False})
    try:
        with db_session() as conn:
            create_house_checklist(
                conn,
                title=clean_title,
                description=description.strip()[:200],
                items=items,
            )
    except sqlite3.IntegrityError:
        return _render_tab_response(
            request,
            "tarefas",
            status_code=422,
            error_msg="Já existe uma checklist com esse nome.",
            toast_msg="Já existe uma checklist com esse nome.",
            toast_level="error",
        )
    return _redirect_or_tab(request, "tarefas", toast_msg=f"Checklist criada: {clean_title}.")


@router.post("/casa/checklists/{checklist_id}/items", response_class=HTMLResponse)
def add_checklist_item_route(
    request: Request,
    checklist_id: int,
    item_text: str = Form(default=""),
):
    clean_text = item_text.strip()[:120]
    if not clean_text:
        return _render_tab_response(
            request,
            "tarefas",
            status_code=422,
            error_msg="Digite o texto do item antes de adicionar.",
            toast_msg="Digite o texto do item.",
            toast_level="error",
        )
    with db_session() as conn:
        cl = get_house_checklist(conn, checklist_id)
        if not cl:
            raise HTTPException(status_code=404, detail="Checklist não encontrada.")
        items = parse_checklist_items(cl.get("items_json"))
        items.append({"id": uuid.uuid4().hex[:8], "text": clean_text, "done": False})
        update_house_checklist_items(conn, checklist_id, items)
    return _redirect_or_tab(request, "tarefas", toast_msg="Item adicionado.")


@router.post("/casa/checklists/{checklist_id}/toggle-item", response_class=HTMLResponse)
def toggle_checklist_item_route(
    request: Request,
    checklist_id: int,
    item_id: str = Form(default=""),
    index: str = Form(default=""),
):
    with db_session() as conn:
        cl = get_house_checklist(conn, checklist_id)
        if not cl:
            raise HTTPException(status_code=404, detail="Checklist não encontrada.")
        items = parse_checklist_items(cl.get("items_json"))
        toggled = False
        if item_id:
            for it in items:
                if it["id"] == item_id:
                    it["done"] = not bool(it["done"])
                    toggled = True
                    break
        if not toggled and index != "":
            idx = _parse_optional_int(index)
            if idx is not None and 0 <= idx < len(items):
                items[idx]["done"] = not bool(items[idx]["done"])
        update_house_checklist_items(conn, checklist_id, items)
    return _redirect_or_tab(request, "tarefas")


@router.post("/casa/checklists/{checklist_id}/delete-item", response_class=HTMLResponse)
def delete_checklist_item_route(
    request: Request,
    checklist_id: int,
    item_id: str = Form(default=""),
):
    with db_session() as conn:
        cl = get_house_checklist(conn, checklist_id)
        if not cl:
            raise HTTPException(status_code=404, detail="Checklist não encontrada.")
        items = [it for it in parse_checklist_items(cl.get("items_json")) if it["id"] != item_id]
        update_house_checklist_items(conn, checklist_id, items)
    return _redirect_or_tab(request, "tarefas", toast_msg="Item removido.", toast_level="info")


@router.post("/casa/checklists/{checklist_id}/reset", response_class=HTMLResponse)
def reset_checklist_route(request: Request, checklist_id: int):
    with db_session() as conn:
        cl = get_house_checklist(conn, checklist_id)
        if not cl:
            raise HTTPException(status_code=404, detail="Checklist não encontrada.")
        items = parse_checklist_items(cl.get("items_json"))
        for it in items:
            it["done"] = False
        update_house_checklist_items(conn, checklist_id, items)
    return _redirect_or_tab(request, "tarefas", toast_msg="Checklist resetada para recomeçar.")


@router.delete("/casa/checklists/{checklist_id}", response_class=HTMLResponse)
def delete_checklist_route(request: Request, checklist_id: int):
    with db_session() as conn:
        cl = get_house_checklist(conn, checklist_id)
        if not cl:
            raise HTTPException(status_code=404, detail="Checklist não encontrada.")
        delete_house_checklist(conn, checklist_id)
    return _redirect_or_tab(request, "tarefas", toast_msg="Checklist excluída.", toast_level="info")


# ---------------------------------------------------------------------------
# 2. Consertos & Manutencao Preventiva
# ---------------------------------------------------------------------------


@router.post("/casa/consertos", response_class=HTMLResponse)
def create_repair_route(
    request: Request,
    title: str = Form(default=""),
    room: str = Form(default="Geral"),
    urgency: str = Form(default="month"),
    status: str = Form(default="open"),
    estimated_cost: str = Form(default=""),
    actual_cost: str = Form(default=""),
    scheduled_date: str = Form(default=""),
    provider_id: str = Form(default=""),
    notes: str = Form(default=""),
    filter_status: str = Form(default=""),
    filter_room: str = Form(default=""),
):
    clean_title = title.strip()[:80]
    if not clean_title:
        return _render_tab_response(
            request,
            "consertos",
            status_code=422,
            error_msg="Informe o que precisa ser consertado.",
            toast_msg="Informe o nome do conserto.",
            toast_level="error",
            status_filter=filter_status,
            room_filter=filter_room,
        )
    est_val, est_ok = _parse_optional_amount(estimated_cost)
    act_val, act_ok = _parse_optional_amount(actual_cost)
    if not est_ok or not act_ok:
        return _render_tab_response(
            request,
            "consertos",
            status_code=422,
            error_msg="Valor inválido. Use formato como 150,00.",
            toast_msg="Valor inválido.",
            toast_level="error",
            status_filter=filter_status,
            room_filter=filter_room,
        )
    clean_urgency = urgency if urgency in URGENCY_MAP else "month"
    clean_status = status if status in REPAIR_STATUS_MAP else "open"
    clean_sched = parse_iso_date(scheduled_date).isoformat() if parse_iso_date(scheduled_date) else None
    pid = _parse_optional_int(provider_id)
    resolved_at = date.today().isoformat() if clean_status == "done" else None

    with db_session() as conn:
        if pid is not None and not get_service_provider(conn, pid):
            pid = None
        create_house_repair(
            conn,
            title=clean_title,
            room=room.strip()[:40] or "Geral",
            urgency=clean_urgency,
            status=clean_status,
            estimated_cost=est_val,
            actual_cost=act_val,
            scheduled_date=clean_sched,
            provider_id=pid,
            notes=notes.strip()[:300],
            resolved_at=resolved_at,
        )
    return _redirect_or_tab(
        request,
        "consertos",
        toast_msg=f"Conserto salvo: {clean_title}.",
        status_filter=filter_status,
        room_filter=filter_room,
    )


@router.post("/casa/consertos/{repair_id}", response_class=HTMLResponse)
def update_repair_route(
    request: Request,
    repair_id: int,
    title: str = Form(default=""),
    room: str = Form(default="Geral"),
    urgency: str = Form(default="month"),
    status: str = Form(default="open"),
    estimated_cost: str = Form(default=""),
    actual_cost: str = Form(default=""),
    scheduled_date: str = Form(default=""),
    provider_id: str = Form(default=""),
    notes: str = Form(default=""),
    filter_status: str = Form(default=""),
    filter_room: str = Form(default=""),
):
    clean_title = title.strip()[:80]
    if not clean_title:
        return _render_tab_response(
            request,
            "consertos",
            status_code=422,
            error_msg="O nome do conserto não pode ficar vazio.",
            toast_msg="O nome do conserto não pode ficar vazio.",
            toast_level="error",
            status_filter=filter_status,
            room_filter=filter_room,
        )
    est_val, est_ok = _parse_optional_amount(estimated_cost)
    act_val, act_ok = _parse_optional_amount(actual_cost)
    if not est_ok or not act_ok:
        return _render_tab_response(
            request,
            "consertos",
            status_code=422,
            error_msg="Valor inválido. Use formato como 150,00.",
            toast_msg="Valor inválido.",
            toast_level="error",
            status_filter=filter_status,
            room_filter=filter_room,
        )
    with db_session() as conn:
        existing = get_house_repair(conn, repair_id)
        if not existing:
            raise HTTPException(status_code=404, detail="Conserto não encontrado.")
        clean_urgency = urgency if urgency in URGENCY_MAP else "month"
        clean_status = status if status in REPAIR_STATUS_MAP else "open"
        clean_sched = parse_iso_date(scheduled_date).isoformat() if parse_iso_date(scheduled_date) else None
        pid = _parse_optional_int(provider_id)
        if pid is not None and not get_service_provider(conn, pid):
            pid = None
        resolved_at = (
            existing.get("resolved_at") or date.today().isoformat()
            if clean_status == "done"
            else None
        )
        update_house_repair(
            conn,
            repair_id,
            title=clean_title,
            room=room.strip()[:40] or "Geral",
            urgency=clean_urgency,
            status=clean_status,
            estimated_cost=est_val,
            actual_cost=act_val,
            scheduled_date=clean_sched,
            provider_id=pid,
            notes=notes.strip()[:300],
            resolved_at=resolved_at,
        )
    return _redirect_or_tab(
        request,
        "consertos",
        toast_msg=f"Conserto atualizado: {clean_title}.",
        status_filter=filter_status,
        room_filter=filter_room,
    )


@router.post("/casa/consertos/{repair_id}/status", response_class=HTMLResponse)
def update_repair_status_route(
    request: Request,
    repair_id: int,
    status: str = Form(default="open"),
    filter_status: str = Form(default=""),
    filter_room: str = Form(default=""),
):
    clean_status = status if status in REPAIR_STATUS_MAP else "open"
    with db_session() as conn:
        existing = get_house_repair(conn, repair_id)
        if not existing:
            raise HTTPException(status_code=404, detail="Conserto não encontrado.")
        resolved_at = date.today().isoformat() if clean_status == "done" else None
        update_house_repair_status(conn, repair_id, clean_status, resolved_at)
    lbl = REPAIR_STATUS_MAP[clean_status][0]
    return _redirect_or_tab(
        request,
        "consertos",
        toast_msg=f"Status atualizado: {lbl}.",
        status_filter=filter_status,
        room_filter=filter_room,
    )


@router.delete("/casa/consertos/{repair_id}", response_class=HTMLResponse)
def delete_repair_route(
    request: Request,
    repair_id: int,
    status: str = Query(default=""),
    room: str = Query(default=""),
):
    with db_session() as conn:
        if not get_house_repair(conn, repair_id):
            raise HTTPException(status_code=404, detail="Conserto não encontrado.")
        delete_house_repair(conn, repair_id)
    return _redirect_or_tab(
        request,
        "consertos",
        toast_msg="Conserto excluído.",
        toast_level="info",
        status_filter=status,
        room_filter=room,
    )


@router.post("/casa/manutencoes", response_class=HTMLResponse)
def create_maintenance_route(
    request: Request,
    title: str = Form(default=""),
    room: str = Form(default="Geral"),
    interval_months: str = Form(default="6"),
    last_done_date: str = Form(default=""),
    next_due_date: str = Form(default=""),
    estimated_cost: str = Form(default=""),
    provider_id: str = Form(default=""),
    notes: str = Form(default=""),
    filter_status: str = Form(default=""),
    filter_room: str = Form(default=""),
):
    clean_title = title.strip()[:80]
    if not clean_title:
        return _render_tab_response(
            request,
            "consertos",
            status_code=422,
            error_msg="Informe o nome da manutenção preventiva.",
            toast_msg="Informe o nome da manutenção.",
            toast_level="error",
            status_filter=filter_status,
            room_filter=filter_room,
        )
    est_val, est_ok = _parse_optional_amount(estimated_cost)
    if not est_ok:
        return _render_tab_response(
            request,
            "consertos",
            status_code=422,
            error_msg="Custo estimado inválido.",
            toast_msg="Custo estimado inválido.",
            toast_level="error",
            status_filter=filter_status,
            room_filter=filter_room,
        )
    try:
        interval = max(1, min(60, int(interval_months)))
    except ValueError:
        interval = 6
    last_d = parse_iso_date(last_done_date)
    next_d = parse_iso_date(next_due_date)
    if not next_d and last_d:
        next_d = add_months(last_d, interval)
    pid = _parse_optional_int(provider_id)

    with db_session() as conn:
        if pid is not None and not get_service_provider(conn, pid):
            pid = None
        create_maintenance_plan(
            conn,
            title=clean_title,
            room=room.strip()[:40] or "Geral",
            interval_months=interval,
            last_done_date=last_d.isoformat() if last_d else None,
            next_due_date=next_d.isoformat() if next_d else None,
            estimated_cost=est_val,
            provider_id=pid,
            notes=notes.strip()[:300],
        )
    return _redirect_or_tab(
        request,
        "consertos",
        toast_msg=f"Manutenção salva: {clean_title}.",
        status_filter=filter_status,
        room_filter=filter_room,
    )


@router.post("/casa/manutencoes/{plan_id}", response_class=HTMLResponse)
def update_maintenance_route(
    request: Request,
    plan_id: int,
    title: str = Form(default=""),
    room: str = Form(default="Geral"),
    interval_months: str = Form(default="6"),
    last_done_date: str = Form(default=""),
    next_due_date: str = Form(default=""),
    estimated_cost: str = Form(default=""),
    provider_id: str = Form(default=""),
    notes: str = Form(default=""),
    filter_status: str = Form(default=""),
    filter_room: str = Form(default=""),
):
    clean_title = title.strip()[:80]
    if not clean_title:
        return _render_tab_response(
            request,
            "consertos",
            status_code=422,
            error_msg="O nome da manutenção não pode ficar vazio.",
            toast_msg="O nome da manutenção não pode ficar vazio.",
            toast_level="error",
            status_filter=filter_status,
            room_filter=filter_room,
        )
    est_val, est_ok = _parse_optional_amount(estimated_cost)
    if not est_ok:
        return _render_tab_response(
            request,
            "consertos",
            status_code=422,
            error_msg="Custo estimado inválido.",
            toast_msg="Custo estimado inválido.",
            toast_level="error",
            status_filter=filter_status,
            room_filter=filter_room,
        )
    with db_session() as conn:
        existing = get_maintenance_plan(conn, plan_id)
        if not existing:
            raise HTTPException(status_code=404, detail="Manutenção não encontrada.")
        try:
            interval = max(1, min(60, int(interval_months)))
        except ValueError:
            interval = int(existing.get("interval_months") or 6)
        last_d = parse_iso_date(last_done_date)
        next_d = parse_iso_date(next_due_date)
        if not next_d and last_d:
            next_d = add_months(last_d, interval)
        pid = _parse_optional_int(provider_id)
        if pid is not None and not get_service_provider(conn, pid):
            pid = None
        update_maintenance_plan(
            conn,
            plan_id,
            title=clean_title,
            room=room.strip()[:40] or "Geral",
            interval_months=interval,
            last_done_date=last_d.isoformat() if last_d else None,
            next_due_date=next_d.isoformat() if next_d else None,
            estimated_cost=est_val,
            provider_id=pid,
            notes=notes.strip()[:300],
        )
    return _redirect_or_tab(
        request,
        "consertos",
        toast_msg=f"Manutenção atualizada: {clean_title}.",
        status_filter=filter_status,
        room_filter=filter_room,
    )


@router.post("/casa/manutencoes/{plan_id}/done", response_class=HTMLResponse)
def complete_maintenance_route(
    request: Request,
    plan_id: int,
    done_date: str = Form(default=""),
    filter_status: str = Form(default=""),
    filter_room: str = Form(default=""),
):
    ref_date = parse_iso_date(done_date) or date.today()
    with db_session() as conn:
        plan = get_maintenance_plan(conn, plan_id)
        if not plan:
            raise HTTPException(status_code=404, detail="Manutenção não encontrada.")
        interval = max(1, min(60, int(plan.get("interval_months") or 6)))
        next_due = add_months(ref_date, interval)
        mark_maintenance_plan_done(
            conn,
            plan_id,
            last_done_date=ref_date.isoformat(),
            next_due_date=next_due.isoformat(),
        )
        title = str(plan.get("title") or "Manutenção")
    return _redirect_or_tab(
        request,
        "consertos",
        toast_msg=f"Feita: {title}. Próxima em {next_due.strftime('%d/%m/%Y')}.",
        status_filter=filter_status,
        room_filter=filter_room,
    )


@router.delete("/casa/manutencoes/{plan_id}", response_class=HTMLResponse)
def delete_maintenance_route(
    request: Request,
    plan_id: int,
    status: str = Query(default=""),
    room: str = Query(default=""),
):
    with db_session() as conn:
        if not get_maintenance_plan(conn, plan_id):
            raise HTTPException(status_code=404, detail="Manutenção não encontrada.")
        delete_maintenance_plan(conn, plan_id)
    return _redirect_or_tab(
        request,
        "consertos",
        toast_msg="Manutenção excluída.",
        toast_level="info",
        status_filter=status,
        room_filter=room,
    )


# ---------------------------------------------------------------------------
# 3. Pasta da Casa & Cofre (bens, prestadores, cofre)
# ---------------------------------------------------------------------------


@router.post("/casa/bens", response_class=HTMLResponse)
def create_asset_route(
    request: Request,
    name: str = Form(default=""),
    room: str = Form(default="Geral"),
    brand_model: str = Form(default=""),
    voltage: str = Form(default=""),
    purchase_date: str = Form(default=""),
    purchase_price: str = Form(default=""),
    warranty_until: str = Form(default=""),
    serial_or_notes: str = Form(default=""),
    provider_q: str = Form(default=""),
    vault_section: str = Form(default=""),
):
    clean_name = name.strip()[:80]
    if not clean_name:
        return _render_tab_response(
            request,
            "cofre",
            status_code=422,
            error_msg="Informe o nome do bem ou eletrodoméstico.",
            toast_msg="Informe o nome do bem.",
            toast_level="error",
            provider_q=provider_q,
            vault_section=vault_section,
        )
    price_val, price_ok = _parse_optional_amount(purchase_price)
    if not price_ok:
        return _render_tab_response(
            request,
            "cofre",
            status_code=422,
            error_msg="Valor de compra inválido.",
            toast_msg="Valor de compra inválido.",
            toast_level="error",
            provider_q=provider_q,
            vault_section=vault_section,
        )
    pdate = parse_iso_date(purchase_date).isoformat() if parse_iso_date(purchase_date) else None
    wdate = parse_iso_date(warranty_until).isoformat() if parse_iso_date(warranty_until) else None
    with db_session() as conn:
        create_home_asset(
            conn,
            name=clean_name,
            room=room.strip()[:40] or "Geral",
            brand_model=brand_model.strip()[:80],
            voltage=voltage.strip()[:20],
            purchase_date=pdate,
            purchase_price=price_val,
            warranty_until=wdate,
            serial_or_notes=serial_or_notes.strip()[:300],
        )
    return _redirect_or_tab(
        request,
        "cofre",
        toast_msg=f"Bem salvo: {clean_name}.",
        provider_q=provider_q,
        vault_section=vault_section,
    )


@router.post("/casa/bens/{asset_id}", response_class=HTMLResponse)
def update_asset_route(
    request: Request,
    asset_id: int,
    name: str = Form(default=""),
    room: str = Form(default="Geral"),
    brand_model: str = Form(default=""),
    voltage: str = Form(default=""),
    purchase_date: str = Form(default=""),
    purchase_price: str = Form(default=""),
    warranty_until: str = Form(default=""),
    serial_or_notes: str = Form(default=""),
    provider_q: str = Form(default=""),
    vault_section: str = Form(default=""),
):
    clean_name = name.strip()[:80]
    if not clean_name:
        return _render_tab_response(
            request,
            "cofre",
            status_code=422,
            error_msg="O nome do bem não pode ficar vazio.",
            toast_msg="O nome do bem não pode ficar vazio.",
            toast_level="error",
            provider_q=provider_q,
            vault_section=vault_section,
        )
    price_val, price_ok = _parse_optional_amount(purchase_price)
    if not price_ok:
        return _render_tab_response(
            request,
            "cofre",
            status_code=422,
            error_msg="Valor de compra inválido.",
            toast_msg="Valor de compra inválido.",
            toast_level="error",
            provider_q=provider_q,
            vault_section=vault_section,
        )
    with db_session() as conn:
        if not get_home_asset(conn, asset_id):
            raise HTTPException(status_code=404, detail="Bem não encontrado.")
        pdate = parse_iso_date(purchase_date).isoformat() if parse_iso_date(purchase_date) else None
        wdate = parse_iso_date(warranty_until).isoformat() if parse_iso_date(warranty_until) else None
        update_home_asset(
            conn,
            asset_id,
            name=clean_name,
            room=room.strip()[:40] or "Geral",
            brand_model=brand_model.strip()[:80],
            voltage=voltage.strip()[:20],
            purchase_date=pdate,
            purchase_price=price_val,
            warranty_until=wdate,
            serial_or_notes=serial_or_notes.strip()[:300],
        )
    return _redirect_or_tab(
        request,
        "cofre",
        toast_msg=f"Bem atualizado: {clean_name}.",
        provider_q=provider_q,
        vault_section=vault_section,
    )


@router.delete("/casa/bens/{asset_id}", response_class=HTMLResponse)
def delete_asset_route(
    request: Request,
    asset_id: int,
    q: str = Query(default=""),
    section: str = Query(default=""),
):
    with db_session() as conn:
        if not get_home_asset(conn, asset_id):
            raise HTTPException(status_code=404, detail="Bem não encontrado.")
        delete_home_asset(conn, asset_id)
    return _redirect_or_tab(
        request,
        "cofre",
        toast_msg="Bem removido.",
        toast_level="info",
        provider_q=q,
        vault_section=section,
    )


@router.post("/casa/prestadores", response_class=HTMLResponse)
def create_provider_route(
    request: Request,
    name: str = Form(default=""),
    specialty: str = Form(default="Outros"),
    phone: str = Form(default=""),
    last_price: str = Form(default=""),
    rating: str = Form(default="recommended"),
    notes: str = Form(default=""),
    provider_q: str = Form(default=""),
    vault_section: str = Form(default=""),
):
    clean_name = name.strip()[:80]
    if not clean_name:
        return _render_tab_response(
            request,
            "cofre",
            status_code=422,
            error_msg="Informe o nome do prestador.",
            toast_msg="Informe o nome do prestador.",
            toast_level="error",
            provider_q=provider_q,
            vault_section=vault_section,
        )
    price_val, price_ok = _parse_optional_amount(last_price)
    if not price_ok:
        return _render_tab_response(
            request,
            "cofre",
            status_code=422,
            error_msg="Último preço inválido.",
            toast_msg="Último preço inválido.",
            toast_level="error",
            provider_q=provider_q,
            vault_section=vault_section,
        )
    clean_rating = rating if rating in PROVIDER_RATING_MAP else "recommended"
    with db_session() as conn:
        create_service_provider(
            conn,
            name=clean_name,
            specialty=specialty.strip()[:40] or "Outros",
            phone=phone.strip()[:40],
            last_price=price_val,
            rating=clean_rating,
            notes=notes.strip()[:300],
        )
    return _redirect_or_tab(
        request,
        "cofre",
        toast_msg=f"Prestador salvo: {clean_name}.",
        provider_q=provider_q,
        vault_section=vault_section,
    )


@router.post("/casa/prestadores/{provider_id}", response_class=HTMLResponse)
def update_provider_route(
    request: Request,
    provider_id: int,
    name: str = Form(default=""),
    specialty: str = Form(default="Outros"),
    phone: str = Form(default=""),
    last_price: str = Form(default=""),
    rating: str = Form(default="recommended"),
    notes: str = Form(default=""),
    provider_q: str = Form(default=""),
    vault_section: str = Form(default=""),
):
    clean_name = name.strip()[:80]
    if not clean_name:
        return _render_tab_response(
            request,
            "cofre",
            status_code=422,
            error_msg="O nome do prestador não pode ficar vazio.",
            toast_msg="O nome do prestador não pode ficar vazio.",
            toast_level="error",
            provider_q=provider_q,
            vault_section=vault_section,
        )
    price_val, price_ok = _parse_optional_amount(last_price)
    if not price_ok:
        return _render_tab_response(
            request,
            "cofre",
            status_code=422,
            error_msg="Último preço inválido.",
            toast_msg="Último preço inválido.",
            toast_level="error",
            provider_q=provider_q,
            vault_section=vault_section,
        )
    with db_session() as conn:
        if not get_service_provider(conn, provider_id):
            raise HTTPException(status_code=404, detail="Prestador não encontrado.")
        clean_rating = rating if rating in PROVIDER_RATING_MAP else "recommended"
        update_service_provider(
            conn,
            provider_id,
            name=clean_name,
            specialty=specialty.strip()[:40] or "Outros",
            phone=phone.strip()[:40],
            last_price=price_val,
            rating=clean_rating,
            notes=notes.strip()[:300],
        )
    return _redirect_or_tab(
        request,
        "cofre",
        toast_msg=f"Prestador atualizado: {clean_name}.",
        provider_q=provider_q,
        vault_section=vault_section,
    )


@router.delete("/casa/prestadores/{provider_id}", response_class=HTMLResponse)
def delete_provider_route(
    request: Request,
    provider_id: int,
    q: str = Query(default=""),
    section: str = Query(default=""),
):
    with db_session() as conn:
        if not get_service_provider(conn, provider_id):
            raise HTTPException(status_code=404, detail="Prestador não encontrado.")
        delete_service_provider(conn, provider_id)
    return _redirect_or_tab(
        request,
        "cofre",
        toast_msg="Prestador excluído.",
        toast_level="info",
        provider_q=q,
        vault_section=section,
    )


@router.post("/casa/cofre", response_class=HTMLResponse)
def create_vault_route(
    request: Request,
    section: str = Form(default="house"),
    title: str = Form(default=""),
    value_text: str = Form(default=""),
    expires_on: str = Form(default=""),
    is_sensitive: str = Form(default=""),
    notes: str = Form(default=""),
    provider_q: str = Form(default=""),
    vault_section: str = Form(default=""),
):
    clean_title = title.strip()[:80]
    if not clean_title:
        return _render_tab_response(
            request,
            "cofre",
            status_code=422,
            error_msg="Informe o título do registro no cofre.",
            toast_msg="Informe o título do registro.",
            toast_level="error",
            provider_q=provider_q,
            vault_section=vault_section,
        )
    clean_sec = section if section in VAULT_SECTION_LABELS else "house"
    exp_iso = parse_iso_date(expires_on).isoformat() if parse_iso_date(expires_on) else None
    sensitive_int = 1 if str(is_sensitive).lower() in ("1", "true", "on", "yes") else 0
    with db_session() as conn:
        create_home_vault_item(
            conn,
            section=clean_sec,
            title=clean_title,
            value_text=value_text.strip()[:300],
            expires_on=exp_iso,
            is_sensitive=sensitive_int,
            notes=notes.strip()[:400],
        )
    return _redirect_or_tab(
        request,
        "cofre",
        toast_msg=f"Guardado no cofre: {clean_title}.",
        provider_q=provider_q,
        vault_section=vault_section,
    )


@router.post("/casa/cofre/{item_id}", response_class=HTMLResponse)
def update_vault_route(
    request: Request,
    item_id: int,
    section: str = Form(default="house"),
    title: str = Form(default=""),
    value_text: str = Form(default=""),
    expires_on: str = Form(default=""),
    is_sensitive: str = Form(default=""),
    notes: str = Form(default=""),
    provider_q: str = Form(default=""),
    vault_section: str = Form(default=""),
):
    clean_title = title.strip()[:80]
    if not clean_title:
        return _render_tab_response(
            request,
            "cofre",
            status_code=422,
            error_msg="O título não pode ficar vazio.",
            toast_msg="O título não pode ficar vazio.",
            toast_level="error",
            provider_q=provider_q,
            vault_section=vault_section,
        )
    with db_session() as conn:
        if not get_home_vault_item(conn, item_id):
            raise HTTPException(status_code=404, detail="Registro não encontrado.")
        clean_sec = section if section in VAULT_SECTION_LABELS else "house"
        exp_iso = parse_iso_date(expires_on).isoformat() if parse_iso_date(expires_on) else None
        sensitive_int = 1 if str(is_sensitive).lower() in ("1", "true", "on", "yes") else 0
        update_home_vault_item(
            conn,
            item_id,
            section=clean_sec,
            title=clean_title,
            value_text=value_text.strip()[:300],
            expires_on=exp_iso,
            is_sensitive=sensitive_int,
            notes=notes.strip()[:400],
        )
    return _redirect_or_tab(
        request,
        "cofre",
        toast_msg=f"Registro atualizado: {clean_title}.",
        provider_q=provider_q,
        vault_section=vault_section,
    )


@router.delete("/casa/cofre/{item_id}", response_class=HTMLResponse)
def delete_vault_route(
    request: Request,
    item_id: int,
    q: str = Query(default=""),
    section: str = Query(default=""),
):
    with db_session() as conn:
        if not get_home_vault_item(conn, item_id):
            raise HTTPException(status_code=404, detail="Registro não encontrado.")
        delete_home_vault_item(conn, item_id)
    return _redirect_or_tab(
        request,
        "cofre",
        toast_msg="Registro removido do cofre.",
        toast_level="info",
        provider_q=q,
        vault_section=section,
    )
