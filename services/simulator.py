from __future__ import annotations

import math
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP
from typing import Any

from repositories.categories import fetch_categories
from repositories.connection import db_session
from repositories.entries import fetch_entries_for_month
from repositories.goals import fetch_goals_for_month
from repositories.settings import get_effective_split, get_settings
from services.formatting import (
    money_decimal,
    month_label_short,
    parse_brl_amount,
    shift_month,
    valid_month,
)
from services.intelligence import compute_financial_health

LIFE_PHASE_PACKAGES: dict[str, dict[str, Any]] = {
    "morar_juntos": {
        "key": "morar_juntos",
        "title": "Morar juntos",
        "description": "Custos recorrentes típicos de montar e manter o primeiro lar a dois.",
        "items": [
            {"key": "aluguel_cond", "label": "Aluguel + condomínio", "amount": 2600.0},
            {"key": "contas_casa", "label": "Energia, água, gás e internet", "amount": 480.0},
            {"key": "mercado", "label": "Mercado do mês", "amount": 1100.0},
            {"key": "manutencao", "label": "Reserva para casa e limpeza", "amount": 220.0},
        ],
    },
    "pet": {
        "key": "pet",
        "title": "Ter um pet",
        "description": "Alimentação, higiene, vacinas e fundo veterinário mensal.",
        "items": [
            {"key": "racao", "label": "Ração e petiscos", "amount": 240.0},
            {"key": "higiene", "label": "Banho, areia ou tapetes", "amount": 140.0},
            {"key": "vet", "label": "Fundo veterinário e vacinas", "amount": 120.0},
            {"key": "plano", "label": "Plano pet ou remédios", "amount": 90.0},
        ],
    },
    "carro": {
        "key": "carro",
        "title": "Ter um carro",
        "description": "Despesas mensais médias considerando provisão anual de impostos.",
        "items": [
            {"key": "combustivel", "label": "Combustível e estacionamento", "amount": 550.0},
            {"key": "seguro", "label": "Seguro (rateio mensal)", "amount": 240.0},
            {"key": "ipva", "label": "IPVA e licenciamento (rateio mensal)", "amount": 220.0},
            {"key": "revisao", "label": "Manutenção preventiva", "amount": 190.0},
        ],
    },
    "apartamento": {
        "key": "apartamento",
        "title": "Comprar apartamento",
        "description": "Estimativa de prestação e encargos recorrentes de imóvel próprio.",
        "items": [
            {"key": "parcela", "label": "Financiamento (parcela média)", "amount": 2800.0},
            {"key": "condominio", "label": "Condomínio", "amount": 620.0},
            {"key": "iptu", "label": "IPTU (rateio mensal)", "amount": 180.0},
            {"key": "fundo_obra", "label": "Mobília e pequenos ajustes", "amount": 350.0},
        ],
    },
    "filho": {
        "key": "filho",
        "title": "Planejar um filho",
        "description": "Projeção inicial mensal de cuidados, saúde e rotina.",
        "items": [
            {"key": "saude", "label": "Plano de saúde e farmácia", "amount": 580.0},
            {"key": "cuidados", "label": "Fraldas, higiene e alimentação", "amount": 650.0},
            {"key": "creche", "label": "Creche ou rede de apoio", "amount": 1100.0},
            {"key": "enxoval", "label": "Roupas e fundo futuro", "amount": 270.0},
        ],
    },
}


def _dec_param(raw: Any, default: str = "0") -> Decimal:
    if raw is None or str(raw).strip() == "":
        return Decimal(default)
    if isinstance(raw, (int, float, Decimal)):
        return money_decimal(raw)
    parsed = parse_brl_amount(str(raw), allow_zero=True)
    return parsed if parsed is not None else Decimal(default)


def _int_param(raw: Any, default: int, min_v: int, max_v: int) -> int:
    try:
        val = int(str(raw).strip())
    except (TypeError, ValueError):
        return default
    return max(min_v, min(max_v, val))


def _split_pcts(mode: str, custom_p1_pct: float, p1_inc: Decimal, p2_inc: Decimal) -> tuple[float, float]:
    if mode == "equal":
        p1_pct = 50.0
    elif mode == "custom":
        p1_pct = round(max(0.0, min(100.0, float(custom_p1_pct))), 1)
    else:
        base = p1_inc + p2_inc
        p1_pct = round(float(p1_inc / base * Decimal("100")), 1) if base > Decimal("0.00") else 50.0
    return p1_pct, round(100.0 - p1_pct, 1)


def _split_amount(total: Decimal, p1_pct: float) -> tuple[Decimal, Decimal]:
    p1_share = (total * Decimal(str(p1_pct)) / Decimal("100")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    return p1_share, (total - p1_share).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _load_snapshot(month: str) -> dict[str, Any]:
    with db_session() as conn:
        settings = get_settings(conn)
        eff_split = get_effective_split(conn, month, settings)
        entries = fetch_entries_for_month(conn, month)
        goals = fetch_goals_for_month(conn, month)
        categories = fetch_categories(conn)
        health = compute_financial_health(conn, month)

    incomes = [e for e in entries if e["kind"] == "income"]
    expenses = [e for e in entries if e["kind"] == "expense"]

    p1_inc = sum((money_decimal(e["amount"]) for e in incomes if e["owner"] == "p1"), Decimal("0.00"))
    p2_inc = sum((money_decimal(e["amount"]) for e in incomes if e["owner"] == "p2"), Decimal("0.00"))
    couple_inc = sum((money_decimal(e["amount"]) for e in incomes if e["owner"] == "couple"), Decimal("0.00"))
    total_inc = p1_inc + p2_inc + couple_inc

    shared_exp = sum((money_decimal(e["amount"]) for e in expenses if e["owner"] == "couple"), Decimal("0.00"))
    p1_pers_exp = sum((money_decimal(e["amount"]) for e in expenses if e["owner"] == "p1"), Decimal("0.00"))
    p2_pers_exp = sum((money_decimal(e["amount"]) for e in expenses if e["owner"] == "p2"), Decimal("0.00"))
    total_exp = shared_exp + p1_pers_exp + p2_pers_exp

    fixed_shared = sum(
        (
            money_decimal(e["amount"])
            for e in expenses
            if e["owner"] == "couple" and e.get("is_recurring") and not e.get("installment_total")
        ),
        Decimal("0.00"),
    )
    goals_monthly = sum((money_decimal(g.get("monthly_this_month")) for g in goals), Decimal("0.00"))
    free_after_goals = total_inc - total_exp - goals_monthly

    p1_pct, p2_pct = _split_pcts(
        eff_split["split_mode"], float(eff_split["custom_p1_pct"]), p1_inc, p2_inc
    )

    return {
        "month": month,
        "settings": settings,
        "effective_split": eff_split,
        "entries": entries,
        "expenses": expenses,
        "goals": goals,
        "categories": categories,
        "health": health,
        "p1_inc": p1_inc,
        "p2_inc": p2_inc,
        "couple_inc": couple_inc,
        "total_inc": total_inc,
        "shared_exp": shared_exp,
        "fixed_shared": fixed_shared,
        "p1_pers_exp": p1_pers_exp,
        "p2_pers_exp": p2_pers_exp,
        "total_exp": total_exp,
        "goals_monthly": goals_monthly,
        "free_after_goals": free_after_goals,
        "split_p1_pct": p1_pct,
        "split_p2_pct": p2_pct,
    }


def _sim_installment(snap: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    total_amount = _dec_param(params.get("amount"), "1200")
    installments = _int_param(params.get("installments"), 6, 1, 72)
    owner = str(params.get("owner") or "couple")
    if owner not in ("p1", "p2", "couple"):
        owner = "couple"
    category_name = str(params.get("category") or "").strip()

    monthly_parcel = (total_amount / Decimal(str(installments))).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    if owner == "couple":
        p1_add, p2_add = _split_amount(monthly_parcel, snap["split_p1_pct"])
    elif owner == "p1":
        p1_add, p2_add = monthly_parcel, Decimal("0.00")
    else:
        p1_add, p2_add = Decimal("0.00"), monthly_parcel

    new_free = snap["free_after_goals"] - monthly_parcel
    end_month = shift_month(snap["month"], installments - 1)

    cat_impact = None
    if category_name:
        cur_cat_spend = sum(
            (
                money_decimal(e["amount"])
                for e in snap["expenses"]
                if str(e.get("category") or "").strip().lower() == category_name.lower()
            ),
            Decimal("0.00"),
        )
        cat_obj = next(
            (
                c
                for c in snap["categories"]
                if str(c.get("name") or "").strip().lower() == category_name.lower()
            ),
            None,
        )
        target_pct = Decimal(str(cat_obj["target_pct"])) if (cat_obj and float(cat_obj.get("target_pct") or 0) > 0) else Decimal("0")
        limit_amt = (
            (snap["total_inc"] * target_pct / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if (target_pct > Decimal("0") and snap["total_inc"] > Decimal("0"))
            else None
        )
        new_cat_spend = cur_cat_spend + monthly_parcel
        exceeds = bool(limit_amt is not None and new_cat_spend > limit_amt + Decimal("0.01"))
        cat_impact = {
            "category": category_name,
            "current_spend": float(cur_cat_spend),
            "new_spend": float(new_cat_spend),
            "budget_limit": float(limit_amt) if limit_amt is not None else None,
            "exceeds_limit": exceeds,
            "over_by": float(new_cat_spend - limit_amt) if (exceeds and limit_amt is not None) else 0.0,
        }

    return {
        "scenario": "installment",
        "title": "Compra parcelada",
        "summary": (
            f"{installments}x de {monthly_parcel} ({owner}). "
            f"Termina em {month_label_short(end_month)}."
        ),
        "total_amount": float(total_amount),
        "installments": installments,
        "monthly_parcel": float(monthly_parcel),
        "owner": owner,
        "end_month_label": month_label_short(end_month),
        "p1_monthly_impact": float(p1_add),
        "p2_monthly_impact": float(p2_add),
        "free_before": float(snap["free_after_goals"]),
        "free_after": float(new_free),
        "fits_in_month": new_free >= Decimal("0.00"),
        "category_impact": cat_impact,
    }


def _eta_months(remaining: Decimal, monthly: Decimal) -> int | None:
    if remaining <= Decimal("0.00"):
        return 0
    if monthly <= Decimal("0.00"):
        return None
    return int((remaining / monthly).to_integral_value(rounding=ROUND_CEILING))


def _sim_boost_goals(snap: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    extra_total = _dec_param(params.get("extra_monthly"), "300")
    goals = snap["goals"]
    if not goals:
        return {
            "scenario": "boost_goals",
            "title": "Acelerar objetivos",
            "extra_monthly": float(extra_total),
            "items": [],
            "free_before": float(snap["free_after_goals"]),
            "free_after": float(snap["free_after_goals"] - extra_total),
            "message": "Cadastre ao menos um objetivo para simular o ganho de prazo.",
        }

    active_goals = [
        g for g in goals if money_decimal(g["target_amount"]) > money_decimal(g["current_saved"])
    ]
    if not active_goals:
        active_goals = goals

    # Distribui proporcionalmente ao aporte planejado (ou igualmente se todos zero)
    per_goal_extra: dict[int, Decimal] = {}
    n_active = len(active_goals)
    sum_base = sum((money_decimal(g.get("monthly_this_month")) for g in active_goals), Decimal("0.00"))
    assigned = Decimal("0.00")
    for idx, g in enumerate(active_goals):
        gid = int(g["id"])
        if idx == n_active - 1:
            share = extra_total - assigned
        elif sum_base > Decimal("0.00"):
            share = (extra_total * money_decimal(g.get("monthly_this_month")) / sum_base).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
        else:
            share = (extra_total / Decimal(str(n_active))).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
        per_goal_extra[gid] = max(Decimal("0.00"), share)
        assigned += per_goal_extra[gid]

    items: list[dict[str, Any]] = []
    for g in goals:
        gid = int(g["id"])
        target_amt = money_decimal(g["target_amount"])
        saved_amt = money_decimal(g["current_saved"])
        remaining = max(Decimal("0.00"), target_amt - saved_amt)
        base_m = money_decimal(g.get("monthly_this_month"))
        add_m = per_goal_extra.get(gid, Decimal("0.00"))
        new_m = base_m + add_m

        old_eta = _eta_months(remaining, base_m)
        new_eta = _eta_months(remaining, new_m)
        months_saved = (old_eta - new_eta) if (old_eta is not None and new_eta is not None) else None

        items.append(
            {
                "id": gid,
                "title": g["title"],
                "remaining": float(remaining),
                "current_monthly": float(base_m),
                "extra_monthly": float(add_m),
                "new_monthly": float(new_m),
                "old_eta_months": old_eta,
                "new_eta_months": new_eta,
                "old_eta_label": month_label_short(shift_month(snap["month"], old_eta)) if old_eta is not None else "Sem previsão",
                "new_eta_label": month_label_short(shift_month(snap["month"], new_eta)) if new_eta is not None else "Sem previsão",
                "months_saved": months_saved,
            }
        )

    return {
        "scenario": "boost_goals",
        "title": "Acelerar objetivos",
        "extra_monthly": float(extra_total),
        "free_before": float(snap["free_after_goals"]),
        "free_after": float(snap["free_after_goals"] - extra_total),
        "fits_in_month": (snap["free_after_goals"] - extra_total) >= Decimal("0.00"),
        "items": items,
        "message": "",
    }


def _sim_income_drop(snap: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    partner = str(params.get("partner") or "p1")
    if partner not in ("p1", "p2", "both"):
        partner = "p1"
    drop_pct_raw = _dec_param(params.get("drop_pct"), "20")
    drop_pct = max(Decimal("0"), min(Decimal("100"), drop_pct_raw))

    if partner == "p1":
        lost = (snap["p1_inc"] * drop_pct / Decimal("100")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        partner_label = snap["settings"]["partner1_name"]
    elif partner == "p2":
        lost = (snap["p2_inc"] * drop_pct / Decimal("100")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        partner_label = snap["settings"]["partner2_name"]
    else:
        lost = (snap["total_inc"] * drop_pct / Decimal("100")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        partner_label = "Casal"

    new_inc = snap["total_inc"] - lost
    new_free_with_goals = new_inc - snap["total_exp"] - snap["goals_monthly"]
    new_free_no_goals = new_inc - snap["total_exp"]
    monthly_deficit = abs(new_free_no_goals) if new_free_no_goals < Decimal("0.00") else Decimal("0.00")

    reserve_bal = money_decimal(snap["health"]["reserve"]["balance"])
    essential_monthly = money_decimal(snap["health"]["reserve"]["essential_monthly"])
    reserve_months_burn = None
    if monthly_deficit > Decimal("0.00") and reserve_bal > Decimal("0.00"):
        reserve_months_burn = float(
            (reserve_bal / monthly_deficit).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
        )
    elif monthly_deficit == Decimal("0.00") and essential_monthly > Decimal("0.00"):
        reserve_months_burn = float(snap["health"]["reserve"]["months_covered"])

    return {
        "scenario": "income_drop",
        "title": "Queda de renda",
        "partner": partner,
        "partner_label": partner_label,
        "drop_pct": float(drop_pct),
        "lost_amount": float(lost),
        "income_before": float(snap["total_inc"]),
        "income_after": float(new_inc),
        "free_with_goals": float(new_free_with_goals),
        "free_without_goals": float(new_free_no_goals),
        "monthly_deficit": float(monthly_deficit),
        "reserve_balance": float(reserve_bal),
        "reserve_months_covered": reserve_months_burn,
        "is_sustainable": new_free_no_goals >= Decimal("0.00"),
    }


def _sim_split_compare(snap: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    manual_p1 = float(max(Decimal("0"), min(Decimal("100"), _dec_param(params.get("manual_p1_pct"), "60"))))
    p1_name = snap["settings"]["partner1_name"]
    p2_name = snap["settings"]["partner2_name"]

    p1_inc = snap["p1_inc"]
    p2_inc = snap["p2_inc"]
    couple_inc = snap["couple_inc"]
    shared = snap["shared_exp"]
    fixed_shared = snap["fixed_shared"]

    # 1. Proporcional
    prop_p1_pct, prop_p2_pct = _split_pcts("proportional", 50.0, p1_inc, p2_inc)
    prop_p1_sh, prop_p2_sh = _split_amount(shared, prop_p1_pct)

    # 2. 50/50
    eq_p1_sh, eq_p2_sh = _split_amount(shared, 50.0)

    # 3. Manual
    man_p1_pct, man_p2_pct = round(manual_p1, 1), round(100.0 - manual_p1, 1)
    man_p1_sh, man_p2_sh = _split_amount(shared, man_p1_pct)

    # 4. Renda conjunta abatendo fixos primeiro
    pool_after_fixed = max(Decimal("0.00"), couple_inc - fixed_shared)
    shared_remaining = max(Decimal("0.00"), shared - couple_inc)
    joint_p1_pct, joint_p2_pct = _split_pcts("proportional", 50.0, p1_inc, p2_inc)
    joint_p1_sh, joint_p2_sh = _split_amount(shared_remaining, joint_p1_pct)

    def _row(key: str, label: str, p1_pct: float, p2_pct: float, p1_sh: Decimal, p2_sh: Decimal, note: str) -> dict[str, Any]:
        p1_left = p1_inc - p1_sh - snap["p1_pers_exp"]
        p2_left = p2_inc - p2_sh - snap["p2_pers_exp"]
        return {
            "key": key,
            "label": label,
            "p1_pct": p1_pct,
            "p2_pct": p2_pct,
            "p1_share": float(p1_sh),
            "p2_share": float(p2_sh),
            "p1_leftover": float(p1_left),
            "p2_leftover": float(p2_left),
            "note": note,
        }

    modes = [
        _row(
            "proportional",
            "Proporcional à renda",
            prop_p1_pct,
            prop_p2_pct,
            prop_p1_sh,
            prop_p2_sh,
            "Cada um paga na proporção do que recebe.",
        ),
        _row(
            "equal",
            "50 / 50",
            50.0,
            50.0,
            eq_p1_sh,
            eq_p2_sh,
            "Divide igualmente as contas do casal.",
        ),
        _row(
            "custom",
            f"Manual ({man_p1_pct:.0f}% / {man_p2_pct:.0f}%)",
            man_p1_pct,
            man_p2_pct,
            man_p1_sh,
            man_p2_sh,
            "Porcentagem personalizada escolhida pelo casal.",
        ),
        _row(
            "offset_shared",
            "Renda conjunta abatendo fixos",
            joint_p1_pct,
            joint_p2_pct,
            joint_p1_sh,
            joint_p2_sh,
            f"Usa {float(couple_inc):.2f} de entrada do casal antes de ratear o restante (sobra após fixos: {float(pool_after_fixed):.2f}).",
        ),
    ]

    return {
        "scenario": "split_compare",
        "title": "Comparador de divisão",
        "p1_name": p1_name,
        "p2_name": p2_name,
        "shared_expenses": float(shared),
        "couple_income": float(couple_inc),
        "manual_p1_pct": manual_p1,
        "modes": modes,
    }


def _sim_life_phase(snap: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    pkg_key = str(params.get("package") or "morar_juntos")
    if pkg_key not in LIFE_PHASE_PACKAGES:
        pkg_key = "morar_juntos"
    pkg = LIFE_PHASE_PACKAGES[pkg_key]

    items_out: list[dict[str, Any]] = []
    added_monthly = Decimal("0.00")
    for it in pkg["items"]:
        override_key = f"item_{it['key']}"
        val = _dec_param(params.get(override_key), str(it["amount"]))
        if val < Decimal("0.00"):
            val = Decimal("0.00")
        added_monthly += val
        items_out.append(
            {
                "key": it["key"],
                "label": it["label"],
                "amount": float(val),
            }
        )

    p1_add, p2_add = _split_amount(added_monthly, snap["split_p1_pct"])
    new_free = snap["free_after_goals"] - added_monthly
    annual_cost = (added_monthly * Decimal("12")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    return {
        "scenario": "life_phase",
        "title": f"Fase de vida: {pkg['title']}",
        "package": pkg_key,
        "package_title": pkg["title"],
        "package_desc": pkg["description"],
        "items": items_out,
        "monthly_total": float(added_monthly),
        "annual_total": float(annual_cost),
        "p1_monthly_impact": float(p1_add),
        "p2_monthly_impact": float(p2_add),
        "free_before": float(snap["free_after_goals"]),
        "free_after": float(new_free),
        "fits_in_month": new_free >= Decimal("0.00"),
    }


def run_simulation(scenario: str, params: dict[str, Any], month: str) -> dict[str, Any]:
    """Executa simulações 100% em memória sobre dados reais, com zero escrita no SQLite."""
    target = valid_month(month)
    snap = _load_snapshot(target)
    clean_params = params or {}

    if scenario == "boost_goals":
        res = _sim_boost_goals(snap, clean_params)
    elif scenario == "income_drop":
        res = _sim_income_drop(snap, clean_params)
    elif scenario == "split_compare":
        res = _sim_split_compare(snap, clean_params)
    elif scenario == "life_phase":
        res = _sim_life_phase(snap, clean_params)
    else:
        res = _sim_installment(snap, clean_params)

    res["month"] = target
    res["month_label"] = month_label_short(target)
    res["p1_name"] = snap["settings"]["partner1_name"]
    res["p2_name"] = snap["settings"]["partner2_name"]
    res["split_p1_pct"] = snap["split_p1_pct"]
    res["split_p2_pct"] = snap["split_p2_pct"]
    return res
