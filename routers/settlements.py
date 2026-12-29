from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse

from repositories.settlements import (
    create_settlement,
    delete_settlement,
    fetch_settlement,
)
from routers.web import parse_history_months, templates
from services.finance import build_workspace_context
from services.formatting import parse_brl_amount, valid_month
from services.undo import make_toast_header, record_settlement_delete_undo

router = APIRouter()


def _parse_day(raw: str | int | None) -> int | None:
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None
    try:
        val = int(s)
        return val if 1 <= val <= 31 else None
    except ValueError:
        return None


@router.post("/settlements", response_class=HTMLResponse)
def create_settlement_route(
    request: Request,
    month: str = Form(""),
    from_partner: str = Form(""),
    to_partner: str = Form(""),
    amount: str = Form(""),
    settled_date: str = Form(""),
    note: str = Form(""),
    filter_mode: str = Form("all"),
    selected_day: str = Form(""),
    macro: str = Form(""),
    status: str = Form("all"),
    q: str = Form(""),
    h: str = Form("6"),
) -> HTMLResponse:
    target_month = valid_month(month)
    day_val = _parse_day(selected_day)
    hist_months = parse_history_months(h)

    clean_from = (from_partner or "").strip()
    clean_to = (to_partner or "").strip()
    clean_note = (note or "").strip()[:160]
    clean_date = (settled_date or "").strip() or date.today().isoformat()

    error_msg = ""
    if clean_from not in ("p1", "p2") or clean_to not in ("p1", "p2"):
        error_msg = "Selecione quem pagou e quem recebeu o acerto."
    elif clean_from == clean_to:
        error_msg = "Quem paga e quem recebe devem ser pessoas diferentes."

    parsed_amount = parse_brl_amount(amount, allow_zero=False)
    if not error_msg and parsed_amount is None:
        error_msg = "Informe um valor de acerto maior que zero (ex: 250,00)."

    if not error_msg:
        try:
            date.fromisoformat(clean_date)
        except ValueError:
            error_msg = "Data do acerto inválida."

    if error_msg:
        ctx = build_workspace_context(
            target_month,
            filter_mode,
            day_val,
            macro_filter=macro,
            status_filter=status,
            search_q=q,
            history_months=hist_months,
        )
        ctx["global_notice"] = error_msg
        ctx["cat_error"] = error_msg
        response = templates.TemplateResponse(
            request,
            "partials/workspace.html",
            ctx,
            status_code=422,
        )
        response.headers["HX-Trigger"] = make_toast_header(error_msg, level="error")
        return response

    create_settlement(
        month=target_month,
        from_partner=clean_from,
        to_partner=clean_to,
        amount=float(parsed_amount),
        settled_date=clean_date,
        note=clean_note,
    )

    ctx = build_workspace_context(
        target_month,
        filter_mode,
        day_val,
        macro_filter=macro,
        status_filter=status,
        search_q=q,
        history_months=hist_months,
    )
    response = templates.TemplateResponse(request, "partials/workspace.html", ctx)
    response.headers["HX-Trigger"] = make_toast_header("Acerto registrado!", level="ok")
    return response


@router.delete("/settlements/{settlement_id}", response_class=HTMLResponse)
def delete_settlement_route(
    request: Request,
    settlement_id: int,
    month: str = Query(""),
    filter: str = Query("all"),
    day: int | None = Query(None),
    macro: str = Query(""),
    status: str = Query("all"),
    q: str = Query(""),
    h: str = Query("6"),
) -> HTMLResponse:
    row = fetch_settlement(settlement_id)
    if not row:
        raise HTTPException(status_code=404, detail="Acerto não encontrado.")

    target_month = valid_month(month or row.get("month"))
    undo_id = record_settlement_delete_undo(row)
    delete_settlement(settlement_id)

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
    response.headers["HX-Trigger"] = make_toast_header(
        "Acerto removido.",
        undo_id=undo_id,
        level="ok",
    )
    return response
