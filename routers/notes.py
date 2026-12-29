from __future__ import annotations

from datetime import date, timedelta

from fastapi import APIRouter, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse

from repositories.connection import db_session
from repositories.notes import (
    create_note,
    delete_note,
    fetch_note,
    save_free_notes,
    toggle_note_done,
    update_note,
)
from routers.web import templates
from services.finance import build_notes_context
from services.formatting import parse_amount_allow_zero
from services.undo import make_toast_header, record_note_delete_undo

router = APIRouter()


@router.post("/notes", response_class=HTMLResponse)
def create_note_route(
    request: Request,
    text: str = Form(""),
    kind: str = Form("cut"),
    estimated_saving: str = Form(""),
    owner: str = Form("couple"),
    wait_days: str = Form("30"),
    month: str = Form(""),
) -> HTMLResponse:
    clean_text = text.strip()
    clean_kind = kind if kind in ("cut", "adjust", "idea", "wish") else "cut"
    clean_owner = owner if owner in ("p1", "p2", "couple") else "couple"
    echo_form = {
        "text": text,
        "kind": clean_kind,
        "estimated_saving": estimated_saving,
        "owner": clean_owner,
    }
    if not clean_text:
        return templates.TemplateResponse(
            request,
            "partials/notes_list.html",
            build_notes_context(
                error="Escreva o que você quer cortar, revisar ou anotar.",
                form=echo_form,
                month=month,
            ),
            status_code=422,
        )
    clean_text = clean_text[:140]
    est_val: float | None = None
    if estimated_saving.strip():
        parsed = parse_amount_allow_zero(estimated_saving)
        if parsed is None:
            return templates.TemplateResponse(
                request,
                "partials/notes_list.html",
                build_notes_context(
                    error="Valor estimado inválido (ex: 150 ou 150,50).",
                    form=echo_form,
                    month=month,
                ),
                status_code=422,
            )
        est_val = parsed if parsed > 0 else None

    wait_until: str | None = None
    wish_status: str | None = None
    if clean_kind == "wish":
        try:
            days_int = max(1, min(365, int(wait_days)))
        except ValueError:
            days_int = 30
        wait_until = (date.today() + timedelta(days=days_int)).isoformat()
        wish_status = "cooling"

    create_note(
        clean_text,
        clean_kind,
        est_val,
        clean_owner,
        wait_until_date=wait_until,
        wish_status=wish_status,
    )
    return templates.TemplateResponse(request, "partials/notes_list.html", build_notes_context(month=month))


@router.post("/notes/freeform", response_class=HTMLResponse)
def save_free_notes_route(
    request: Request,
    free_notes: str = Form(""),
    month: str = Form(""),
) -> HTMLResponse:
    save_free_notes(free_notes.strip()[:2000])
    return templates.TemplateResponse(
        request,
        "partials/notes_pad.html",
        build_notes_context(saved_msg="Rascunho salvo!", month=month),
    )


@router.post("/notes/{note_id}/wish-decision", response_class=HTMLResponse)
def wish_decision_route(
    request: Request,
    note_id: int,
    decision: str = Form("abandoned"),
    month: str = Form(""),
) -> HTMLResponse:
    target_status = decision if decision in ("bought", "abandoned", "ready", "cooling") else "abandoned"
    with db_session() as conn:
        note = fetch_note(conn, note_id)
    if not note:
        raise HTTPException(status_code=404, detail="Nota não encontrada.")
    today_iso = date.today().isoformat()
    update_note(
        note_id,
        text=note["text"],
        kind=note["kind"],
        estimated_saving=note["estimated_saving"],
        owner=note["owner"],
        wait_until_date=note.get("wait_until_date"),
        wish_status=target_status,
        decided_at=today_iso if target_status in ("bought", "abandoned") else None,
    )
    if target_status in ("bought", "abandoned") and not note["is_done"]:
        toggle_note_done(note_id)
    resp = templates.TemplateResponse(request, "partials/notes_list.html", build_notes_context(month=month))
    label = "Desistência celebrada como economia evitada." if target_status == "abandoned" else "Decisão registrada."
    resp.headers["HX-Trigger"] = make_toast_header(label, level="ok")
    return resp


@router.post("/notes/{note_id}", response_class=HTMLResponse)
def update_note_route(
    request: Request,
    note_id: int,
    text: str = Form(""),
    kind: str = Form("cut"),
    estimated_saving: str = Form(""),
    owner: str = Form("couple"),
    month: str = Form(""),
) -> HTMLResponse:
    clean_text = text.strip()[:140]
    clean_kind = kind if kind in ("cut", "adjust", "idea", "wish") else "cut"
    clean_owner = owner if owner in ("p1", "p2", "couple") else "couple"
    if not clean_text:
        return templates.TemplateResponse(
            request,
            "partials/notes_list.html",
            build_notes_context(error="O texto da anotação não pode ficar vazio.", month=month),
            status_code=422,
        )
    est_val: float | None = None
    if estimated_saving.strip():
        parsed = parse_amount_allow_zero(estimated_saving)
        if parsed is None:
            return templates.TemplateResponse(
                request,
                "partials/notes_list.html",
                build_notes_context(error="Valor estimado inválido ao editar anotação.", month=month),
                status_code=422,
            )
        est_val = parsed if parsed > 0 else None
    with db_session() as conn:
        existing = fetch_note(conn, note_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Nota não encontrada.")
    ok = update_note(
        note_id,
        text=clean_text,
        kind=clean_kind,
        estimated_saving=est_val,
        owner=clean_owner,
        wait_until_date=existing.get("wait_until_date"),
        wish_status=existing.get("wish_status"),
        decided_at=existing.get("decided_at"),
    )
    if not ok:
        raise HTTPException(status_code=404, detail="Nota não encontrada.")
    return templates.TemplateResponse(request, "partials/notes_list.html", build_notes_context(month=month))


@router.post("/notes/{note_id}/toggle", response_class=HTMLResponse)
def toggle_note_route(
    request: Request,
    note_id: int,
    month: str = Form(""),
) -> HTMLResponse:
    res = toggle_note_done(note_id)
    if res is None:
        raise HTTPException(status_code=404, detail="Nota não encontrada.")
    return templates.TemplateResponse(request, "partials/notes_list.html", build_notes_context(month=month))


@router.delete("/notes/{note_id}", response_class=HTMLResponse)
def delete_note_route(
    request: Request,
    note_id: int,
    month: str = Query(""),
) -> HTMLResponse:
    with db_session() as conn:
        note_row = fetch_note(conn, note_id)
    if not note_row:
        raise HTTPException(status_code=404, detail="Nota não encontrada.")
    undo_id = record_note_delete_undo(note_row)
    delete_note(note_id)
    resp = templates.TemplateResponse(request, "partials/notes_list.html", build_notes_context(month=month))
    resp.headers["HX-Trigger"] = make_toast_header("Anotação excluída.", undo_id=undo_id)
    return resp

