from __future__ import annotations

from fastapi import APIRouter, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse

from repositories.notes import (
    create_note,
    delete_note,
    save_free_notes,
    toggle_note_done,
    update_note,
)
from routers.web import templates
from services.finance import build_notes_context
from services.formatting import parse_amount_allow_zero

router = APIRouter()


@router.post("/notes", response_class=HTMLResponse)
def create_note_route(
    request: Request,
    text: str = Form(""),
    kind: str = Form("cut"),
    estimated_saving: str = Form(""),
    owner: str = Form("couple"),
    month: str = Form(""),
) -> HTMLResponse:
    clean_text = text.strip()
    clean_kind = kind if kind in ("cut", "adjust", "idea") else "cut"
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

    create_note(clean_text, clean_kind, est_val, clean_owner)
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
    clean_kind = kind if kind in ("cut", "adjust", "idea") else "cut"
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
    ok = update_note(
        note_id,
        text=clean_text,
        kind=clean_kind,
        estimated_saving=est_val,
        owner=clean_owner,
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
    ok = delete_note(note_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Nota não encontrada.")
    return templates.TemplateResponse(request, "partials/notes_list.html", build_notes_context(month=month))

