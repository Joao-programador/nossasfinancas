from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from decimal import Decimal
from typing import Any
from urllib.parse import urlencode

from fastapi import APIRouter, Form, Query, Request
from fastapi.responses import HTMLResponse

from repositories.connection import db_session
from repositories.shopping import (
    checkout_cart_transaction,
    create_grocery_item,
    create_measurement,
    create_pantry_item,
    create_shopping_item,
    delete_grocery_item,
    delete_measurement,
    delete_pantry_item,
    delete_shopping_item,
    send_pantry_to_grocery,
    set_pantry_stock_level,
    set_shopping_item_status,
    toggle_grocery_in_cart,
    update_grocery_item,
    update_grocery_price,
    update_measurement,
    update_pantry_item,
    update_shopping_item,
)
from routers.web import templates
from services.formatting import (
    MONTH_RE,
    current_month_str,
    format_brl,
    parse_brl_amount,
    valid_month,
)
from services.shopping import (
    build_compras_page_context,
    normalize_shopping_tab,
)
from services.undo import make_toast_header

router = APIRouter()

_TAB_TEMPLATES = {
    "mercado": "shopping/tab_mercado.html",
    "precisamos": "shopping/tab_precisamos.html",
    "despensa": "shopping/tab_despensa_medidas.html",
}


def _render_tab(
    request: Request,
    tab: str,
    *,
    group_filter: str = "",
    owner_filter: str = "",
    urgency_filter: str = "",
    show_closed: bool = False,
    error_message: str = "",
    status_code: int = 200,
    toast: str = "",
    toast_level: str = "ok",
    close_modal: bool = False,
    push_url: str | None = None,
) -> HTMLResponse:
    norm_tab = normalize_shopping_tab(tab)
    ctx = build_compras_page_context(
        norm_tab,
        group_filter=group_filter,
        owner_filter=owner_filter,
        urgency_filter=urgency_filter,
        show_closed=show_closed,
    )
    if error_message:
        ctx["inline_error"] = error_message
    resp = templates.TemplateResponse(request, _TAB_TEMPLATES[norm_tab], ctx, status_code=status_code)
    if toast or close_modal:
        resp.headers["HX-Trigger"] = make_toast_header(
            toast or "",
            level=toast_level,
            close_modal=close_modal,
        )
    if push_url:
        resp.headers["HX-Push-Url"] = push_url
    return resp


def _precisamos_url(group: str = "", owner: str = "", urgency: str = "", show_closed: bool = False) -> str:
    params: dict[str, str] = {"tab": "precisamos"}
    if group.strip():
        params["group"] = group.strip()
    if owner in ("p1", "p2", "couple"):
        params["owner"] = owner
    if urgency in ("now", "soon", "whenever", "cooling"):
        params["urgency"] = urgency
    if show_closed:
        params["show_closed"] = "1"
    return "/compras?" + urlencode(params)


def _parse_optional_price(raw: str) -> tuple[Decimal | None, str | None]:
    clean = (raw or "").strip()
    if not clean:
        return None, None
    val = parse_brl_amount(clean, allow_zero=False)
    if val is None:
        return None, "Informe um preço válido maior que zero (ex: 12,50)."
    return val, None


def _compute_wait_until(urgency: str, wait_days_raw: str) -> tuple[str | None, str | None]:
    if urgency != "cooling":
        return None, None
    raw = (wait_days_raw or "").strip()
    if not raw:
        return (date.today() + timedelta(days=7)).isoformat(), None
    try:
        days = int(raw)
        if not 1 <= days <= 365:
            raise ValueError()
    except ValueError:
        return None, "Use entre 1 e 365 dias de espera."
    return (date.today() + timedelta(days=days)).isoformat(), None


# =====================================================================
# PAGINA PRINCIPAL E SUB-ABAS
# =====================================================================

@router.get("/compras", response_class=HTMLResponse)
def compras_page(
    request: Request,
    tab: str = Query(default="mercado"),
    group: str = Query(default=""),
    owner: str = Query(default=""),
    urgency: str = Query(default=""),
    show_closed: str = Query(default=""),
) -> HTMLResponse:
    norm_tab = normalize_shopping_tab(tab)
    closed_flag = show_closed in ("1", "true", "on", "yes")
    ctx = build_compras_page_context(
        norm_tab,
        group_filter=group,
        owner_filter=owner,
        urgency_filter=urgency,
        show_closed=closed_flag,
    )
    ctx["active_tab_template"] = _TAB_TEMPLATES[norm_tab]
    return templates.TemplateResponse(request, "shopping/page.html", ctx)


@router.get("/compras/tab/{tab}", response_class=HTMLResponse)
def compras_tab_partial(
    request: Request,
    tab: str,
    group: str = Query(default=""),
    owner: str = Query(default=""),
    urgency: str = Query(default=""),
    show_closed: str = Query(default=""),
) -> HTMLResponse:
    norm_tab = normalize_shopping_tab(tab)
    closed_flag = show_closed in ("1", "true", "on", "yes")
    if norm_tab == "precisamos":
        url = _precisamos_url(group, owner, urgency, closed_flag)
    else:
        url = f"/compras?tab={norm_tab}"
    return _render_tab(
        request,
        norm_tab,
        group_filter=group,
        owner_filter=owner,
        urgency_filter=urgency,
        show_closed=closed_flag,
        push_url=url,
    )


# =====================================================================
# MERCADO & CHECKOUT
# =====================================================================

@router.post("/compras/mercado", response_class=HTMLResponse)
def mercado_create(
    request: Request,
    name: str = Form(""),
    aisle: str = Form("Mercearia"),
    quantity_label: str = Form("1 un"),
    estimated_price: str = Form(""),
    added_by: str = Form("couple"),
    notes: str = Form(""),
) -> HTMLResponse:
    clean_name = name.strip()
    if not clean_name:
        return _render_tab(
            request,
            "mercado",
            error_message="Digite o nome do item de mercado.",
            status_code=422,
        )
    price_val, price_err = _parse_optional_price(estimated_price)
    if price_err:
        return _render_tab(request, "mercado", error_message=price_err, status_code=422)

    create_grocery_item(
        name=clean_name,
        aisle=aisle,
        quantity_label=quantity_label or "1 un",
        estimated_price=price_val,
        added_by=added_by,
        notes=notes,
    )
    return _render_tab(request, "mercado", toast=f"Adicionado: {clean_name}.")


@router.get("/compras/mercado/checkout-modal", response_class=HTMLResponse)
def mercado_checkout_modal(request: Request) -> HTMLResponse:
    ctx = build_compras_page_context("mercado")
    ctx["form"] = {
        "store_name": "",
        "paid_by": "couple",
        "payment_method": "normal",
        "card_name": "",
        "purchase_date": date.today().isoformat(),
        "start_month": current_month_str(),
        "total_override": ctx["cart_estimated_input"],
        "category": "Mercado",
    }
    ctx["errors"] = {}
    return templates.TemplateResponse(request, "shopping/checkout_modal.html", ctx)


@router.post("/compras/mercado/checkout", response_class=HTMLResponse)
async def mercado_checkout_submit(request: Request) -> HTMLResponse:
    form = await request.form()
    store_name = str(form.get("store_name") or "").strip()
    paid_by = str(form.get("paid_by") or "couple").strip()
    payment_method = str(form.get("payment_method") or "normal").strip()
    card_name = str(form.get("card_name") or "").strip()
    purchase_date_raw = str(form.get("purchase_date") or "").strip()
    start_month_raw = str(form.get("start_month") or current_month_str()).strip()
    total_override_raw = str(form.get("total_override") or "").strip()
    category_raw = str(form.get("category") or "Mercado").strip() or "Mercado"

    errors: dict[str, str] = {}
    if paid_by not in ("p1", "p2", "couple"):
        paid_by = "couple"
    if payment_method not in ("normal", "card"):
        payment_method = "normal"

    if purchase_date_raw:
        try:
            pd = date.fromisoformat(purchase_date_raw)
            due_day = pd.day
            clean_purchase_date = pd.isoformat()
        except ValueError:
            errors["purchase_date"] = "Data da compra inválida."
            due_day = date.today().day
            clean_purchase_date = date.today().isoformat()
    else:
        pd = date.today()
        due_day = pd.day
        clean_purchase_date = pd.isoformat()

    if not MONTH_RE.match(start_month_raw):
        errors["start_month"] = "Selecione um mês válido."
        clean_month = current_month_str()
    else:
        clean_month = valid_month(start_month_raw)

    total_override: Decimal | None = None
    if total_override_raw:
        parsed_total = parse_brl_amount(total_override_raw, allow_zero=False)
        if parsed_total is None:
            errors["total_override"] = "Digite um valor total maior que zero (ex: 342,90)."
        else:
            total_override = parsed_total

    item_prices: dict[int, Decimal] = {}
    for key, val in form.multi_items():
        if key.startswith("item_price_"):
            raw_id = key.replace("item_price_", "", 1)
            if raw_id.isdigit() and str(val).strip():
                p = parse_brl_amount(str(val), allow_zero=False)
                if p is not None:
                    item_prices[int(raw_id)] = p

    if errors:
        ctx = build_compras_page_context("mercado")
        ctx["form"] = {
            "store_name": store_name,
            "paid_by": paid_by,
            "payment_method": payment_method,
            "card_name": card_name,
            "purchase_date": purchase_date_raw or date.today().isoformat(),
            "start_month": start_month_raw or current_month_str(),
            "total_override": total_override_raw,
            "category": category_raw,
        }
        ctx["errors"] = errors
        resp = templates.TemplateResponse(request, "shopping/checkout_modal.html", ctx, status_code=422)
        resp.headers["HX-Retarget"] = "#dialog-content"
        resp.headers["HX-Reswap"] = "innerHTML"
        return resp

    try:
        result = checkout_cart_transaction(
            store_name=store_name,
            paid_by=paid_by,
            payment_method=payment_method,
            card_name=card_name,
            purchase_date=clean_purchase_date,
            start_month=clean_month,
            due_day=due_day,
            category=category_raw,
            total_override=total_override,
            item_prices=item_prices,
        )
    except ValueError as exc:
        ctx = build_compras_page_context("mercado")
        ctx["form"] = {
            "store_name": store_name,
            "paid_by": paid_by,
            "payment_method": payment_method,
            "card_name": card_name,
            "purchase_date": clean_purchase_date,
            "start_month": clean_month,
            "total_override": total_override_raw,
            "category": category_raw,
        }
        ctx["errors"] = {"general": str(exc)}
        resp = templates.TemplateResponse(request, "shopping/checkout_modal.html", ctx, status_code=422)
        resp.headers["HX-Retarget"] = "#dialog-content"
        resp.headers["HX-Reswap"] = "innerHTML"
        return resp

    total_str = format_brl(result["total_amount"])
    return _render_tab(
        request,
        "mercado",
        toast=f"Compra fechada: {total_str} ({result['count']} itens) lançados nas Finanças.",
        close_modal=True,
    )


@router.post("/compras/mercado/{item_id}/toggle", response_class=HTMLResponse)
def mercado_toggle(request: Request, item_id: int) -> HTMLResponse:
    toggle_grocery_in_cart(item_id)
    return _render_tab(request, "mercado")


@router.post("/compras/mercado/{item_id}/price", response_class=HTMLResponse)
def mercado_update_price(
    request: Request,
    item_id: int,
    estimated_price: str = Form(""),
) -> HTMLResponse:
    price_val, price_err = _parse_optional_price(estimated_price)
    if price_err:
        return _render_tab(request, "mercado", error_message=price_err, status_code=422)
    update_grocery_price(item_id, price_val)
    msg = f"Preço atualizado: {format_brl(price_val)}." if price_val is not None else "Preço removido."
    return _render_tab(request, "mercado", toast=msg)


@router.post("/compras/mercado/{item_id}", response_class=HTMLResponse)
def mercado_update(
    request: Request,
    item_id: int,
    name: str = Form(""),
    aisle: str = Form("Mercearia"),
    quantity_label: str = Form("1 un"),
    estimated_price: str = Form(""),
    added_by: str = Form("couple"),
    notes: str = Form(""),
) -> HTMLResponse:
    clean_name = name.strip()
    if not clean_name:
        return _render_tab(request, "mercado", error_message="O nome do item não pode ficar vazio.", status_code=422)
    price_val, price_err = _parse_optional_price(estimated_price)
    if price_err:
        return _render_tab(request, "mercado", error_message=price_err, status_code=422)

    update_grocery_item(
        item_id,
        name=clean_name,
        aisle=aisle,
        quantity_label=quantity_label or "1 un",
        estimated_price=price_val,
        added_by=added_by,
        notes=notes,
    )
    return _render_tab(request, "mercado", toast="Item atualizado.")


@router.delete("/compras/mercado/{item_id}", response_class=HTMLResponse)
def mercado_delete(request: Request, item_id: int) -> HTMLResponse:
    delete_grocery_item(item_id)
    return _render_tab(request, "mercado", toast="Item removido da lista.", toast_level="info")


# =====================================================================
# PRECISAMOS COMPRAR
# =====================================================================

@router.post("/compras/itens", response_class=HTMLResponse)
def shopping_item_create(
    request: Request,
    title: str = Form(""),
    group_kind: str = Form("Casa"),
    owner: str = Form("couple"),
    urgency: str = Form("soon"),
    estimated_price: str = Form(""),
    size_or_spec: str = Form(""),
    store_or_ref: str = Form(""),
    wait_days: str = Form("7"),
    notes: str = Form(""),
    group_filter: str = Form(""),
    owner_filter: str = Form(""),
    urgency_filter: str = Form(""),
    show_closed: str = Form(""),
) -> HTMLResponse:
    closed_flag = show_closed in ("1", "true", "on", "yes")
    clean_title = title.strip()
    if not clean_title:
        return _render_tab(
            request,
            "precisamos",
            group_filter=group_filter,
            owner_filter=owner_filter,
            urgency_filter=urgency_filter,
            show_closed=closed_flag,
            error_message="Informe o nome do item que vocês precisam comprar.",
            status_code=422,
        )
    price_val, price_err = _parse_optional_price(estimated_price)
    if price_err:
        return _render_tab(
            request,
            "precisamos",
            group_filter=group_filter,
            owner_filter=owner_filter,
            urgency_filter=urgency_filter,
            show_closed=closed_flag,
            error_message=price_err,
            status_code=422,
        )
    wait_until, wait_err = _compute_wait_until(urgency, wait_days)
    if wait_err:
        return _render_tab(
            request,
            "precisamos",
            group_filter=group_filter,
            owner_filter=owner_filter,
            urgency_filter=urgency_filter,
            show_closed=closed_flag,
            error_message=wait_err,
            status_code=422,
        )

    create_shopping_item(
        title=clean_title,
        group_kind=group_kind,
        owner=owner,
        urgency=urgency,
        estimated_price=price_val,
        size_or_spec=size_or_spec,
        store_or_ref=store_or_ref,
        wait_until_date=wait_until,
        notes=notes,
    )
    return _render_tab(
        request,
        "precisamos",
        group_filter=group_filter,
        owner_filter=owner_filter,
        urgency_filter=urgency_filter,
        show_closed=closed_flag,
        toast=f"Adicionado: {clean_title}.",
    )


@router.post("/compras/itens/{item_id}/abandon", response_class=HTMLResponse)
def shopping_item_abandon(
    request: Request,
    item_id: int,
    group_filter: str = Form(""),
    owner_filter: str = Form(""),
    urgency_filter: str = Form(""),
    show_closed: str = Form(""),
) -> HTMLResponse:
    set_shopping_item_status(item_id, "abandoned")
    return _render_tab(
        request,
        "precisamos",
        group_filter=group_filter,
        owner_filter=owner_filter,
        urgency_filter=urgency_filter,
        show_closed=show_closed in ("1", "true", "on", "yes"),
        toast="Item marcado como desistido. Economia para o casal.",
        toast_level="info",
    )


@router.post("/compras/itens/{item_id}/reopen", response_class=HTMLResponse)
def shopping_item_reopen(
    request: Request,
    item_id: int,
    group_filter: str = Form(""),
    owner_filter: str = Form(""),
    urgency_filter: str = Form(""),
    show_closed: str = Form(""),
) -> HTMLResponse:
    set_shopping_item_status(item_id, "pending")
    return _render_tab(
        request,
        "precisamos",
        group_filter=group_filter,
        owner_filter=owner_filter,
        urgency_filter=urgency_filter,
        show_closed=show_closed in ("1", "true", "on", "yes"),
        toast="Item reaberto.",
    )


@router.post("/compras/itens/{item_id}", response_class=HTMLResponse)
def shopping_item_update(
    request: Request,
    item_id: int,
    title: str = Form(""),
    group_kind: str = Form("Casa"),
    owner: str = Form("couple"),
    urgency: str = Form("soon"),
    estimated_price: str = Form(""),
    size_or_spec: str = Form(""),
    store_or_ref: str = Form(""),
    wait_days: str = Form(""),
    wait_until_date: str = Form(""),
    notes: str = Form(""),
    group_filter: str = Form(""),
    owner_filter: str = Form(""),
    urgency_filter: str = Form(""),
    show_closed: str = Form(""),
) -> HTMLResponse:
    closed_flag = show_closed in ("1", "true", "on", "yes")
    clean_title = title.strip()
    if not clean_title:
        return _render_tab(
            request,
            "precisamos",
            group_filter=group_filter,
            owner_filter=owner_filter,
            urgency_filter=urgency_filter,
            show_closed=closed_flag,
            error_message="O nome do item não pode ficar vazio.",
            status_code=422,
        )
    price_val, price_err = _parse_optional_price(estimated_price)
    if price_err:
        return _render_tab(
            request,
            "precisamos",
            group_filter=group_filter,
            owner_filter=owner_filter,
            urgency_filter=urgency_filter,
            show_closed=closed_flag,
            error_message=price_err,
            status_code=422,
        )

    final_wait: str | None = None
    if urgency == "cooling":
        if wait_days.strip():
            final_wait, wait_err = _compute_wait_until(urgency, wait_days)
            if wait_err:
                return _render_tab(
                    request,
                    "precisamos",
                    group_filter=group_filter,
                    owner_filter=owner_filter,
                    urgency_filter=urgency_filter,
                    show_closed=closed_flag,
                    error_message=wait_err,
                    status_code=422,
                )
        elif wait_until_date.strip():
            final_wait = wait_until_date.strip()[:10]
        else:
            final_wait = (date.today() + timedelta(days=7)).isoformat()

    update_shopping_item(
        item_id,
        title=clean_title,
        group_kind=group_kind,
        owner=owner,
        urgency=urgency,
        estimated_price=price_val,
        size_or_spec=size_or_spec,
        store_or_ref=store_or_ref,
        wait_until_date=final_wait,
        notes=notes,
    )
    return _render_tab(
        request,
        "precisamos",
        group_filter=group_filter,
        owner_filter=owner_filter,
        urgency_filter=urgency_filter,
        show_closed=closed_flag,
        toast="Item atualizado.",
    )


@router.delete("/compras/itens/{item_id}", response_class=HTMLResponse)
def shopping_item_delete(
    request: Request,
    item_id: int,
    group_filter: str = Query(default=""),
    owner_filter: str = Query(default=""),
    urgency_filter: str = Query(default=""),
    show_closed: str = Query(default=""),
) -> HTMLResponse:
    delete_shopping_item(item_id)
    return _render_tab(
        request,
        "precisamos",
        group_filter=group_filter,
        owner_filter=owner_filter,
        urgency_filter=urgency_filter,
        show_closed=show_closed in ("1", "true", "on", "yes"),
        toast="Item removido.",
        toast_level="info",
    )


# =====================================================================
# DESPENSA
# =====================================================================

@router.post("/compras/despensa", response_class=HTMLResponse)
def despensa_create(
    request: Request,
    name: str = Form(""),
    aisle: str = Form("Mercearia"),
    stock_level: str = Form("ok"),
    min_note: str = Form(""),
) -> HTMLResponse:
    clean_name = name.strip()
    if not clean_name:
        return _render_tab(request, "despensa", error_message="Informe o nome do item da despensa.", status_code=422)
    try:
        create_pantry_item(name=clean_name, aisle=aisle, stock_level=stock_level, min_note=min_note)
    except sqlite3.IntegrityError:
        return _render_tab(
            request,
            "despensa",
            error_message=f"'{clean_name}' já está na despensa.",
            status_code=422,
        )
    return _render_tab(request, "despensa", toast=f"Adicionado na despensa: {clean_name}.")


@router.post("/compras/despensa/{item_id}/level", response_class=HTMLResponse)
def despensa_set_level(
    request: Request,
    item_id: int,
    stock_level: str = Form("ok"),
) -> HTMLResponse:
    set_pantry_stock_level(item_id, stock_level)
    labels_lvl = {"ok": "Tem", "low": "Acabando", "out": "Acabou"}
    return _render_tab(request, "despensa", toast=f"Estoque: {labels_lvl.get(stock_level, 'atualizado')}.")


@router.post("/compras/despensa/{item_id}/to-grocery", response_class=HTMLResponse)
def despensa_to_grocery(request: Request, item_id: int) -> HTMLResponse:
    status_code, name = send_pantry_to_grocery(item_id)
    if status_code == "added":
        return _render_tab(request, "despensa", toast=f"{name} enviado para o Mercado.")
    if status_code == "duplicate":
        return _render_tab(request, "despensa", toast=f"{name} já está na lista de Mercado.", toast_level="info")
    return _render_tab(request, "despensa", error_message="Item não encontrado na despensa.", status_code=422)


@router.post("/compras/despensa/{item_id}", response_class=HTMLResponse)
def despensa_update(
    request: Request,
    item_id: int,
    name: str = Form(""),
    aisle: str = Form("Mercearia"),
    stock_level: str = Form("ok"),
    min_note: str = Form(""),
) -> HTMLResponse:
    clean_name = name.strip()
    if not clean_name:
        return _render_tab(request, "despensa", error_message="O nome do item não pode ficar vazio.", status_code=422)
    try:
        update_pantry_item(item_id, name=clean_name, aisle=aisle, stock_level=stock_level, min_note=min_note)
    except sqlite3.IntegrityError:
        return _render_tab(
            request,
            "despensa",
            error_message=f"Já existe outro item chamado '{clean_name}'.",
            status_code=422,
        )
    return _render_tab(request, "despensa", toast="Item da despensa atualizado.")


@router.delete("/compras/despensa/{item_id}", response_class=HTMLResponse)
def despensa_delete(request: Request, item_id: int) -> HTMLResponse:
    delete_pantry_item(item_id)
    return _render_tab(request, "despensa", toast="Item removido da despensa.", toast_level="info")


# =====================================================================
# MEDIDAS
# =====================================================================

@router.post("/compras/medidas", response_class=HTMLResponse)
def medidas_create(
    request: Request,
    scope: str = Form("home"),
    label: str = Form(""),
    value_text: str = Form(""),
    notes: str = Form(""),
) -> HTMLResponse:
    clean_label = label.strip()
    clean_val = value_text.strip()
    if not clean_label or not clean_val:
        return _render_tab(
            request,
            "despensa",
            error_message="Informe o nome da medida e o valor.",
            status_code=422,
        )
    create_measurement(scope=scope, label=clean_label, value_text=clean_val, notes=notes)
    return _render_tab(request, "despensa", toast=f"Medida salva: {clean_label}.")


@router.post("/compras/medidas/{item_id}", response_class=HTMLResponse)
def medidas_update(
    request: Request,
    item_id: int,
    scope: str = Form("home"),
    label: str = Form(""),
    value_text: str = Form(""),
    notes: str = Form(""),
) -> HTMLResponse:
    clean_label = label.strip()
    clean_val = value_text.strip()
    if not clean_label or not clean_val:
        return _render_tab(
            request,
            "despensa",
            error_message="Nome e valor da medida são obrigatórios.",
            status_code=422,
        )
    update_measurement(item_id, scope=scope, label=clean_label, value_text=clean_val, notes=notes)
    return _render_tab(request, "despensa", toast="Medida atualizada.")


@router.delete("/compras/medidas/{item_id}", response_class=HTMLResponse)
def medidas_delete(request: Request, item_id: int) -> HTMLResponse:
    delete_measurement(item_id)
    return _render_tab(request, "despensa", toast="Medida removida.", toast_level="info")
