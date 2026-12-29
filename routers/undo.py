from __future__ import annotations

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse

from routers.web import parse_history_months, templates
from services.finance import build_workspace_context
from services.formatting import valid_month
from services.undo import execute_undo, make_toast_header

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


@router.post("/undo/latest", response_class=HTMLResponse)
def undo_latest_route(
    request: Request,
    month: str = Form(""),
    filter_mode: str = Form("all"),
    selected_day: str = Form(""),
    macro: str = Form(""),
    status: str = Form("all"),
    q: str = Form(""),
    h: str = Form("6"),
) -> HTMLResponse:
    target_month = valid_month(month)
    ok, msg, _ = execute_undo(None)
    ctx = build_workspace_context(
        target_month,
        filter_mode,
        _parse_day(selected_day),
        macro_filter=macro,
        status_filter=status,
        search_q=q,
        history_months=parse_history_months(h),
    )
    response = templates.TemplateResponse(request, "partials/workspace.html", ctx)
    response.headers["HX-Trigger"] = make_toast_header(msg, level=("ok" if ok else "info"))
    return response


@router.post("/undo/{undo_id}", response_class=HTMLResponse)
def undo_by_id_route(
    request: Request,
    undo_id: int,
    month: str = Form(""),
    filter_mode: str = Form("all"),
    selected_day: str = Form(""),
    macro: str = Form(""),
    status: str = Form("all"),
    q: str = Form(""),
    h: str = Form("6"),
) -> HTMLResponse:
    target_month = valid_month(month)
    ok, msg, _ = execute_undo(undo_id)
    ctx = build_workspace_context(
        target_month,
        filter_mode,
        _parse_day(selected_day),
        macro_filter=macro,
        status_filter=status,
        search_q=q,
        history_months=parse_history_months(h),
    )
    response = templates.TemplateResponse(request, "partials/workspace.html", ctx)
    response.headers["HX-Trigger"] = make_toast_header(msg, level=("ok" if ok else "info"))
    return response
