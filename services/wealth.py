from __future__ import annotations

import sqlite3
from datetime import date
from decimal import Decimal, ROUND_HALF_UP, localcontext
from typing import Any

from core.config import DEFAULT_EXPENSE_CATEGORIES
from repositories.connection import db_session
from repositories.settings import get_settings
from repositories.wealth import (
    VALID_ASSET_CLASSES,
    fetch_accounts,
    fetch_debt_amortizations,
    fetch_debts,
    fetch_done_linked_entries_totals,
    fetch_expense_entries_options,
    fetch_goals_options,
    fetch_investment_snapshots_up_to,
    fetch_investments,
    fetch_transfers,
    fetch_transfers_totals_by_account,
)
from services.formatting import (
    money_decimal,
    month_label_short,
    owner_label,
    shift_month,
)

Q2 = Decimal("0.01")
Q1 = Decimal("0.1")
Q4 = Decimal("0.0001")
Q6 = Decimal("0.000001")
ZERO = Decimal("0.00")
ONE = Decimal("1")
HUNDRED = Decimal("100")

ACCOUNT_TYPE_LABELS: dict[str, str] = {
    "checking": "Conta corrente",
    "joint": "Conta conjunta",
    "savings": "Poupança",
    "cash": "Dinheiro",
    "broker": "Corretora",
}

DEBT_SYSTEM_LABELS: dict[str, str] = {
    "price": "Price (parcela fixa)",
    "sac": "SAC (amortização fixa)",
    "fixed": "Fixo",
}

ASSET_CLASS_LABELS: dict[str, str] = {
    "liquidity": "Reserva e Liquidez",
    "fixed_income": "Renda Fixa",
    "stocks": "Ações",
    "fiis": "FIIs",
    "pension": "Previdência",
    "other": "Outros",
}

ASSET_CLASS_COLORS: dict[str, str] = {
    "liquidity": "var(--green)",
    "fixed_income": "var(--green-flow)",
    "stocks": "var(--rose)",
    "fiis": "var(--rose-flow)",
    "pension": "var(--amber)",
    "other": "var(--border-strong)",
}


def _d(val: Any) -> Decimal:
    return money_decimal(val)


def _dec_raw(val: Any) -> Decimal:
    if isinstance(val, Decimal):
        return val if val.is_finite() else Decimal("0")
    if val is None:
        return Decimal("0")
    try:
        d = Decimal(str(val))
        return d if d.is_finite() else Decimal("0")
    except Exception:
        return Decimal("0")


def effective_monthly_rate(annual_rate_pct: Decimal | float | str | int) -> Decimal:
    """Taxa mensal efetiva exata: (1 + i_a)**(1/12) - 1 usando Decimal de alta precisão."""
    ia_pct = _dec_raw(annual_rate_pct)
    if ia_pct <= Decimal("0"):
        return Decimal("0")
    with localcontext() as ctx:
        ctx.prec = 36
        ia = ia_pct / Decimal("100")
        return ((ONE + ia).ln() / Decimal("12")).exp() - ONE


def compute_account_balances(
    conn: sqlite3.Connection,
    *,
    as_of_month: str | None = None,
    include_archived: bool = False,
) -> list[dict[str, Any]]:
    accounts = fetch_accounts(conn, include_archived=include_archived)
    incomes_by_acc, expenses_by_acc = fetch_done_linked_entries_totals(conn, as_of_month=as_of_month)
    recv_by_acc, sent_by_acc = fetch_transfers_totals_by_account(conn, as_of_month=as_of_month)

    result: list[dict[str, Any]] = []
    for acc in accounts:
        aid = int(acc["id"])
        init_bal = _d(acc.get("initial_balance"))
        linked_inc = incomes_by_acc.get(aid, ZERO)
        linked_exp = expenses_by_acc.get(aid, ZERO)
        t_in = recv_by_acc.get(aid, ZERO)
        t_out = sent_by_acc.get(aid, ZERO)
        computed = (init_bal + linked_inc - linked_exp + t_in - t_out).quantize(Q2, rounding=ROUND_HALF_UP)

        rec_raw = acc.get("reconciled_balance")
        rec_bal: Decimal | None = _d(rec_raw) if rec_raw is not None else None
        rec_diff: Decimal | None = (
            (rec_bal - computed).quantize(Q2, rounding=ROUND_HALF_UP) if rec_bal is not None else None
        )
        has_diff = rec_diff is not None and abs(rec_diff) > ZERO

        item = dict(acc)
        item["initial_balance"] = init_bal
        item["linked_income"] = linked_inc
        item["linked_expense"] = linked_exp
        item["transfers_in"] = t_in
        item["transfers_out"] = t_out
        item["computed_balance"] = computed
        item["reconciled_balance"] = rec_bal
        item["reconciled_diff"] = rec_diff
        item["has_reconciliation_diff"] = has_diff
        item["type_label"] = ACCOUNT_TYPE_LABELS.get(str(acc.get("account_type") or ""), "Conta")
        result.append(item)
    return result


def _price_payment(principal: Decimal, monthly_rate: Decimal, months: int) -> Decimal:
    if months <= 0 or principal <= ZERO:
        return ZERO
    if monthly_rate <= Decimal("0"):
        return (principal / Decimal(months)).quantize(Q2, rounding=ROUND_HALF_UP)
    with localcontext() as ctx:
        ctx.prec = 36
        factor = (ONE + monthly_rate) ** (-months)
        pmt = (principal * monthly_rate) / (ONE - factor)
        return pmt.quantize(Q2, rounding=ROUND_HALF_UP)


def _build_amortization_schedule(
    principal: Decimal,
    monthly_rate: Decimal,
    months: int,
    system: str,
    *,
    fixed_payment: Decimal | None = None,
    fixed_amort: Decimal | None = None,
) -> tuple[list[dict[str, Any]], Decimal, Decimal]:
    if principal <= ZERO or months <= 0:
        return [], ZERO, ZERO

    bal = principal.quantize(Q2, rounding=ROUND_HALF_UP)
    schedule: list[dict[str, Any]] = []
    total_interest = ZERO
    total_paid = ZERO
    max_iters = months + 24

    if system == "price":
        target_pmt = fixed_payment if fixed_payment is not None else _price_payment(bal, monthly_rate, months)
        keep_term = fixed_payment is None
        for m in range(1, max_iters + 1):
            if bal <= ZERO:
                break
            with localcontext() as ctx:
                ctx.prec = 36
                interest = (bal * monthly_rate).quantize(Q2, rounding=ROUND_HALF_UP)
            is_last_planned = keep_term and m == months
            if is_last_planned or (bal + interest) <= target_pmt:
                amort = bal
                pmt = (amort + interest).quantize(Q2, rounding=ROUND_HALF_UP)
                closing = ZERO
            else:
                amort = (target_pmt - interest).quantize(Q2, rounding=ROUND_HALF_UP)
                if amort <= ZERO:
                    # Salvaguarda se parcela fixa nao cobrir nem os juros
                    amort = (bal / Decimal(max(1, months - m + 1))).quantize(Q2, rounding=ROUND_HALF_UP)
                pmt = (amort + interest).quantize(Q2, rounding=ROUND_HALF_UP)
                closing = (bal - amort).quantize(Q2, rounding=ROUND_HALF_UP)
                if closing < ZERO:
                    amort = bal
                    pmt = (amort + interest).quantize(Q2, rounding=ROUND_HALF_UP)
                    closing = ZERO
            total_interest += interest
            total_paid += pmt
            schedule.append(
                {
                    "month_num": m,
                    "opening_balance": bal,
                    "installment": pmt,
                    "principal_part": amort,
                    "interest_part": interest,
                    "closing_balance": closing,
                }
            )
            bal = closing
            if keep_term and m >= months:
                break
    else:
        # SAC ou Fixo: amortização constante (com juros sobre saldo devedor no SAC; no Fixo segue taxa efetiva)
        keep_term = fixed_amort is None
        base_amort = (
            fixed_amort
            if fixed_amort is not None
            else (bal / Decimal(months)).quantize(Q2, rounding=ROUND_HALF_UP)
        )
        if base_amort <= ZERO:
            base_amort = Decimal("0.01")
        for m in range(1, max_iters + 1):
            if bal <= ZERO:
                break
            with localcontext() as ctx:
                ctx.prec = 36
                if system == "fixed" and monthly_rate <= Decimal("0"):
                    interest = ZERO
                else:
                    interest = (bal * monthly_rate).quantize(Q2, rounding=ROUND_HALF_UP)
            is_last_planned = keep_term and m == months
            if is_last_planned or bal <= base_amort:
                amort = bal
                closing = ZERO
            else:
                amort = base_amort
                closing = (bal - amort).quantize(Q2, rounding=ROUND_HALF_UP)
            pmt = (amort + interest).quantize(Q2, rounding=ROUND_HALF_UP)
            total_interest += interest
            total_paid += pmt
            schedule.append(
                {
                    "month_num": m,
                    "opening_balance": bal,
                    "installment": pmt,
                    "principal_part": amort,
                    "interest_part": interest,
                    "closing_balance": closing,
                }
            )
            bal = closing
            if keep_term and m >= months:
                break

    first_pmt = schedule[0]["installment"] if schedule else ZERO
    return schedule, first_pmt, total_interest.quantize(Q2, rounding=ROUND_HALF_UP)


def _build_dual_curve_svg(
    baseline: list[dict[str, Any]],
    simulated: list[dict[str, Any]],
    principal: Decimal,
) -> dict[str, Any]:
    width = 560
    height = 148
    pad_l = 12
    pad_r = 12
    pad_t = 12
    pad_b = 20
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b

    max_months = max(len(baseline), len(simulated), 1)
    max_y = max(principal, Decimal("1.00"))

    def _to_points(rows: list[dict[str, Any]]) -> str:
        pts: list[tuple[Decimal, Decimal]] = [(Decimal("0"), principal)]
        for r in rows:
            pts.append((Decimal(r["month_num"]), r["closing_balance"]))
        coords: list[str] = []
        for x_m, y_b in pts:
            x = pad_l + int((x_m / Decimal(max_months)) * Decimal(plot_w))
            y = pad_t + plot_h - int((max(ZERO, y_b) / max_y) * Decimal(plot_h))
            coords.append(f"{x},{y}")
        return " ".join(coords)

    return {
        "width": width,
        "height": height,
        "baseline_points": _to_points(baseline),
        "simulated_points": _to_points(simulated),
        "max_months": max_months,
        "end_x": width - pad_r,
        "base_y": pad_t + plot_h,
    }


def simulate_debt_amortization(
    principal: Decimal | float | str,
    annual_rate_pct: Decimal | float | str,
    remaining_months: int,
    system: str = "price",
    extra_amount: Decimal | float | str = 0,
    mode: str = "term",
) -> dict[str, Any]:
    p_dec = max(ZERO, _d(principal))
    rate_pct_dec = max(Decimal("0"), _dec_raw(annual_rate_pct))
    r_month = effective_monthly_rate(rate_pct_dec)
    months = max(0, int(remaining_months))
    sys_clean = system if system in ("price", "sac", "fixed") else "price"
    mode_clean = mode if mode in ("term", "installment") else "term"
    extra_dec = max(ZERO, min(p_dec, _d(extra_amount)))
    new_principal = (p_dec - extra_dec).quantize(Q2, rounding=ROUND_HALF_UP)

    base_sched, base_first, base_interest = _build_amortization_schedule(p_dec, r_month, months, sys_clean)
    base_last = base_sched[-1]["installment"] if base_sched else ZERO
    base_months = len(base_sched)
    base_total_paid = (p_dec + base_interest).quantize(Q2, rounding=ROUND_HALF_UP)

    # Referencia fixa para reducao de prazo
    base_amort = (p_dec / Decimal(months)).quantize(Q2, rounding=ROUND_HALF_UP) if months > 0 else ZERO

    def _run_variant(variant_mode: str) -> dict[str, Any]:
        if new_principal <= ZERO:
            return {
                "mode": variant_mode,
                "schedule": [],
                "new_installment": ZERO,
                "new_last_installment": ZERO,
                "new_months": 0,
                "months_saved": base_months,
                "installment_diff": base_first,
                "new_total_interest": ZERO,
                "new_total_paid": extra_dec,
                "interest_saved": base_interest,
            }
        if variant_mode == "term":
            if sys_clean == "price":
                sched, first_p, tot_int = _build_amortization_schedule(
                    new_principal,
                    r_month,
                    months,
                    sys_clean,
                    fixed_payment=base_first,
                )
            else:
                sched, first_p, tot_int = _build_amortization_schedule(
                    new_principal,
                    r_month,
                    months,
                    sys_clean,
                    fixed_amort=base_amort,
                )
        else:
            sched, first_p, tot_int = _build_amortization_schedule(
                new_principal,
                r_month,
                months,
                sys_clean,
            )
        last_p = sched[-1]["installment"] if sched else ZERO
        n_months = len(sched)
        saved = max(ZERO, (base_interest - tot_int).quantize(Q2, rounding=ROUND_HALF_UP))
        return {
            "mode": variant_mode,
            "schedule": sched,
            "new_installment": first_p,
            "new_last_installment": last_p,
            "new_months": n_months,
            "months_saved": max(0, base_months - n_months),
            "installment_diff": max(ZERO, (base_first - first_p).quantize(Q2, rounding=ROUND_HALF_UP)),
            "new_total_interest": tot_int,
            "new_total_paid": (extra_dec + new_principal + tot_int).quantize(Q2, rounding=ROUND_HALF_UP),
            "interest_saved": saved,
        }

    term_cmp = _run_variant("term")
    inst_cmp = _run_variant("installment")
    selected = term_cmp if mode_clean == "term" else inst_cmp
    monthly_rate_pct_display = (r_month * HUNDRED).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)

    return {
        "system": sys_clean,
        "system_label": DEBT_SYSTEM_LABELS[sys_clean],
        "mode": mode_clean,
        "principal": p_dec,
        "annual_rate_pct": rate_pct_dec.quantize(Q2, rounding=ROUND_HALF_UP),
        "monthly_rate_pct": monthly_rate_pct_display,
        "remaining_months": months,
        "extra_amount": extra_dec,
        "new_principal": new_principal,
        "current_installment": base_first,
        "current_last_installment": base_last,
        "baseline_months": base_months,
        "current_total_interest": base_interest,
        "current_total_paid": base_total_paid,
        "new_installment": selected["new_installment"],
        "new_last_installment": selected["new_last_installment"],
        "new_months": selected["new_months"],
        "months_saved": selected["months_saved"],
        "installment_diff": selected["installment_diff"],
        "new_total_interest": selected["new_total_interest"],
        "new_total_paid": selected["new_total_paid"],
        "interest_saved": selected["interest_saved"],
        "term_comparison": term_cmp,
        "installment_comparison": inst_cmp,
        "curve_baseline": base_sched,
        "curve_simulated": selected["schedule"],
        "svg_curve": _build_dual_curve_svg(base_sched, selected["schedule"], p_dec),
    }


def compute_investments_dashboard(conn: sqlite3.Connection, month: str) -> dict[str, Any]:
    investments = fetch_investments(conn, include_archived=False)
    snaps = fetch_investment_snapshots_up_to(conn, month)

    latest_by_inv: dict[int, dict[str, Any]] = {}
    prev_by_inv: dict[int, dict[str, Any]] = {}
    exact_by_inv: dict[int, dict[str, Any]] = {}
    for s in snaps:
        iid = int(s["investment_id"])
        sm = str(s["month"])
        latest_by_inv[iid] = s
        if sm == month:
            exact_by_inv[iid] = s
        elif sm < month:
            prev_by_inv[iid] = s

    raw_items: list[dict[str, Any]] = []
    total_balance = ZERO
    total_prev = ZERO
    total_contrib = ZERO
    total_yield = ZERO
    total_target_pct = Decimal("0")

    for inv in investments:
        iid = int(inv["id"])
        cur_snap = latest_by_inv.get(iid)
        prev_snap = prev_by_inv.get(iid)
        exact_snap = exact_by_inv.get(iid)

        cur_bal = _d(cur_snap["balance"]) if cur_snap else ZERO
        prev_bal = _d(prev_snap["balance"]) if prev_snap else ZERO
        has_snap_month = exact_snap is not None
        net_contrib = _d(exact_snap["net_contribution"]) if exact_snap else ZERO

        if has_snap_month:
            auto_yield = (cur_bal - prev_bal - net_contrib).quantize(Q2, rounding=ROUND_HALF_UP)
        else:
            auto_yield = ZERO

        t_pct = _dec_raw(inv.get("target_alloc_pct")).quantize(Q1, rounding=ROUND_HALF_UP)
        total_balance += cur_bal
        total_prev += prev_bal
        total_contrib += net_contrib
        total_yield += auto_yield
        total_target_pct += t_pct

        raw_items.append(
            {
                **inv,
                "asset_class_label": ASSET_CLASS_LABELS.get(str(inv.get("asset_class") or "other"), "Outros"),
                "current_balance": cur_bal,
                "prev_balance": prev_bal,
                "net_contribution": net_contrib,
                "auto_yield": auto_yield,
                "has_snapshot_this_month": has_snap_month,
                "snapshot_month": str(cur_snap["month"]) if cur_snap else "",
                "target_alloc_pct": t_pct,
            }
        )

    # Alocação real % e rebalanceamento por item e por classe
    items: list[dict[str, Any]] = []
    class_map: dict[str, dict[str, Any]] = {}
    for cls_key in VALID_ASSET_CLASSES:
        class_map[cls_key] = {
            "asset_class": cls_key,
            "label": ASSET_CLASS_LABELS[cls_key],
            "color": ASSET_CLASS_COLORS[cls_key],
            "current_balance": ZERO,
            "prev_balance": ZERO,
            "net_contribution": ZERO,
            "auto_yield": ZERO,
            "target_pct": Decimal("0.0"),
            "actual_pct": Decimal("0.0"),
            "target_value": ZERO,
            "rebalance_diff": ZERO,
            "count": 0,
        }

    for item in raw_items:
        cur_bal = item["current_balance"]
        actual_pct = (
            (cur_bal / total_balance * HUNDRED).quantize(Q1, rounding=ROUND_HALF_UP)
            if total_balance > ZERO
            else Decimal("0.0")
        )
        t_val = (
            (total_balance * item["target_alloc_pct"] / HUNDRED).quantize(Q2, rounding=ROUND_HALF_UP)
            if total_balance > ZERO
            else ZERO
        )
        reb_diff = (t_val - cur_bal).quantize(Q2, rounding=ROUND_HALF_UP)
        item["actual_alloc_pct"] = actual_pct
        item["target_value"] = t_val
        item["rebalance_diff"] = reb_diff
        items.append(item)

        ckey = str(item.get("asset_class") or "other")
        if ckey not in class_map:
            ckey = "other"
        bucket = class_map[ckey]
        bucket["current_balance"] += cur_bal
        bucket["prev_balance"] += item["prev_balance"]
        bucket["net_contribution"] += item["net_contribution"]
        bucket["auto_yield"] += item["auto_yield"]
        bucket["target_pct"] += item["target_alloc_pct"]
        bucket["count"] += 1

    by_class: list[dict[str, Any]] = []
    rebalance_suggestions: list[dict[str, Any]] = []
    for cls_key in VALID_ASSET_CLASSES:
        b = class_map[cls_key]
        if b["count"] == 0 and b["target_pct"] <= Decimal("0") and b["current_balance"] <= ZERO:
            continue
        actual_pct = (
            (b["current_balance"] / total_balance * HUNDRED).quantize(Q1, rounding=ROUND_HALF_UP)
            if total_balance > ZERO
            else Decimal("0.0")
        )
        target_val = (
            (total_balance * b["target_pct"] / HUNDRED).quantize(Q2, rounding=ROUND_HALF_UP)
            if total_balance > ZERO
            else ZERO
        )
        reb_diff = (target_val - b["current_balance"]).quantize(Q2, rounding=ROUND_HALF_UP)
        b["actual_pct"] = actual_pct
        b["target_value"] = target_val
        b["rebalance_diff"] = reb_diff
        by_class.append(b)
        if b["target_pct"] > Decimal("0"):
            rebalance_suggestions.append(
                {
                    "asset_class": cls_key,
                    "label": b["label"],
                    "actual_pct": actual_pct,
                    "target_pct": b["target_pct"],
                    "rebalance_diff": reb_diff,
                    "action": "aportar" if reb_diff > ZERO else ("reduzir" if reb_diff < ZERO else "ok"),
                }
            )

    return {
        "items": items,
        "by_class": by_class,
        "rebalance_suggestions": rebalance_suggestions,
        "total_balance": total_balance.quantize(Q2, rounding=ROUND_HALF_UP),
        "total_prev_balance": total_prev.quantize(Q2, rounding=ROUND_HALF_UP),
        "total_net_contribution": total_contrib.quantize(Q2, rounding=ROUND_HALF_UP),
        "total_auto_yield": total_yield.quantize(Q2, rounding=ROUND_HALF_UP),
        "total_target_pct": total_target_pct.quantize(Q1, rounding=ROUND_HALF_UP),
        "has_target_alloc": total_target_pct > Decimal("0"),
    }


def compute_fi_projection(
    current_assets: Decimal | float | str,
    monthly_contribution: Decimal | float | str,
    annual_real_rate_pct: Decimal | float | str = 6.0,
    target_monthly_expense: Decimal | float | str = 8000.0,
    withdrawal_rate_pct: Decimal | float | str = 4.0,
) -> dict[str, Any]:
    assets = max(ZERO, _d(current_assets))
    contrib = max(ZERO, _d(monthly_contribution))
    rate_pct = max(Decimal("0"), _dec_raw(annual_real_rate_pct))
    expense = max(Decimal("1.00"), _d(target_monthly_expense))
    swr_pct = max(Decimal("0.5"), _dec_raw(withdrawal_rate_pct))

    with localcontext() as ctx:
        ctx.prec = 36
        fi_number = (expense * Decimal("12") / (swr_pct / HUNDRED)).quantize(Q2, rounding=ROUND_HALF_UP)
        passive_now = (assets * (swr_pct / HUNDRED) / Decimal("12")).quantize(Q2, rounding=ROUND_HALF_UP)
        r_m = effective_monthly_rate(rate_pct)

    progress_pct = (
        min(HUNDRED, (assets / fi_number * HUNDRED).quantize(Q1, rounding=ROUND_HALF_UP))
        if fi_number > ZERO
        else ZERO
    )

    bal = assets
    months_to_fi: int | None = 0 if bal >= fi_number else None
    milestones: list[dict[str, Any]] = []
    checkpoint_years = (5, 10, 15, 20, 25, 30)
    max_months = 600

    for m in range(1, max_months + 1):
        with localcontext() as ctx:
            ctx.prec = 36
            bal = (bal * (ONE + r_m) + contrib).quantize(Q2, rounding=ROUND_HALF_UP)
        if months_to_fi is None and bal >= fi_number:
            months_to_fi = m
        if m % 12 == 0 and (m // 12) in checkpoint_years:
            yr = m // 12
            milestones.append(
                {
                    "year": yr,
                    "balance": bal,
                    "passive_monthly": (bal * (swr_pct / HUNDRED) / Decimal("12")).quantize(Q2, rounding=ROUND_HALF_UP),
                }
            )

    years_to_fi: Decimal | None = (
        (Decimal(months_to_fi) / Decimal("12")).quantize(Q1, rounding=ROUND_HALF_UP)
        if months_to_fi is not None
        else None
    )

    return {
        "current_assets": assets,
        "monthly_contribution": contrib,
        "annual_real_rate_pct": rate_pct.quantize(Q1, rounding=ROUND_HALF_UP),
        "target_monthly_expense": expense,
        "withdrawal_rate_pct": swr_pct.quantize(Q1, rounding=ROUND_HALF_UP),
        "fi_number": fi_number,
        "passive_income_now": passive_now,
        "progress_pct": progress_pct,
        "months_to_fi": months_to_fi,
        "years_to_fi": years_to_fi,
        "reached": months_to_fi == 0,
        "achievable": months_to_fi is not None,
        "milestones": milestones,
    }


def _build_nw_evolution_svg(points: list[dict[str, Any]]) -> dict[str, Any]:
    width = 640
    height = 176
    pad_l = 18
    pad_r = 18
    pad_t = 22
    pad_b = 30
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b

    vals = [p["net_worth"] for p in points]
    min_v = min(vals) if vals else ZERO
    max_v = max(vals) if vals else ZERO
    if min_v == max_v:
        min_v = min_v - Decimal("100.00")
        max_v = max_v + Decimal("100.00")
    span = max_v - min_v

    n = len(points)
    plot_pts: list[dict[str, Any]] = []
    poly_coords: list[str] = []
    for idx, p in enumerate(points):
        x = pad_l + (int((Decimal(idx) / Decimal(max(1, n - 1))) * Decimal(plot_w)) if n > 1 else plot_w // 2)
        ratio = (p["net_worth"] - min_v) / span if span > ZERO else Decimal("0.5")
        y = pad_t + plot_h - int(ratio * Decimal(plot_h))
        poly_coords.append(f"{x},{y}")
        plot_pts.append({**p, "x": x, "y": y})

    area_path = ""
    if plot_pts:
        first_x = plot_pts[0]["x"]
        last_x = plot_pts[-1]["x"]
        base_y = pad_t + plot_h
        area_path = f"M {first_x},{base_y} " + " ".join(f"L {pt['x']},{pt['y']}" for pt in plot_pts) + f" L {last_x},{base_y} Z"

    zero_y: int | None = None
    if min_v < ZERO < max_v:
        zero_ratio = (ZERO - min_v) / span
        zero_y = pad_t + plot_h - int(zero_ratio * Decimal(plot_h))

    return {
        "width": width,
        "height": height,
        "points": plot_pts,
        "polyline": " ".join(poly_coords),
        "area_path": area_path,
        "zero_y": zero_y,
        "min_val": min_v.quantize(Q2, rounding=ROUND_HALF_UP),
        "max_val": max_v.quantize(Q2, rounding=ROUND_HALF_UP),
        "has_variance": len({p["net_worth"] for p in points}) > 1,
    }


def _compute_nw_series(conn: sqlite3.Connection, end_month: str, months_count: int = 6) -> list[dict[str, Any]]:
    months = [shift_month(end_month, -(months_count - 1 - i)) for i in range(months_count)]
    debts_now = fetch_debts(conn)
    base_debts_total = sum((_d(d.get("current_balance")) for d in debts_now), ZERO)
    all_amorts = fetch_debt_amortizations(conn, limit=500)

    series: list[dict[str, Any]] = []
    for m in months:
        acc_rows = compute_account_balances(conn, as_of_month=m)
        acc_nw = sum((a["computed_balance"] for a in acc_rows if a["include_in_net_worth"]), ZERO)
        inv_dash = compute_investments_dashboard(conn, m)
        inv_total = inv_dash["total_balance"]

        # Recompõe dívidas históricas somando amortizações extras ocorridas após o mês m
        added_back = sum(
            (_d(am.get("extra_amount")) for am in all_amorts if str(am.get("month") or "") > m),
            ZERO,
        )
        debts_m = (base_debts_total + added_back).quantize(Q2, rounding=ROUND_HALF_UP)
        assets_m = (acc_nw + inv_total).quantize(Q2, rounding=ROUND_HALF_UP)
        nw_m = (assets_m - debts_m).quantize(Q2, rounding=ROUND_HALF_UP)
        series.append(
            {
                "month": m,
                "label": month_label_short(m),
                "assets": assets_m,
                "debts": debts_m,
                "net_worth": nw_m,
            }
        )
    return series


def build_patrimonio_context(
    month: str,
    *,
    fi_params: dict[str, Any] | None = None,
    error_msg: str = "",
) -> dict[str, Any]:
    with db_session() as conn:
        settings = get_settings(conn)
        accounts = compute_account_balances(conn, as_of_month=month, include_archived=False)
        for a in accounts:
            a["owner_label"] = owner_label(str(a.get("owner") or "couple"), settings)

        accounts_total_liquid = sum(
            (a["computed_balance"] for a in accounts if a["is_liquid"] and a["include_in_net_worth"]),
            ZERO,
        ).quantize(Q2, rounding=ROUND_HALF_UP)
        accounts_total_nw = sum(
            (a["computed_balance"] for a in accounts if a["include_in_net_worth"]),
            ZERO,
        ).quantize(Q2, rounding=ROUND_HALF_UP)
        accounts_diff_count = sum(1 for a in accounts if a["has_reconciliation_diff"])

        transfers = fetch_transfers(conn, month=month, limit=60)
        for t in transfers:
            t["amount"] = _d(t["amount"])

        recent_transfers = fetch_transfers(conn, month=None, limit=25)
        for t in recent_transfers:
            t["amount"] = _d(t["amount"])

        debts_raw = fetch_debts(conn)
        all_amorts = fetch_debt_amortizations(conn, limit=300)
        amorts_by_debt: dict[int, list[dict[str, Any]]] = {}
        for am in all_amorts:
            am_item = dict(am)
            am_item["extra_amount"] = _d(am_item["extra_amount"])
            am_item["interest_saved"] = _d(am_item["interest_saved"])
            amorts_by_debt.setdefault(int(am["debt_id"]), []).append(am_item)

        debts: list[dict[str, Any]] = []
        total_debts = ZERO
        for dr in debts_raw:
            did = int(dr["id"])
            bal = _d(dr["current_balance"])
            p_init = _d(dr["principal_initial"])
            rate_pct = _dec_raw(dr["annual_rate_pct"])
            rem_m = int(dr["remaining_months"] or 0)
            sys_key = str(dr["system"] or "price")
            sim_base = simulate_debt_amortization(bal, rate_pct, rem_m, sys_key, extra_amount=ZERO, mode="term")
            paid_pct = (
                min(HUNDRED, max(Decimal("0.0"), ((p_init - bal) / p_init * HUNDRED).quantize(Q1, rounding=ROUND_HALF_UP)))
                if p_init > ZERO
                else ZERO
            )
            debt_item = {
                **dr,
                "owner_label": owner_label(str(dr.get("owner") or "couple"), settings),
                "system_label": DEBT_SYSTEM_LABELS.get(sys_key, sys_key),
                "principal_initial": p_init,
                "current_balance": bal,
                "annual_rate_pct": rate_pct.quantize(Q2, rounding=ROUND_HALF_UP),
                "monthly_rate_pct": sim_base["monthly_rate_pct"],
                "current_installment": sim_base["current_installment"],
                "projected_interest": sim_base["current_total_interest"],
                "paid_pct": paid_pct,
                "amortizations": amorts_by_debt.get(did, []),
            }
            debts.append(debt_item)
            total_debts += bal
        total_debts = total_debts.quantize(Q2, rounding=ROUND_HALF_UP)

        investments_dash = compute_investments_dashboard(conn, month)
        for inv in investments_dash["items"]:
            inv["owner_label"] = owner_label(str(inv.get("owner") or "couple"), settings)

        total_assets = (accounts_total_nw + investments_dash["total_balance"]).quantize(Q2, rounding=ROUND_HALF_UP)
        net_worth = (total_assets - total_debts).quantize(Q2, rounding=ROUND_HALF_UP)

        nw_series = _compute_nw_series(conn, month, months_count=6)
        nw_svg = _build_nw_evolution_svg(nw_series)
        nw_delta = (
            (nw_series[-1]["net_worth"] - nw_series[0]["net_worth"]).quantize(Q2, rounding=ROUND_HALF_UP)
            if len(nw_series) >= 2
            else ZERO
        )

        goals_options = fetch_goals_options(conn)
        expense_options = fetch_expense_entries_options(conn)

    # Defaults calculadora IF
    fp = fi_params or {}
    fi_current = fp.get("current_assets", max(ZERO, net_worth))
    fi_contrib = fp.get("monthly_contribution", max(ZERO, investments_dash["total_net_contribution"]) or Decimal("1000.00"))
    fi_rate = fp.get("annual_real_rate_pct", Decimal("6.0"))
    fi_expense = fp.get("target_monthly_expense", Decimal("6000.00"))
    fi_swr = fp.get("withdrawal_rate_pct", Decimal("4.0"))
    fi_calc = compute_fi_projection(fi_current, fi_contrib, fi_rate, fi_expense, fi_swr)

    return {
        "accounts": accounts,
        "accounts_total_liquid": accounts_total_liquid,
        "accounts_total_nw": accounts_total_nw,
        "accounts_diff_count": accounts_diff_count,
        "transfers": transfers,
        "recent_transfers": recent_transfers,
        "debts": debts,
        "total_debts": total_debts,
        "investments_dash": investments_dash,
        "total_assets": total_assets,
        "net_worth": net_worth,
        "nw_series": nw_series,
        "nw_svg": nw_svg,
        "nw_delta": nw_delta,
        "fi_calc": fi_calc,
        "today_iso": date.today().isoformat(),
        "account_type_labels": ACCOUNT_TYPE_LABELS,
        "debt_system_labels": DEBT_SYSTEM_LABELS,
        "asset_class_labels": ASSET_CLASS_LABELS,
        "goals_options": goals_options,
        "expense_options": expense_options,
        "default_categories": DEFAULT_EXPENSE_CATEGORIES,
        "error_msg": error_msg,
    }
