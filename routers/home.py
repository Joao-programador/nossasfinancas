from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from routers.web import build_shell_context, templates
from services.home_today import build_today_context

router = APIRouter()


def _render_fridge_card_html(ctx: dict) -> str:
    tmpl = templates.env.get_template("today/page.html")
    jctx = tmpl.new_context(ctx)
    return "".join(tmpl.blocks["fridge_card"](jctx))


@router.get("/hoje", response_class=HTMLResponse)
def today_page(request: Request) -> HTMLResponse:
    shell = build_shell_context("today", show_month_nav=False)
    today_ctx = build_today_context()
    ctx = {**shell, **today_ctx}
    return templates.TemplateResponse(request, "today/page.html", ctx)


@router.get("/hoje/fridge", response_class=HTMLResponse)
def today_fridge_partial(request: Request) -> HTMLResponse:
    shell = build_shell_context("today", show_month_nav=False)
    today_ctx = build_today_context()
    ctx = {**shell, **today_ctx}
    return HTMLResponse(_render_fridge_card_html(ctx))
