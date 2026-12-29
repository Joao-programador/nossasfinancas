from __future__ import annotations

import html
import re
import sqlite3
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from fastapi import APIRouter, Form, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from repositories.connection import db_session
from repositories.wealth import (
    WealthValidationError,
    create_account,
    create_debt,
    create_investment,
    create_transfer,
    delete_account,
    delete_debt,
    delete_investment,
    delete_transfer,
    fetch_debt,
    reconcile_account,
    record_debt_amortization,
    update_account,
    update_debt,
    update_investment,
    upsert_investment_snapshot,
)
from routers.web import build_shell_context, templates
from services.formatting import format_brl, money_decimal, parse_brl_amount, valid_month
from services.undo import make_toast_header
from services.wealth import build_patrimonio_context, simulate_debt_amortization

router = APIRouter()

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _parse_signed_brl(raw: str | None) -> Decimal | None:
    if raw is None:
        return None
    text = raw.strip()
    if not text:
        return None
    is_neg = text.startswith("-")
    unsigned = text[1:].strip() if (is_neg or text.startswith("+")) else text
    val = parse_brl_amount(unsigned, allow_zero=True)
    if val is None:
        return None
    return (-val if is_neg else val).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _parse_rate_decimal(raw: str | None, *, max_val: Decimal = Decimal("999.99")) -> Decimal | None:
    if raw is None:
        return Decimal("0")
    cleaned = raw.strip().replace("%", "").replace(" ", "").replace("\u00a0", "").replace(",", ".")
    if not cleaned:
        return Decimal("0")
    try:
        dec = Decimal(cleaned)
    except InvalidOperation:
        return None
    if not dec.is_finite() or dec < Decimal("0") or dec > max_val:
        return None
    return dec.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def _parse_optional_int(raw: str | None) -> int | None:
    text = (raw or "").strip()
    if not text:
        return None
    try:
        return int(text)
    except ValueError:
        return None


def _parse_checkbox(raw: str | None) -> bool:
    return (raw or "").strip().lower() in ("1", "true", "on", "yes", "sim")


def _safe_date(raw: str | None) -> str:
    text = (raw or "").strip()[:10]
    if _DATE_RE.match(text):
        return text
    return date.today().isoformat()


def _is_htmx(request: Request) -> bool:
    return request.headers.get("hx-request") == "true"


def _render_patrimonio(
    request: Request,
    month: str,
    *,
    error_msg: str = "",
    status_code: int = 200,
    toast_msg: str = "",
    toast_level: str = "ok",
    fi_params: dict[str, Any] | None = None,
) -> HTMLResponse:
    m = valid_month(month)
    shell = build_shell_context("financas", month=m, show_month_nav=False)
    data = build_patrimonio_context(m, fi_params=fi_params, error_msg=error_msg)
    ctx = {**shell, **data}
    resp = templates.TemplateResponse(request, "financas/patrimonio.html", ctx, status_code=status_code)
    if toast_msg:
        resp.headers["HX-Trigger"] = make_toast_header(toast_msg, level=toast_level)
    return resp


def _handle_result(
    request: Request,
    month: str,
    toast_msg: str,
    *,
    toast_level: str = "ok",
) -> HTMLResponse | RedirectResponse:
    m = valid_month(month)
    if _is_htmx(request):
        return _render_patrimonio(request, m, toast_msg=toast_msg, toast_level=toast_level)
    return RedirectResponse(url=f"/financas/patrimonio?month={m}", status_code=303)


def _handle_error(request: Request, month: str, message: str) -> HTMLResponse:
    if _is_htmx(request) and request.headers.get("hx-target") == "dialog-content":
        safe = html.escape(message)
        body = (
            '<div class="modal-head">'
            '<h2 id="dialog-title" class="modal-title">Verifique os dados</h2>'
            '</div>'
            f'<div class="error-banner" role="alert"><span>{safe}</span></div>'
        )
        return HTMLResponse(
            body,
            status_code=422,
            headers={
                "HX-Retarget": "#dialog-content",
                "HX-Reswap": "innerHTML",
            },
        )
    return _render_patrimonio(
        request,
        month,
        error_msg=message,
        status_code=422,
        toast_msg=message,
        toast_level="error",
    )


def _render_simulation_snippet(debt: dict[str, Any], sim: dict[str, Any]) -> str:
    title = html.escape(str(debt.get("title") or "Dívida"))
    sys_label = html.escape(str(sim["system_label"]))
    mode = sim["mode"]
    monthly_pct = f"{sim['monthly_rate_pct']:.4f}".replace(".", ",")
    annual_pct = f"{sim['annual_rate_pct']:.2f}".replace(".", ",")
    t_cmp = sim["term_comparison"]
    i_cmp = sim["installment_comparison"]
    svg = sim["svg_curve"]

    term_active = " is-selected" if mode == "term" else ""
    inst_active = " is-selected" if mode == "installment" else ""

    return f"""
<div class="wealth-sim-result" role="region" aria-label="Resultado da simulação de {title}">
  <div class="wealth-sim-head">
    <strong>Simulação: {title} ({sys_label})</strong>
    <span class="text-muted tabular" style="font-size:0.78rem;">
      Taxa {annual_pct}% a.a. ({monthly_pct}% a.m. efetiva) | Aporte extra: <span class="money-mask">{format_brl(sim["extra_amount"])}</span>
    </span>
  </div>
  <div class="wealth-sim-grid">
    <div class="wealth-sim-card{term_active}">
      <div class="wealth-sim-card-title">Reduzir Prazo</div>
      <div class="wealth-sim-row tabular">
        <span>Parcela atual</span>
        <span class="money-mask">{format_brl(sim["current_installment"])}</span>
      </div>
      <div class="wealth-sim-row tabular">
        <span>Nova 1a parcela</span>
        <span class="money-mask">{format_brl(t_cmp["new_installment"])}</span>
      </div>
      <div class="wealth-sim-row tabular">
        <span>Prazo</span>
        <strong>{t_cmp["new_months"]} meses ({t_cmp["months_saved"]} a menos)</strong>
      </div>
      <div class="wealth-sim-row tabular">
        <span>Juros economizados</span>
        <strong class="text-green money-mask">{format_brl(t_cmp["interest_saved"])}</strong>
      </div>
    </div>
    <div class="wealth-sim-card{inst_active}">
      <div class="wealth-sim-card-title">Reduzir Parcela</div>
      <div class="wealth-sim-row tabular">
        <span>Parcela atual</span>
        <span class="money-mask">{format_brl(sim["current_installment"])}</span>
      </div>
      <div class="wealth-sim-row tabular">
        <span>Nova 1a parcela</span>
        <strong class="text-green money-mask">{format_brl(i_cmp["new_installment"])}</strong>
      </div>
      <div class="wealth-sim-row tabular">
        <span>Prazo</span>
        <span>{i_cmp["new_months"]} meses (mantido)</span>
      </div>
      <div class="wealth-sim-row tabular">
        <span>Juros economizados</span>
        <strong class="text-green money-mask">{format_brl(i_cmp["interest_saved"])}</strong>
      </div>
    </div>
  </div>
  <div class="wealth-sim-chart-wrap">
    <svg viewBox="0 0 {svg['width']} {svg['height']}" class="wealth-sim-svg" role="img" aria-label="Curva do saldo devedor antes e depois da amortização extra">
      <line x1="12" y1="{svg['base_y']}" x2="{svg['end_x']}" y2="{svg['base_y']}" stroke="var(--border)" stroke-width="1"/>
      <polyline points="{svg['baseline_points']}" fill="none" stroke="var(--red)" stroke-width="2" stroke-dasharray="5 4" stroke-linecap="round" stroke-linejoin="round"/>
      <polyline points="{svg['simulated_points']}" fill="none" stroke="var(--green)" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/>
    </svg>
    <div class="wealth-sim-legend tabular">
      <span><i class="wealth-dot is-red"></i> Sem extra: juros totais <span class="money-mask">{format_brl(sim["current_total_interest"])}</span></span>
      <span><i class="wealth-dot is-green"></i> Com extra ({'prazo' if mode == 'term' else 'parcela'}): juros <span class="money-mask">{format_brl(sim["new_total_interest"])}</span></span>
    </div>
  </div>
</div>
""".strip()


# ---------------------------------------------------------------------------
# Página principal
# ---------------------------------------------------------------------------


@router.get("/financas/patrimonio", response_class=HTMLResponse)
def patrimonio_page(
    request: Request,
    month: str | None = Query(default=None),
    fi_assets: str | None = Query(default=None),
    fi_contrib: str | None = Query(default=None),
    fi_rate: str | None = Query(default=None),
    fi_expense: str | None = Query(default=None),
    fi_swr: str | None = Query(default=None),
) -> HTMLResponse:
    m = valid_month(month)
    fi_params: dict[str, Any] = {}
    parsed_assets = _parse_signed_brl(fi_assets)
    if parsed_assets is not None and parsed_assets >= Decimal("0"):
        fi_params["current_assets"] = parsed_assets
    parsed_contrib = parse_brl_amount(fi_contrib, allow_zero=True) if fi_contrib else None
    if parsed_contrib is not None:
        fi_params["monthly_contribution"] = parsed_contrib
    parsed_rate = _parse_rate_decimal(fi_rate, max_val=Decimal("50")) if fi_rate else None
    if parsed_rate is not None:
        fi_params["annual_real_rate_pct"] = parsed_rate
    parsed_exp = parse_brl_amount(fi_expense, allow_zero=False) if fi_expense else None
    if parsed_exp is not None:
        fi_params["target_monthly_expense"] = parsed_exp
    parsed_swr = _parse_rate_decimal(fi_swr, max_val=Decimal("20")) if fi_swr else None
    if parsed_swr is not None and parsed_swr >= Decimal("0.5"):
        fi_params["withdrawal_rate_pct"] = parsed_swr

    return _render_patrimonio(request, m, fi_params=fi_params or None)


# ---------------------------------------------------------------------------
# Contas (accounts)
# ---------------------------------------------------------------------------


@router.post("/accounts")
def accounts_create(
    request: Request,
    name: str = Form(""),
    account_type: str = Form("checking"),
    owner: str = Form("couple"),
    initial_balance: str = Form("0"),
    initial_date: str = Form(""),
    is_liquid: str | None = Form(None),
    include_in_net_worth: str | None = Form(None),
    month: str = Form(""),
):
    m = valid_month(month)
    bal = _parse_signed_brl(initial_balance)
    if bal is None:
        return _handle_error(request, m, "Saldo inicial inválido. Use formato como 1.500,00.")
    try:
        create_account(
            name=name,
            account_type=account_type,
            owner=owner,
            initial_balance=bal,
            initial_date=_safe_date(initial_date),
            is_liquid=_parse_checkbox(is_liquid) if is_liquid is not None else (account_type != "broker"),
            include_in_net_worth=_parse_checkbox(include_in_net_worth) if include_in_net_worth is not None else True,
        )
    except WealthValidationError as exc:
        return _handle_error(request, m, str(exc))
    except sqlite3.IntegrityError:
        return _handle_error(request, m, "Já existe uma conta com esse nome.")
    return _handle_result(request, m, "Conta adicionada.")


@router.post("/accounts/{account_id}")
def accounts_update(
    request: Request,
    account_id: int,
    name: str = Form(""),
    account_type: str = Form("checking"),
    owner: str = Form("couple"),
    initial_balance: str = Form("0"),
    initial_date: str = Form(""),
    is_liquid: str | None = Form(None),
    include_in_net_worth: str | None = Form(None),
    is_archived: str | None = Form(None),
    month: str = Form(""),
):
    m = valid_month(month)
    bal = _parse_signed_brl(initial_balance)
    if bal is None:
        return _handle_error(request, m, "Saldo inicial inválido.")
    try:
        ok = update_account(
            account_id,
            name=name,
            account_type=account_type,
            owner=owner,
            initial_balance=bal,
            initial_date=_safe_date(initial_date),
            is_liquid=_parse_checkbox(is_liquid),
            include_in_net_worth=_parse_checkbox(include_in_net_worth),
            is_archived=_parse_checkbox(is_archived),
        )
    except WealthValidationError as exc:
        return _handle_error(request, m, str(exc))
    except sqlite3.IntegrityError:
        return _handle_error(request, m, "Já existe outra conta com esse nome.")
    if not ok:
        return _handle_error(request, m, "Conta não encontrada.")
    return _handle_result(request, m, "Conta atualizada.")


@router.post("/accounts/{account_id}/reconcile")
def accounts_reconcile(
    request: Request,
    account_id: int,
    reconciled_balance: str = Form("0"),
    reconciled_date: str = Form(""),
    month: str = Form(""),
):
    m = valid_month(month)
    bal = _parse_signed_brl(reconciled_balance)
    if bal is None:
        return _handle_error(request, m, "Saldo conciliado inválido.")
    try:
        ok = reconcile_account(
            account_id,
            reconciled_balance=bal,
            reconciled_date=_safe_date(reconciled_date),
        )
    except WealthValidationError as exc:
        return _handle_error(request, m, str(exc))
    if not ok:
        return _handle_error(request, m, "Conta não encontrada.")
    return _handle_result(request, m, "Conciliação registrada.")


@router.delete("/accounts/{account_id}")
def accounts_delete(
    request: Request,
    account_id: int,
    month: str = Query(default=""),
):
    m = valid_month(month)
    try:
        ok = delete_account(account_id)
    except sqlite3.IntegrityError:
        return _handle_error(
            request,
            m,
            "Não é possível excluir uma conta com transferências vinculadas. Exclua as transferências primeiro.",
        )
    if not ok:
        return _handle_error(request, m, "Conta não encontrada.")
    return _handle_result(request, m, "Conta removida.")


# ---------------------------------------------------------------------------
# Transferências (transfers)
# ---------------------------------------------------------------------------


@router.post("/transfers")
def transfers_create(
    request: Request,
    from_account_id: str = Form(""),
    to_account_id: str = Form(""),
    amount: str = Form(""),
    transfer_date: str = Form(""),
    note: str = Form(""),
    month: str = Form(""),
):
    m = valid_month(month)
    fid = _parse_optional_int(from_account_id)
    tid = _parse_optional_int(to_account_id)
    if not fid or not tid:
        return _handle_error(request, m, "Selecione as contas de origem e destino.")
    amt = parse_brl_amount(amount, allow_zero=False)
    if amt is None:
        return _handle_error(request, m, "Valor da transferência inválido.")
    t_date = _safe_date(transfer_date)
    try:
        create_transfer(
            from_account_id=fid,
            to_account_id=tid,
            amount=amt,
            transfer_date=t_date,
            note=note,
        )
    except WealthValidationError as exc:
        return _handle_error(request, m, str(exc))
    return _handle_result(request, m or t_date[:7], "Transferência registrada (neutra no patrimônio).")


@router.delete("/transfers/{transfer_id}")
def transfers_delete(
    request: Request,
    transfer_id: int,
    month: str = Query(default=""),
):
    m = valid_month(month)
    ok = delete_transfer(transfer_id)
    if not ok:
        return _handle_error(request, m, "Transferência não encontrada.")
    return _handle_result(request, m, "Transferência removida.")


# ---------------------------------------------------------------------------
# Dívidas e amortizações (debts)
# ---------------------------------------------------------------------------


@router.post("/debts")
def debts_create(
    request: Request,
    title: str = Form(""),
    owner: str = Form("couple"),
    system: str = Form("price"),
    principal_initial: str = Form(""),
    current_balance: str = Form(""),
    annual_rate_pct: str = Form("0"),
    remaining_months: str = Form("12"),
    linked_entry_id: str = Form(""),
    notes: str = Form(""),
    month: str = Form(""),
):
    m = valid_month(month)
    p_init = parse_brl_amount(principal_initial, allow_zero=False)
    if p_init is None:
        return _handle_error(request, m, "Informe o valor inicial da dívida maior que zero.")
    c_bal: Decimal | None = None
    if current_balance.strip():
        c_bal = parse_brl_amount(current_balance, allow_zero=True)
        if c_bal is None:
            return _handle_error(request, m, "Saldo devedor atual inválido.")
    rate = _parse_rate_decimal(annual_rate_pct)
    if rate is None:
        return _handle_error(request, m, "Taxa de juros anual inválida.")
    rem_m = _parse_optional_int(remaining_months)
    if rem_m is None or rem_m < 0 or rem_m > 600:
        return _handle_error(request, m, "Informe um prazo restante entre 0 e 600 meses.")
    try:
        create_debt(
            title=title,
            owner=owner,
            system=system,
            principal_initial=p_init,
            current_balance=c_bal,
            annual_rate_pct=rate,
            remaining_months=rem_m,
            linked_entry_id=_parse_optional_int(linked_entry_id),
            notes=notes,
        )
    except WealthValidationError as exc:
        return _handle_error(request, m, str(exc))
    return _handle_result(request, m, "Dívida registrada.")


@router.post("/debts/{debt_id}")
def debts_update(
    request: Request,
    debt_id: int,
    title: str = Form(""),
    owner: str = Form("couple"),
    system: str = Form("price"),
    principal_initial: str = Form(""),
    current_balance: str = Form("0"),
    annual_rate_pct: str = Form("0"),
    remaining_months: str = Form("12"),
    linked_entry_id: str = Form(""),
    notes: str = Form(""),
    month: str = Form(""),
):
    m = valid_month(month)
    p_init = parse_brl_amount(principal_initial, allow_zero=False)
    if p_init is None:
        return _handle_error(request, m, "Valor inicial inválido.")
    c_bal = parse_brl_amount(current_balance, allow_zero=True)
    if c_bal is None:
        return _handle_error(request, m, "Saldo devedor atual inválido.")
    rate = _parse_rate_decimal(annual_rate_pct)
    if rate is None:
        return _handle_error(request, m, "Taxa de juros anual inválida.")
    rem_m = _parse_optional_int(remaining_months)
    if rem_m is None or rem_m < 0 or rem_m > 600:
        return _handle_error(request, m, "Prazo restante inválido.")
    try:
        ok = update_debt(
            debt_id,
            title=title,
            owner=owner,
            system=system,
            principal_initial=p_init,
            current_balance=c_bal,
            annual_rate_pct=rate,
            remaining_months=rem_m,
            linked_entry_id=_parse_optional_int(linked_entry_id),
            notes=notes,
        )
    except WealthValidationError as exc:
        return _handle_error(request, m, str(exc))
    if not ok:
        return _handle_error(request, m, "Dívida não encontrada.")
    return _handle_result(request, m, "Dívida atualizada.")


@router.post("/debts/{debt_id}/simulate", response_class=HTMLResponse)
def debts_simulate(
    debt_id: int,
    extra_amount: str = Form("0"),
    mode: str = Form("term"),
) -> HTMLResponse:
    with db_session() as conn:
        debt = fetch_debt(conn, debt_id)
    if not debt:
        return HTMLResponse(
            '<div class="error-banner" role="alert">Dívida não encontrada.</div>',
            status_code=404,
        )
    extra = parse_brl_amount(extra_amount, allow_zero=True)
    if extra is None:
        return HTMLResponse(
            '<div class="error-banner" role="alert">Informe um valor extra válido (ex.: 5.000,00).</div>',
            status_code=422,
        )
    sim = simulate_debt_amortization(
        principal=debt["current_balance"],
        annual_rate_pct=debt["annual_rate_pct"],
        remaining_months=int(debt["remaining_months"]),
        system=str(debt["system"]),
        extra_amount=extra,
        mode=mode if mode in ("term", "installment") else "term",
    )
    return HTMLResponse(_render_simulation_snippet(debt, sim))


@router.post("/debts/{debt_id}/amortize")
def debts_amortize(
    request: Request,
    debt_id: int,
    extra_amount: str = Form(""),
    mode: str = Form("term"),
    month: str = Form(""),
):
    m = valid_month(month)
    extra = parse_brl_amount(extra_amount, allow_zero=False)
    if extra is None:
        return _handle_error(request, m, "Informe o valor extra da amortização maior que zero.")
    mode_clean = mode if mode in ("term", "installment") else "term"

    with db_session() as conn:
        debt = fetch_debt(conn, debt_id)
    if not debt:
        return _handle_error(request, m, "Dívida não encontrada.")

    cur_bal = money_decimal(debt["current_balance"])
    if cur_bal <= Decimal("0.00"):
        return _handle_error(request, m, "Esta dívida já está quitada.")

    effective_extra = min(cur_bal, extra)
    sim = simulate_debt_amortization(
        principal=cur_bal,
        annual_rate_pct=debt["annual_rate_pct"],
        remaining_months=int(debt["remaining_months"]),
        system=str(debt["system"]),
        extra_amount=effective_extra,
        mode=mode_clean,
    )
    try:
        record_debt_amortization(
            debt_id=debt_id,
            month=m,
            extra_amount=effective_extra,
            mode=mode_clean,
            interest_saved=sim["interest_saved"],
            new_balance=sim["new_principal"],
            new_remaining_months=int(sim["new_months"]),
        )
    except WealthValidationError as exc:
        return _handle_error(request, m, str(exc))
    return _handle_result(
        request,
        m,
        f"Amortização registrada. Juros economizados: {format_brl(sim['interest_saved'])}.",
    )


@router.delete("/debts/{debt_id}")
def debts_delete(
    request: Request,
    debt_id: int,
    month: str = Query(default=""),
):
    m = valid_month(month)
    ok = delete_debt(debt_id)
    if not ok:
        return _handle_error(request, m, "Dívida não encontrada.")
    return _handle_result(request, m, "Dívida removida.")


# ---------------------------------------------------------------------------
# Investimentos e snapshots (investments)
# ---------------------------------------------------------------------------


@router.post("/investments")
def investments_create(
    request: Request,
    name: str = Form(""),
    asset_class: str = Form("fixed_income"),
    owner: str = Form("couple"),
    target_alloc_pct: str = Form("0"),
    linked_goal_id: str = Form(""),
    rate_label: str = Form(""),
    initial_balance: str = Form(""),
    notes: str = Form(""),
    month: str = Form(""),
):
    m = valid_month(month)
    target_pct = _parse_rate_decimal(target_alloc_pct, max_val=Decimal("100"))
    if target_pct is None:
        return _handle_error(request, m, "Meta de alocação inválida (0% a 100%).")
    init_bal: Decimal | None = None
    if initial_balance.strip():
        init_bal = parse_brl_amount(initial_balance, allow_zero=True)
        if init_bal is None:
            return _handle_error(request, m, "Saldo inicial inválido.")
    try:
        inv_id = create_investment(
            name=name,
            asset_class=asset_class,
            owner=owner,
            target_alloc_pct=target_pct,
            linked_goal_id=_parse_optional_int(linked_goal_id),
            rate_label=rate_label,
            notes=notes,
        )
        if init_bal is not None and init_bal > Decimal("0.00"):
            upsert_investment_snapshot(
                investment_id=inv_id,
                month=m,
                balance=init_bal,
                net_contribution=init_bal,
            )
    except WealthValidationError as exc:
        return _handle_error(request, m, str(exc))
    except sqlite3.IntegrityError:
        return _handle_error(request, m, "Já existe um investimento com esse nome.")
    return _handle_result(request, m, "Investimento adicionado.")


@router.post("/investments/{inv_id}")
def investments_update(
    request: Request,
    inv_id: int,
    name: str = Form(""),
    asset_class: str = Form("fixed_income"),
    owner: str = Form("couple"),
    target_alloc_pct: str = Form("0"),
    linked_goal_id: str = Form(""),
    rate_label: str = Form(""),
    notes: str = Form(""),
    is_archived: str | None = Form(None),
    month: str = Form(""),
):
    m = valid_month(month)
    target_pct = _parse_rate_decimal(target_alloc_pct, max_val=Decimal("100"))
    if target_pct is None:
        return _handle_error(request, m, "Meta de alocação inválida (0% a 100%).")
    try:
        ok = update_investment(
            inv_id,
            name=name,
            asset_class=asset_class,
            owner=owner,
            target_alloc_pct=target_pct,
            linked_goal_id=_parse_optional_int(linked_goal_id),
            rate_label=rate_label,
            notes=notes,
            is_archived=_parse_checkbox(is_archived),
        )
    except WealthValidationError as exc:
        return _handle_error(request, m, str(exc))
    except sqlite3.IntegrityError:
        return _handle_error(request, m, "Já existe outro investimento com esse nome.")
    if not ok:
        return _handle_error(request, m, "Investimento não encontrado.")
    return _handle_result(request, m, "Investimento atualizado.")


@router.post("/investments/{inv_id}/snapshot")
def investments_snapshot(
    request: Request,
    inv_id: int,
    balance: str = Form(""),
    net_contribution: str = Form("0"),
    snapshot_month: str = Form(""),
    month: str = Form(""),
):
    m = valid_month(snapshot_month or month)
    bal = parse_brl_amount(balance, allow_zero=True)
    if bal is None:
        return _handle_error(request, m, "Saldo atual inválido.")
    contrib = _parse_signed_brl(net_contribution)
    if contrib is None:
        return _handle_error(request, m, "Aporte líquido inválido (use sinal negativo para resgate).")
    try:
        upsert_investment_snapshot(
            investment_id=inv_id,
            month=m,
            balance=bal,
            net_contribution=contrib,
        )
    except WealthValidationError as exc:
        return _handle_error(request, m, str(exc))
    return _handle_result(request, valid_month(month or m), "Posição do mês salva.")


@router.delete("/investments/{inv_id}")
def investments_delete(
    request: Request,
    inv_id: int,
    month: str = Query(default=""),
):
    m = valid_month(month)
    ok = delete_investment(inv_id)
    if not ok:
        return _handle_error(request, m, "Investimento não encontrado.")
    return _handle_result(request, m, "Investimento removido.")
