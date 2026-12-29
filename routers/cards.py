from __future__ import annotations

import sqlite3
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any
from urllib.parse import urlencode

from fastapi import APIRouter, Form, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from core import config
from repositories.cards import create_card, delete_card, get_card, update_card
from repositories.categories import ensure_category
from repositories.connection import db_session
from repositories.seasonal import (
    compute_seasonal_summary,
    create_seasonal_event,
    delete_seasonal_event,
    get_seasonal_event,
    update_seasonal_event,
)
from repositories.tags import (
    create_entry_template,
    create_tag,
    delete_entry_template,
    delete_tag,
    fetch_tag_totals,
    list_entry_templates,
)
from routers.web import build_shell_context, templates
from services.cards import anticipate_installments, compute_cards_dashboard, pay_statement
from services.forecast import VALID_HORIZONS, VALID_SCENARIOS, build_cashflow_projection
from services.formatting import (
    MONTH_RE,
    money_decimal,
    parse_brl_amount,
    shift_month,
    valid_month,
)
from services.undo import make_toast_header

router = APIRouter()

_VALID_OWNERS = ("p1", "p2", "couple")
_VALID_CARD_COLORS = ("green", "rose", "red")
_VALID_TAG_COLORS = ("green", "rose", "red", "amber")
_VALID_KINDS = ("income", "expense")
_VALID_BATCH_ACTIONS = (
    "mark_done",
    "set_paid_by",
    "move_category",
    "readjust_pct",
    "duplicate_prev_var",
)


def _normalize_days(raw: int | str | None) -> int:
    try:
        val = int(raw or 90)
    except (ValueError, TypeError):
        return 90
    return val if val in VALID_HORIZONS else 90


def _normalize_scenario(raw: str | None) -> str:
    text = (raw or "real").strip().lower()
    return text if text in VALID_SCENARIOS else "real"


def _fluxo_url(month: str, days: int = 90, scenario: str = "real") -> str:
    params = urlencode(
        {
            "month": valid_month(month),
            "days": _normalize_days(days),
            "scenario": _normalize_scenario(scenario),
        }
    )
    return f"/financas/fluxo?{params}"


def _build_fluxo_context(
    month: str,
    days: int = 90,
    scenario: str = "real",
    *,
    error_message: str = "",
) -> dict[str, Any]:
    target_month = valid_month(month)
    horizon = _normalize_days(days)
    scen = _normalize_scenario(scenario)
    ctx = build_shell_context("financas", month=target_month)
    ctx["financas_subtab"] = "fluxo"
    ctx["days"] = horizon
    ctx["scenario"] = scen
    ctx["forecast"] = build_cashflow_projection(days=horizon, scenario=scen)
    ctx["cards"] = compute_cards_dashboard(target_month)
    with db_session() as conn:
        ctx["seasonal"] = compute_seasonal_summary(conn)
        ctx["tags"] = fetch_tag_totals(conn)
        ctx["entry_templates"] = list_entry_templates(conn)
    ctx["error_message"] = error_message
    return ctx


def _render_fluxo_error(
    request: Request,
    month: str,
    days: int,
    scenario: str,
    message: str,
) -> HTMLResponse:
    ctx = _build_fluxo_context(month, days, scenario, error_message=message)
    headers: dict[str, str] = {"HX-Trigger": make_toast_header(message, level="error")}
    if request.headers.get("hx-target") == "dialog-content":
        headers["HX-Retarget"] = "#dialog-content"
        headers["HX-Reswap"] = "innerHTML"
    return templates.TemplateResponse(
        request,
        "financas/fluxo.html",
        ctx,
        status_code=422,
        headers=headers,
    )


def _success_response(
    request: Request,
    month: str,
    days: int,
    scenario: str,
    toast_msg: str,
) -> HTMLResponse | RedirectResponse:
    dest = _fluxo_url(month, days, scenario)
    if request.headers.get("hx-request") == "true":
        return HTMLResponse(
            "",
            headers={
                "HX-Redirect": dest,
                "HX-Trigger": make_toast_header(toast_msg, level="ok"),
            },
        )
    return RedirectResponse(url=dest, status_code=303)


def _render_chart_card_html(month: str, days: int, scenario: str) -> str:
    target_month = valid_month(month)
    horizon = _normalize_days(days)
    scen = _normalize_scenario(scenario)
    forecast = build_cashflow_projection(days=horizon, scenario=scen)
    src = (config.TEMPLATES_DIR / "financas" / "fluxo.html").read_text(encoding="utf-8")
    start_marker = "{% macro fluxo_chart_card"
    end_marker = "{%- endmacro %}"
    s_idx = src.index(start_marker)
    e_idx = src.index(end_marker, s_idx) + len(end_marker)
    macro_src = src[s_idx:e_idx]
    tpl = templates.env.from_string(
        f"{macro_src}\n{{{{ fluxo_chart_card(forecast, month, days, scenario) }}}}"
    )
    return tpl.render(
        forecast=forecast,
        month=target_month,
        days=horizon,
        scenario=scen,
    )


def _parse_int_in_range(raw: str | int, lo: int, hi: int) -> int | None:
    try:
        val = int(str(raw).strip())
    except (ValueError, TypeError):
        return None
    return val if lo <= val <= hi else None


def _parse_optional_amount(raw: str, *, allow_zero: bool = True) -> tuple[bool, Decimal]:
    text = (raw or "").strip()
    if not text:
        return True, Decimal("0.00")
    dec = parse_brl_amount(text, allow_zero=allow_zero)
    if dec is None:
        return False, Decimal("0.00")
    return True, dec


# ---------------------------------------------------------------------------
# Pagina principal e grafico parcial
# ---------------------------------------------------------------------------


@router.get("/financas/fluxo", response_class=HTMLResponse)
def fluxo_page(
    request: Request,
    month: str | None = Query(default=None),
    days: int = Query(default=90),
    scenario: str = Query(default="real"),
) -> HTMLResponse:
    ctx = _build_fluxo_context(month or "", days=days, scenario=scenario)
    return templates.TemplateResponse(request, "financas/fluxo.html", ctx)


@router.get("/fluxo/chart", response_class=HTMLResponse)
def fluxo_chart_partial(
    month: str | None = Query(default=None),
    days: int = Query(default=90),
    scenario: str = Query(default="real"),
) -> HTMLResponse:
    html = _render_chart_card_html(month or "", days=days, scenario=scenario)
    return HTMLResponse(html)


# ---------------------------------------------------------------------------
# Cartoes de credito
# ---------------------------------------------------------------------------


@router.post("/cards", response_class=HTMLResponse)
def create_card_route(
    request: Request,
    name: str = Form(""),
    owner: str = Form("couple"),
    closing_day: str = Form("15"),
    due_day: str = Form("22"),
    credit_limit: str = Form("0"),
    color_key: str = Form("rose"),
    is_active: str = Form("1"),
    month: str = Form(""),
    days: int = Form(90),
    scenario: str = Form("real"),
):
    clean_name = name.strip()[:60]
    if not clean_name:
        return _render_fluxo_error(request, month, days, scenario, "Informe o nome do cartão.")
    c_day = _parse_int_in_range(closing_day, 1, 31)
    d_day = _parse_int_in_range(due_day, 1, 31)
    if c_day is None or d_day is None:
        return _render_fluxo_error(request, month, days, scenario, "Fechamento e vencimento devem estar entre 1 e 31.")
    ok_lim, lim_dec = _parse_optional_amount(credit_limit, allow_zero=True)
    if not ok_lim:
        return _render_fluxo_error(request, month, days, scenario, "Limite inválido. Use formato ex: 5.000,00.")
    clean_owner = owner if owner in _VALID_OWNERS else "couple"
    clean_color = color_key if color_key in _VALID_CARD_COLORS else "rose"
    active_flag = str(is_active).strip().lower() not in ("0", "false", "no", "off")
    try:
        create_card(
            name=clean_name,
            owner=clean_owner,
            closing_day=c_day,
            due_day=d_day,
            credit_limit=float(lim_dec),
            color_key=clean_color,
            is_active=active_flag,
        )
    except sqlite3.IntegrityError:
        return _render_fluxo_error(request, month, days, scenario, "Já existe um cartão com esse nome.")
    return _success_response(request, month, days, scenario, f"Cartão {clean_name} adicionado.")


@router.post("/cards/{card_id}", response_class=HTMLResponse)
def update_card_route(
    request: Request,
    card_id: int,
    name: str = Form(""),
    owner: str = Form("couple"),
    closing_day: str = Form("15"),
    due_day: str = Form("22"),
    credit_limit: str = Form("0"),
    color_key: str = Form("rose"),
    is_active: str = Form("1"),
    month: str = Form(""),
    days: int = Form(90),
    scenario: str = Form("real"),
):
    clean_name = name.strip()[:60]
    if not clean_name:
        return _render_fluxo_error(request, month, days, scenario, "Informe o nome do cartão.")
    c_day = _parse_int_in_range(closing_day, 1, 31)
    d_day = _parse_int_in_range(due_day, 1, 31)
    if c_day is None or d_day is None:
        return _render_fluxo_error(request, month, days, scenario, "Fechamento e vencimento devem estar entre 1 e 31.")
    ok_lim, lim_dec = _parse_optional_amount(credit_limit, allow_zero=True)
    if not ok_lim:
        return _render_fluxo_error(request, month, days, scenario, "Limite inválido. Use formato ex: 5.000,00.")
    clean_owner = owner if owner in _VALID_OWNERS else "couple"
    clean_color = color_key if color_key in _VALID_CARD_COLORS else "rose"
    active_flag = str(is_active).strip().lower() not in ("0", "false", "no", "off")
    try:
        updated = update_card(
            card_id,
            name=clean_name,
            owner=clean_owner,
            closing_day=c_day,
            due_day=d_day,
            credit_limit=float(lim_dec),
            color_key=clean_color,
            is_active=active_flag,
        )
    except sqlite3.IntegrityError:
        return _render_fluxo_error(request, month, days, scenario, "Já existe outro cartão com esse nome.")
    if not updated:
        return _render_fluxo_error(request, month, days, scenario, "Cartão não encontrado.")
    return _success_response(request, month, days, scenario, f"Cartão {clean_name} atualizado.")


@router.delete("/cards/{card_id}", response_class=HTMLResponse)
def delete_card_route(
    request: Request,
    card_id: int,
    month: str = Query(default=""),
    days: int = Query(default=90),
    scenario: str = Query(default="real"),
):
    deleted = delete_card(card_id)
    if not deleted:
        return _render_fluxo_error(request, month, days, scenario, "Cartão não encontrado.")
    return _success_response(request, month, days, scenario, "Cartão removido.")


@router.post("/cards/{card_id}/pay-statement", response_class=HTMLResponse)
def pay_statement_route(
    request: Request,
    card_id: int,
    month: str = Form(""),
    paid_amount: str = Form(""),
    partial: str = Form(""),
    days: int = Form(90),
    scenario: str = Form("real"),
):
    target_month = valid_month(month)
    is_partial = str(partial).strip().lower() in ("1", "true", "yes", "on")
    amount_val: Decimal | None = None
    if paid_amount.strip():
        parsed = parse_brl_amount(paid_amount, allow_zero=True)
        if parsed is None:
            return _render_fluxo_error(request, target_month, days, scenario, "Valor de pagamento inválido.")
        amount_val = parsed
    res = pay_statement(card_id, target_month, paid_amount=amount_val, partial=is_partial)
    if not res.get("ok"):
        return _render_fluxo_error(request, target_month, days, scenario, str(res.get("error") or "Erro ao pagar fatura."))
    label = "Pagamento parcial registrado." if is_partial else "Fatura marcada como paga."
    return _success_response(request, target_month, days, scenario, label)


@router.post("/cards/{card_id}/anticipate", response_class=HTMLResponse)
def anticipate_route(
    request: Request,
    card_id: int,
    entry_id: str = Form(""),
    target_month: str = Form(""),
    discount_amount: str = Form("0"),
    month: str = Form(""),
    days: int = Form(90),
    scenario: str = Form("real"),
):
    ref_month = valid_month(month or target_month)
    try:
        eid = int(entry_id)
    except (ValueError, TypeError):
        return _render_fluxo_error(request, ref_month, days, scenario, "Selecione um lançamento parcelado válido.")
    if not MONTH_RE.match(target_month.strip()):
        return _render_fluxo_error(request, ref_month, days, scenario, "Informe um mês válido para antecipar.")
    ok_disc, disc_dec = _parse_optional_amount(discount_amount, allow_zero=True)
    if not ok_disc:
        return _render_fluxo_error(request, ref_month, days, scenario, "Valor de desconto inválido.")
    with db_session() as conn:
        card = get_card(conn, card_id)
        if not card:
            return _render_fluxo_error(request, ref_month, days, scenario, "Cartão não encontrado.")
        entry_row = conn.execute(
            "SELECT card_id, card_name FROM entries WHERE id = ?",
            (eid,),
        ).fetchone()
        if not entry_row:
            return _render_fluxo_error(request, ref_month, days, scenario, "Lançamento não encontrado.")
        belongs = (entry_row["card_id"] == card_id) or (
            entry_row["card_id"] is None
            and (entry_row["card_name"] or "").strip().lower() == str(card["name"]).strip().lower()
        )
        if not belongs:
            return _render_fluxo_error(request, ref_month, days, scenario, "Esse lançamento não pertence a este cartão.")
    res = anticipate_installments(eid, target_month.strip(), discount_amount=disc_dec)
    if not res.get("ok"):
        return _render_fluxo_error(request, ref_month, days, scenario, str(res.get("error") or "Erro ao antecipar parcelas."))
    return _success_response(
        request,
        ref_month,
        days,
        scenario,
        f"Antecipação concluída ({res['installments_closed']} parcelas encerradas).",
    )


# ---------------------------------------------------------------------------
# Eventos sazonais
# ---------------------------------------------------------------------------


@router.post("/seasonal", response_class=HTMLResponse)
def create_seasonal_route(
    request: Request,
    kind: str = Form("expense"),
    title: str = Form(""),
    category: str = Form("Outros"),
    owner: str = Form("couple"),
    annual_amount: str = Form(""),
    due_month_num: str = Form("1"),
    auto_provision: str = Form(""),
    is_active: str = Form("1"),
    notes: str = Form(""),
    month: str = Form(""),
    days: int = Form(90),
    scenario: str = Form("real"),
):
    clean_title = title.strip()[:80]
    if not clean_title:
        return _render_fluxo_error(request, month, days, scenario, "Informe o título do evento sazonal.")
    ok_amt, amt_dec = _parse_optional_amount(annual_amount, allow_zero=False)
    if not ok_amt or amt_dec <= Decimal("0.00"):
        return _render_fluxo_error(request, month, days, scenario, "Informe um valor anual maior que zero.")
    m_num = _parse_int_in_range(due_month_num, 1, 12)
    if m_num is None:
        return _render_fluxo_error(request, month, days, scenario, "Escolha um mês entre 1 e 12.")
    clean_kind = kind if kind in _VALID_KINDS else "expense"
    clean_owner = owner if owner in _VALID_OWNERS else "couple"
    prov_flag = str(auto_provision).strip().lower() in ("1", "true", "yes", "on")
    active_flag = str(is_active).strip().lower() not in ("0", "false", "no", "off")
    create_seasonal_event(
        kind=clean_kind,
        title=clean_title,
        category=category,
        owner=clean_owner,
        annual_amount=amt_dec,
        due_month_num=m_num,
        auto_provision=prov_flag if clean_kind == "expense" else False,
        is_active=active_flag,
        notes=notes,
    )
    return _success_response(request, month, days, scenario, f"Evento {clean_title} adicionado.")


@router.post("/seasonal/{event_id}", response_class=HTMLResponse)
def update_seasonal_route(
    request: Request,
    event_id: int,
    kind: str = Form("expense"),
    title: str = Form(""),
    category: str = Form("Outros"),
    owner: str = Form("couple"),
    annual_amount: str = Form(""),
    due_month_num: str = Form("1"),
    auto_provision: str = Form(""),
    is_active: str = Form("1"),
    notes: str = Form(""),
    month: str = Form(""),
    days: int = Form(90),
    scenario: str = Form("real"),
):
    with db_session() as conn:
        existing = get_seasonal_event(conn, event_id)
    if not existing:
        return _render_fluxo_error(request, month, days, scenario, "Evento sazonal não encontrado.")
    clean_title = title.strip()[:80]
    if not clean_title:
        return _render_fluxo_error(request, month, days, scenario, "Informe o título do evento sazonal.")
    ok_amt, amt_dec = _parse_optional_amount(annual_amount, allow_zero=False)
    if not ok_amt or amt_dec <= Decimal("0.00"):
        return _render_fluxo_error(request, month, days, scenario, "Informe um valor anual maior que zero.")
    m_num = _parse_int_in_range(due_month_num, 1, 12)
    if m_num is None:
        return _render_fluxo_error(request, month, days, scenario, "Escolha um mês entre 1 e 12.")
    clean_kind = kind if kind in _VALID_KINDS else "expense"
    clean_owner = owner if owner in _VALID_OWNERS else "couple"
    prov_flag = str(auto_provision).strip().lower() in ("1", "true", "yes", "on")
    active_flag = str(is_active).strip().lower() not in ("0", "false", "no", "off")
    update_seasonal_event(
        event_id,
        kind=clean_kind,
        title=clean_title,
        category=category,
        owner=clean_owner,
        annual_amount=amt_dec,
        due_month_num=m_num,
        auto_provision=prov_flag if clean_kind == "expense" else False,
        is_active=active_flag,
        notes=notes,
    )
    return _success_response(request, month, days, scenario, f"Evento {clean_title} atualizado.")


@router.delete("/seasonal/{event_id}", response_class=HTMLResponse)
def delete_seasonal_route(
    request: Request,
    event_id: int,
    month: str = Query(default=""),
    days: int = Query(default=90),
    scenario: str = Query(default="real"),
):
    deleted = delete_seasonal_event(event_id)
    if not deleted:
        return _render_fluxo_error(request, month, days, scenario, "Evento sazonal não encontrado.")
    return _success_response(request, month, days, scenario, "Evento sazonal removido.")


# ---------------------------------------------------------------------------
# Tags e modelos rapidos
# ---------------------------------------------------------------------------


@router.post("/tags", response_class=HTMLResponse)
def create_tag_route(
    request: Request,
    name: str = Form(""),
    color_key: str = Form("rose"),
    month: str = Form(""),
    days: int = Form(90),
    scenario: str = Form("real"),
):
    clean_name = name.strip().lstrip("#").strip()[:32]
    if not clean_name:
        return _render_fluxo_error(request, month, days, scenario, "Informe um nome para a tag.")
    clean_color = color_key if color_key in _VALID_TAG_COLORS else "rose"
    create_tag(clean_name, clean_color)
    return _success_response(request, month, days, scenario, f"Tag #{clean_name} salva.")


@router.delete("/tags/{tag_id}", response_class=HTMLResponse)
def delete_tag_route(
    request: Request,
    tag_id: int,
    month: str = Query(default=""),
    days: int = Query(default=90),
    scenario: str = Query(default="real"),
):
    deleted = delete_tag(tag_id)
    if not deleted:
        return _render_fluxo_error(request, month, days, scenario, "Tag não encontrada.")
    return _success_response(request, month, days, scenario, "Tag removida.")


@router.post("/templates", response_class=HTMLResponse)
def create_template_route(
    request: Request,
    label: str = Form(""),
    kind: str = Form("expense"),
    title: str = Form(""),
    category: str = Form("Outros"),
    owner: str = Form("couple"),
    default_amount: str = Form(""),
    payment_method: str = Form("normal"),
    card_name: str = Form(""),
    default_paid_by: str = Form(""),
    month: str = Form(""),
    days: int = Form(90),
    scenario: str = Form("real"),
):
    clean_label = label.strip()[:48]
    if not clean_label:
        return _render_fluxo_error(request, month, days, scenario, "Informe o rótulo do modelo.")
    amt_val: Decimal | None = None
    if default_amount.strip():
        parsed = parse_brl_amount(default_amount, allow_zero=False)
        if parsed is None:
            return _render_fluxo_error(request, month, days, scenario, "Valor padrão inválido.")
        amt_val = parsed
    try:
        create_entry_template(
            label=clean_label,
            kind=kind if kind in _VALID_KINDS else "expense",
            title=title.strip() or clean_label,
            category=category,
            owner=owner if owner in _VALID_OWNERS else "couple",
            default_amount=amt_val,
            payment_method=payment_method,
            card_name=card_name,
            default_paid_by=default_paid_by if default_paid_by in _VALID_OWNERS else None,
        )
    except sqlite3.IntegrityError:
        return _render_fluxo_error(request, month, days, scenario, "Já existe um modelo com esse rótulo.")
    return _success_response(request, month, days, scenario, f"Modelo {clean_label} criado.")


@router.delete("/templates/{tpl_id}", response_class=HTMLResponse)
def delete_template_route(
    request: Request,
    tpl_id: int,
    month: str = Query(default=""),
    days: int = Query(default=90),
    scenario: str = Query(default="real"),
):
    deleted = delete_entry_template(tpl_id)
    if not deleted:
        return _render_fluxo_error(request, month, days, scenario, "Modelo não encontrado.")
    return _success_response(request, month, days, scenario, "Modelo removido.")


# ---------------------------------------------------------------------------
# Acoes em lote sobre lancamentos
# ---------------------------------------------------------------------------


def _parse_entry_ids(raw_ids: list[str]) -> list[int]:
    out: list[int] = []
    seen: set[int] = set()
    for item in raw_ids:
        for part in str(item).replace(";", ",").split(","):
            s = part.strip()
            if not s:
                continue
            try:
                eid = int(s)
            except ValueError:
                continue
            if eid > 0 and eid not in seen:
                seen.add(eid)
                out.append(eid)
    return out


@router.post("/entries/batch")
async def entries_batch_route(request: Request):
    form = await request.form()
    action = str(form.get("action") or "").strip()
    month = valid_month(str(form.get("month") or ""))
    raw_ids = [str(v) for v in form.getlist("entry_ids")]
    if not raw_ids and form.get("entry_ids_csv"):
        raw_ids = [str(form.get("entry_ids_csv"))]
    entry_ids = _parse_entry_ids(raw_ids)
    value = str(form.get("value") or "").strip()
    paid_by = str(form.get("paid_by") or value).strip()
    category = str(form.get("category") or value).strip()[:40]
    pct_raw = str(form.get("pct") or value).strip()
    scope = str(form.get("scope") or "entry").strip()

    if action not in _VALID_BATCH_ACTIONS:
        return JSONResponse({"ok": False, "error": "Ação em lote inválida."}, status_code=422)

    affected = 0
    with db_session() as conn:
        if action == "duplicate_prev_var":
            prev_m = shift_month(month, -1)
            prev_rows = conn.execute(
                """
                SELECT e.*
                FROM entries e
                LEFT JOIN entry_months em ON em.entry_id = e.id AND em.month = ?
                WHERE e.kind = 'expense'
                  AND e.is_recurring = 0
                  AND e.start_month = ?
                  AND COALESCE(em.is_skipped, 0) = 0
                """,
                (prev_m, prev_m),
            ).fetchall()
            for r in prev_rows:
                exists = conn.execute(
                    """
                    SELECT 1 FROM entries
                    WHERE kind = 'expense' AND is_recurring = 0 AND start_month = ?
                      AND LOWER(title) = LOWER(?) AND ABS(amount - ?) < 0.01
                    """,
                    (month, r["title"], float(r["amount"])),
                ).fetchone()
                if exists:
                    continue
                conn.execute(
                    """
                    INSERT INTO entries (
                        kind, title, category, category_id, owner, amount, due_day,
                        is_recurring, start_month, end_month, notes,
                        payment_method, card_name, card_id, installment_total,
                        default_paid_by, split_override_p1_pct, purchase_date
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, NULL, ?, ?, ?, ?, NULL, ?, ?, NULL)
                    """,
                    (
                        r["kind"],
                        r["title"],
                        r["category"],
                        r["category_id"],
                        r["owner"],
                        float(money_decimal(r["amount"])),
                        int(r["due_day"]),
                        month,
                        r["notes"],
                        r["payment_method"],
                        r["card_name"],
                        r["card_id"],
                        r["default_paid_by"],
                        r["split_override_p1_pct"],
                    ),
                )
                affected += 1

        elif not entry_ids:
            return JSONResponse({"ok": False, "error": "Nenhum lançamento selecionado."}, status_code=422)

        elif action == "mark_done":
            for eid in entry_ids:
                exists = conn.execute("SELECT 1 FROM entries WHERE id = ?", (eid,)).fetchone()
                if not exists:
                    continue
                conn.execute(
                    """
                    INSERT INTO entry_months (entry_id, month, is_done, is_skipped)
                    VALUES (?, ?, 1, 0)
                    ON CONFLICT(entry_id, month) DO UPDATE SET is_done = 1, is_skipped = 0
                    """,
                    (eid, month),
                )
                affected += 1

        elif action == "set_paid_by":
            if paid_by not in _VALID_OWNERS:
                return JSONResponse({"ok": False, "error": "Pagador inválido (use p1, p2 ou couple)."}, status_code=422)
            for eid in entry_ids:
                exists = conn.execute("SELECT 1 FROM entries WHERE id = ?", (eid,)).fetchone()
                if not exists:
                    continue
                conn.execute(
                    """
                    INSERT INTO entry_months (entry_id, month, is_done, is_skipped, paid_by)
                    VALUES (?, ?, 0, 0, ?)
                    ON CONFLICT(entry_id, month) DO UPDATE SET paid_by = excluded.paid_by
                    """,
                    (eid, month, paid_by),
                )
                affected += 1

        elif action == "move_category":
            if not category:
                return JSONResponse({"ok": False, "error": "Informe a nova categoria."}, status_code=422)
            for eid in entry_ids:
                row = conn.execute("SELECT kind FROM entries WHERE id = ?", (eid,)).fetchone()
                if not row:
                    continue
                cat_id = ensure_category(conn, category) if row["kind"] == "expense" else None
                conn.execute(
                    "UPDATE entries SET category = ?, category_id = ? WHERE id = ?",
                    (category, cat_id, eid),
                )
                affected += 1

        elif action == "readjust_pct":
            cleaned_pct = pct_raw.replace("%", "").replace(",", ".").strip()
            try:
                pct_dec = Decimal(cleaned_pct)
            except (InvalidOperation, ValueError):
                return JSONResponse({"ok": False, "error": "Percentual de reajuste inválido."}, status_code=422)
            if not pct_dec.is_finite() or pct_dec < Decimal("-90") or pct_dec > Decimal("500"):
                return JSONResponse({"ok": False, "error": "Percentual deve estar entre -90 e 500."}, status_code=422)
            factor = Decimal("1") + (pct_dec / Decimal("100"))
            for eid in entry_ids:
                row = conn.execute("SELECT amount FROM entries WHERE id = ?", (eid,)).fetchone()
                if not row:
                    continue
                new_amt = (money_decimal(row["amount"]) * factor).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                if new_amt <= Decimal("0.00"):
                    new_amt = Decimal("0.01")
                if scope == "month":
                    conn.execute(
                        """
                        INSERT INTO entry_months (entry_id, month, is_done, is_skipped, actual_amount)
                        VALUES (?, ?, 0, 0, ?)
                        ON CONFLICT(entry_id, month) DO UPDATE SET actual_amount = excluded.actual_amount
                        """,
                        (eid, month, float(new_amt)),
                    )
                else:
                    conn.execute(
                        "UPDATE entries SET amount = ? WHERE id = ?",
                        (float(new_amt), eid),
                    )
                affected += 1

    msg = f"Ação aplicada em {affected} lançamento(s)."
    if request.headers.get("hx-request") == "true":
        return HTMLResponse(
            "",
            headers={
                "HX-Trigger": make_toast_header(msg, level="ok"),
            },
        )
    return JSONResponse({"ok": True, "action": action, "month": month, "affected": affected, "message": msg})
