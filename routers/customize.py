from __future__ import annotations

import json

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse

from core.customization import (
    DEFAULT_LABELS,
    DEFAULT_LISTS,
    VALID_ACCENT_PALETTES,
    VALID_PAPER_STYLES,
    build_customization_context,
    parse_list_text,
)
from repositories.connection import db_session
from repositories.settings import get_settings, update_extended_settings, update_settings
from routers.web import templates
from services.undo import make_toast_header

router = APIRouter()


@router.get("/modal/customize", response_class=HTMLResponse)
def modal_customize(request: Request) -> HTMLResponse:
    with db_session() as conn:
        st = get_settings(conn)
    cust = build_customization_context(st)
    return templates.TemplateResponse(
        request,
        "partials/customize_modal.html",
        {
            "settings": st,
            "labels": cust["labels"],
            "custom_lists": cust["custom_lists"],
            "paper_style": cust["paper_style"],
            "accent_palette": cust["accent_palette"],
            "default_labels": DEFAULT_LABELS,
            "default_lists": DEFAULT_LISTS,
            "saved_msg": "",
        },
    )


@router.post("/customize", response_class=HTMLResponse)
async def save_customize_route(
    request: Request,
    partner1_name: str = Form(""),
    partner2_name: str = Form(""),
    paper_style: str = Form("dots"),
    accent_palette: str = Form("cherry"),
) -> HTMLResponse:
    form = await request.form()
    with db_session() as conn:
        cur = get_settings(conn)

    p1 = partner1_name.strip()[:28] or cur["partner1_name"]
    p2 = partner2_name.strip()[:28] or cur["partner2_name"]
    update_settings(p1, p2, cur["split_mode"], float(cur["custom_p1_pct"]))

    new_labels: dict[str, str] = {}
    for key, default_val in DEFAULT_LABELS.items():
        raw = str(form.get(f"lbl_{key}", "")).strip()[:60]
        new_labels[key] = raw if raw else default_val

    new_lists: dict[str, list[str]] = {}
    for key, default_items in DEFAULT_LISTS.items():
        raw_text = form.get(f"list_{key}")
        new_lists[key] = parse_list_text(str(raw_text) if raw_text is not None else None, default_items)

    clean_paper = paper_style if paper_style in VALID_PAPER_STYLES else "dots"
    clean_accent = accent_palette if accent_palette in VALID_ACCENT_PALETTES else "cherry"

    update_extended_settings(
        custom_labels_json=json.dumps(new_labels, ensure_ascii=False),
        custom_lists_json=json.dumps(new_lists, ensure_ascii=False),
        paper_style=clean_paper,
        accent_palette=clean_accent,
    )

    resp = HTMLResponse("", status_code=200)
    resp.headers["HX-Redirect"] = request.headers.get("referer") or "/"
    resp.headers["HX-Trigger"] = make_toast_header("Personalização salva!", close_modal=True)
    return resp


@router.post("/customize/reset", response_class=HTMLResponse)
def reset_customize_route(request: Request) -> HTMLResponse:
    update_extended_settings(
        custom_labels_json="{}",
        custom_lists_json="{}",
        paper_style="dots",
        accent_palette="cherry",
    )
    resp = HTMLResponse("", status_code=200)
    resp.headers["HX-Redirect"] = request.headers.get("referer") or "/"
    resp.headers["HX-Trigger"] = make_toast_header("Rótulos e listas restaurados ao padrão.", close_modal=True)
    return resp
