from __future__ import annotations

import sqlite3
import statistics
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from repositories.categories import fetch_categories, fetch_macros
from repositories.entries import fetch_entries_for_month
from repositories.goals import fetch_goals_for_month
from repositories.settings import get_settings
from services.formatting import (
    effective_day,
    money_decimal,
    month_diff,
    month_label_short,
    shift_month,
    valid_month,
)

ESSENTIAL_FALLBACK_NAMES = {
    "moradia",
    "aluguel",
    "condominio",
    "condomínio",
    "energia",
    "luz",
    "agua",
    "água",
    "gas",
    "gás",
    "internet",
    "mercado",
    "supermercado",
    "alimentacao",
    "alimentação",
    "saude",
    "saúde",
    "farmacia",
    "farmácia",
    "plano de saude",
    "plano de saúde",
    "transporte",
    "combustivel",
    "combustível",
    "educacao",
    "educação",
    "escola",
    "faculdade",
    "seguro",
    "impostos",
    "iptu",
    "ipva",
}


def _to_dec_pct(part: Decimal, whole: Decimal) -> Decimal:
    if whole <= Decimal("0.00"):
        return Decimal("0.0")
    return (part / whole * Decimal("100")).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def _build_category_essential_map(
    categories: list[dict[str, Any]],
    macros: list[dict[str, Any]],
) -> dict[str, bool]:
    macro_essential = {int(m["id"]): bool(m.get("is_essential")) for m in macros}
    has_any_essential_macro = any(macro_essential.values())
    out: dict[str, bool] = {}
    for c in categories:
        name_key = str(c.get("name") or "").strip().lower()
        macro_id = c.get("macro_id")
        if has_any_essential_macro and macro_id is not None and int(macro_id) in macro_essential:
            out[name_key] = macro_essential[int(macro_id)]
        elif has_any_essential_macro:
            out[name_key] = False
        else:
            out[name_key] = name_key in ESSENTIAL_FALLBACK_NAMES
    return out


def _is_essential_category(cat_name: str, essential_map: dict[str, bool]) -> bool:
    key = str(cat_name or "").strip().lower()
    if key in essential_map:
        return essential_map[key]
    return key in ESSENTIAL_FALLBACK_NAMES


def _months_with_expenses(conn: sqlite3.Connection, months: list[str]) -> dict[str, list[dict[str, Any]]]:
    cache: dict[str, list[dict[str, Any]]] = {}
    for m in months:
        rows = fetch_entries_for_month(conn, m)
        cache[m] = rows
    return cache


def _month_expense_by_category(entries: list[dict[str, Any]]) -> dict[str, Decimal]:
    totals: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
    for e in entries:
        if e["kind"] != "expense":
            continue
        cat = str(e.get("category") or "Outros").strip() or "Outros"
        totals[cat] += money_decimal(e["amount"])
    return totals


def _month_expense_by_entry_id(entries: list[dict[str, Any]]) -> dict[int, Decimal]:
    totals: dict[int, Decimal] = {}
    for e in entries:
        if e["kind"] != "expense":
            continue
        totals[int(e["id"])] = money_decimal(e["amount"])
    return totals


def _estimate_essential_monthly_cost(
    entries: list[dict[str, Any]],
    essential_map: dict[str, bool],
) -> Decimal:
    essential_total = Decimal("0.00")
    fixed_fallback = Decimal("0.00")
    total_exp = Decimal("0.00")
    for e in entries:
        if e["kind"] != "expense":
            continue
        amt = money_decimal(e["amount"])
        total_exp += amt
        if e.get("is_recurring") and not e.get("installment_total"):
            fixed_fallback += amt
        if _is_essential_category(str(e.get("category") or ""), essential_map):
            essential_total += amt
    if essential_total > Decimal("0.00"):
        return essential_total
    if fixed_fallback > Decimal("0.00"):
        return fixed_fallback
    return total_exp


def detect_anomalies(conn: sqlite3.Connection, month: str) -> dict[str, Any]:
    target = valid_month(month)
    hist_months = [shift_month(target, -i) for i in range(6, 0, -1)]
    all_months = hist_months + [target]
    cache = _months_with_expenses(conn, all_months)

    cur_entries = cache[target]
    cur_expenses = [e for e in cur_entries if e["kind"] == "expense"]

    active_hist_months = [
        m for m in hist_months if any(e["kind"] == "expense" for e in cache[m])
    ]
    has_sufficient_history = len(active_hist_months) >= 3

    cat_spikes: list[dict[str, Any]] = []
    consecutive_increases: list[dict[str, Any]] = []

    if has_sufficient_history:
        hist_cat_totals = {m: _month_expense_by_category(cache[m]) for m in active_hist_months}
        cur_cat_totals = _month_expense_by_category(cur_entries)

        for cat_name, cur_val in sorted(cur_cat_totals.items(), key=lambda kv: kv[1], reverse=True):
            series = [
                float(hist_cat_totals[m].get(cat_name, Decimal("0.00")))
                for m in active_hist_months
                if hist_cat_totals[m].get(cat_name, Decimal("0.00")) > Decimal("0.00")
            ]
            if len(series) < 3:
                continue
            med = Decimal(str(round(statistics.median(series), 2))).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            if med <= Decimal("0.00"):
                continue
            diff = cur_val - med
            ratio_pct = ((diff / med) * Decimal("100")).quantize(
                Decimal("0.1"), rounding=ROUND_HALF_UP
            )
            if ratio_pct > Decimal("25.0"):
                cat_spikes.append(
                    {
                        "category": cat_name,
                        "current": float(cur_val),
                        "median": float(med),
                        "diff": float(diff),
                        "pct_above": float(ratio_pct),
                        "history_count": len(series),
                    }
                )

        # Aumentos consecutivos em 2+ meses (m-2 < m-1 < m)
        m_prev2 = shift_month(target, -2)
        m_prev1 = shift_month(target, -1)
        t_prev2 = _month_expense_by_category(cache[m_prev2])
        t_prev1 = _month_expense_by_category(cache[m_prev1])
        t_cur = cur_cat_totals

        for cat_name, v_cur in t_cur.items():
            v1 = t_prev1.get(cat_name, Decimal("0.00"))
            v2 = t_prev2.get(cat_name, Decimal("0.00"))
            if v2 > Decimal("0.00") and v1 > v2 and v_cur > v1:
                streak = 2
                total_gain = v_cur - v2
                gain_pct = ((total_gain / v2) * Decimal("100")).quantize(
                    Decimal("0.1"), rounding=ROUND_HALF_UP
                )
                # Verifica se ha um 3o mes consecutivo
                m_prev3 = shift_month(target, -3)
                v3 = _month_expense_by_category(cache[m_prev3]).get(cat_name, Decimal("0.00"))
                if v3 > Decimal("0.00") and v2 > v3:
                    streak = 3
                consecutive_increases.append(
                    {
                        "category": cat_name,
                        "months_streak": streak,
                        "start_label": month_label_short(m_prev2),
                        "start_value": float(v2),
                        "mid_value": float(v1),
                        "current_value": float(v_cur),
                        "total_gain": float(total_gain),
                        "gain_pct": float(gain_pct),
                    }
                )
        consecutive_increases.sort(key=lambda x: x["total_gain"], reverse=True)

    # Possiveis duplicidades no mes (mesma categoria + mesmo valor + <=2 dias diff)
    duplicates: list[dict[str, Any]] = []
    seen_pairs: set[tuple[int, int]] = set()
    for i in range(len(cur_expenses)):
        a = cur_expenses[i]
        a_amt = money_decimal(a["amount"])
        a_cat = str(a.get("category") or "").strip().lower()
        a_day = int(a.get("display_day") or effective_day(int(a["due_day"]), target))
        for j in range(i + 1, len(cur_expenses)):
            b = cur_expenses[j]
            b_amt = money_decimal(b["amount"])
            b_cat = str(b.get("category") or "").strip().lower()
            if a_cat != b_cat or a_amt != b_amt:
                continue
            b_day = int(b.get("display_day") or effective_day(int(b["due_day"]), target))
            day_diff = abs(a_day - b_day)
            if day_diff <= 2:
                pair_key = (min(int(a["id"]), int(b["id"])), max(int(a["id"]), int(b["id"])))
                if pair_key not in seen_pairs:
                    seen_pairs.add(pair_key)
                    duplicates.append(
                        {
                            "category": a.get("category") or "Outros",
                            "amount": float(a_amt),
                            "day_diff": day_diff,
                            "title_a": a["title"],
                            "day_a": a_day,
                            "title_b": b["title"],
                            "day_b": b_day,
                            "entry_a_id": int(a["id"]),
                            "entry_b_id": int(b["id"]),
                        }
                    )

    # Assinaturas recorrentes >= 6 meses sem revisao (valor base inalterado)
    stale_subscriptions: list[dict[str, Any]] = []
    for e in cur_expenses:
        if not e.get("is_recurring") or e.get("installment_total"):
            continue
        start_m = str(e.get("start_month") or "")
        if not start_m:
            continue
        age_months = month_diff(start_m, target) + 1
        if age_months < 6:
            continue
        base_amt = money_decimal(e.get("base_amount") if e.get("base_amount") is not None else e["amount"])
        recent_overrides = conn.execute(
            """
            SELECT COUNT(*) AS cnt FROM entry_months
            WHERE entry_id = ? AND month >= ? AND month <= ? AND actual_amount IS NOT NULL
            """,
            (int(e["id"]), shift_month(target, -5), target),
        ).fetchone()
        if int(recent_overrides["cnt"] if recent_overrides else 0) == 0:
            stale_subscriptions.append(
                {
                    "entry_id": int(e["id"]),
                    "title": e["title"],
                    "category": e.get("category") or "Outros",
                    "amount": float(base_amt),
                    "annual_amount": float((base_amt * Decimal("12")).quantize(Decimal("0.01"))),
                    "active_months": age_months,
                    "start_label": month_label_short(start_m),
                }
            )
    stale_subscriptions.sort(key=lambda x: x["annual_amount"], reverse=True)

    total_count = (
        len(cat_spikes)
        + len(consecutive_increases)
        + len(duplicates)
        + len(stale_subscriptions)
    )
    return {
        "month": target,
        "has_sufficient_history": has_sufficient_history,
        "history_months_found": len(active_hist_months),
        "category_spikes": cat_spikes,
        "consecutive_increases": consecutive_increases,
        "duplicates": duplicates,
        "stale_subscriptions": stale_subscriptions,
        "total_count": total_count,
    }


def compute_financial_health(conn: sqlite3.Connection, month: str) -> dict[str, Any]:
    target = valid_month(month)
    settings = get_settings(conn)
    entries = fetch_entries_for_month(conn, target)
    goals = fetch_goals_for_month(conn, target)
    categories = fetch_categories(conn)
    macros = fetch_macros(conn)
    essential_map = _build_category_essential_map(categories, macros)

    total_inc = sum(
        (money_decimal(e["amount"]) for e in entries if e["kind"] == "income"),
        Decimal("0.00"),
    )
    total_exp = sum(
        (money_decimal(e["amount"]) for e in entries if e["kind"] == "expense"),
        Decimal("0.00"),
    )
    fixed_exp = sum(
        (
            money_decimal(e["amount"])
            for e in entries
            if e["kind"] == "expense" and e.get("is_recurring") and not e.get("installment_total")
        ),
        Decimal("0.00"),
    )
    card_or_inst_exp = sum(
        (
            money_decimal(e["amount"])
            for e in entries
            if e["kind"] == "expense"
            and (e.get("payment_method") == "card" or bool(e.get("installment_total")))
        ),
        Decimal("0.00"),
    )

    goals_planned = sum(
        (money_decimal(g.get("monthly_this_month")) for g in goals),
        Decimal("0.00"),
    )
    goals_contributed = sum(
        (
            money_decimal(g.get("monthly_this_month"))
            for g in goals
            if g.get("is_contributed")
        ),
        Decimal("0.00"),
    )

    has_income = total_inc > Decimal("0.00")

    # 1. Taxa de Poupanca (peso 20)
    if has_income:
        saved_base = max(Decimal("0.00"), goals_planned)
        free_after_all = total_inc - total_exp - goals_planned
        if free_after_all > Decimal("0.00"):
            saved_base += free_after_all
        savings_rate = _to_dec_pct(saved_base, total_inc)
        if savings_rate >= Decimal("20.0"):
            p1_score = 20
        elif savings_rate >= Decimal("10.0"):
            p1_score = int(12 + (float(savings_rate) - 10.0) * 0.8)
        elif savings_rate > Decimal("0.0"):
            p1_score = int(float(savings_rate) * 1.2)
        else:
            p1_score = 0
        p1_status = "good" if p1_score >= 15 else ("warn" if p1_score >= 8 else "alert")
    else:
        savings_rate = Decimal("0.0")
        p1_score = 0
        p1_status = "empty"

    # 2. Peso dos Fixos (peso 20)
    if has_income:
        fixed_pct = _to_dec_pct(fixed_exp, total_inc)
        if fixed_pct <= Decimal("50.0"):
            p2_score = 20
        elif fixed_pct <= Decimal("65.0"):
            p2_score = max(10, int(20 - (float(fixed_pct) - 50.0) * 0.66))
        elif fixed_pct <= Decimal("80.0"):
            p2_score = max(2, int(10 - (float(fixed_pct) - 65.0) * 0.53))
        else:
            p2_score = 0
        p2_status = "good" if p2_score >= 15 else ("warn" if p2_score >= 9 else "alert")
    else:
        fixed_pct = Decimal("0.0")
        p2_score = 0
        p2_status = "empty"

    # 3. Cobertura da Reserva (peso 20) + Termometro da Reserva
    target_months = max(1, int(settings.get("emergency_target_months") or 6))
    essential_monthly = _estimate_essential_monthly_cost(entries, essential_map)
    emergency_goals = [g for g in goals if g.get("is_emergency_fund")]
    if not emergency_goals:
        emergency_goals = [
            g for g in goals if "reserva" in str(g.get("title") or "").lower()
        ]
    reserve_balance = sum(
        (money_decimal(g.get("current_saved")) for g in emergency_goals),
        Decimal("0.00"),
    )
    if essential_monthly > Decimal("0.00"):
        reserve_months = (reserve_balance / essential_monthly).quantize(
            Decimal("0.1"), rounding=ROUND_HALF_UP
        )
        coverage_ratio = min(Decimal("1.0"), reserve_months / Decimal(str(target_months)))
        p3_score = int((coverage_ratio * Decimal("20")).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        p3_status = "good" if reserve_months >= Decimal(str(target_months)) else (
            "warn" if reserve_months >= Decimal(str(max(1, target_months // 2))) else "alert"
        )
        thermometer_pct = min(
            100.0,
            float((reserve_months / Decimal(str(target_months)) * Decimal("100")).quantize(Decimal("0.1"))),
        )
    else:
        reserve_months = Decimal("0.0")
        p3_score = 0
        p3_status = "empty"
        thermometer_pct = 0.0

    # 4. Comprometimento com Cartao/Parcelas (peso 20)
    if has_income:
        card_pct = _to_dec_pct(card_or_inst_exp, total_inc)
        if card_pct <= Decimal("20.0"):
            p4_score = 20
        elif card_pct <= Decimal("35.0"):
            p4_score = max(10, int(20 - (float(card_pct) - 20.0) * 0.66))
        elif card_pct <= Decimal("55.0"):
            p4_score = max(2, int(10 - (float(card_pct) - 35.0) * 0.4))
        else:
            p4_score = 0
        p4_status = "good" if p4_score >= 15 else ("warn" if p4_score >= 9 else "alert")
    else:
        card_pct = Decimal("0.0")
        p4_score = 0
        p4_status = "empty"

    # 5. Aderencia as Metas % (peso 20)
    cats_with_budget = [c for c in categories if float(c.get("target_pct") or 0.0) > 0]
    cat_totals = _month_expense_by_category(entries)
    goals_target_pct = Decimal(str(settings.get("goals_target_pct") or 0.0))

    if has_income and (cats_with_budget or goals_target_pct > Decimal("0.0")):
        checks = 0
        passed = 0
        for c in cats_with_budget:
            checks += 1
            limit_val = (total_inc * Decimal(str(c["target_pct"])) / Decimal("100")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            actual_val = cat_totals.get(str(c["name"]).strip(), Decimal("0.00"))
            if actual_val <= limit_val + Decimal("0.01"):
                passed += 1
        if goals_target_pct > Decimal("0.0"):
            checks += 1
            target_goal_amt = (total_inc * goals_target_pct / Decimal("100")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            if goals_planned >= target_goal_amt - Decimal("0.01"):
                passed += 1
        adherence_pct = (
            Decimal(str(passed)) / Decimal(str(checks)) * Decimal("100")
        ).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
        p5_score = int((adherence_pct * Decimal("0.20")).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        p5_status = "good" if adherence_pct >= Decimal("80.0") else ("warn" if adherence_pct >= Decimal("50.0") else "alert")
    else:
        adherence_pct = Decimal("0.0")
        p5_score = 0
        p5_status = "empty"

    pillars = [
        {
            "key": "savings_rate",
            "label": "Taxa de Poupança",
            "score": p1_score,
            "max_score": 20,
            "value_label": f"{str(savings_rate).replace('.', ',')}%",
            "detail": "Meta saudável: guardar 20% ou mais da renda mensal (objetivos + sobra livre)."
            if has_income
            else "Adicione entradas no mês para calcular.",
            "status": p1_status,
        },
        {
            "key": "fixed_weight",
            "label": "Peso dos Fixos",
            "score": p2_score,
            "max_score": 20,
            "value_label": f"{str(fixed_pct).replace('.', ',')}%",
            "detail": "Custos recorrentes até 50% da renda deixam o orçamento respirar melhor."
            if has_income
            else "Adicione entradas e contas fixas para calcular.",
            "status": p2_status,
        },
        {
            "key": "reserve_coverage",
            "label": "Cobertura da Reserva",
            "score": p3_score,
            "max_score": 20,
            "value_label": f"{str(reserve_months).replace('.', ',')} / {target_months} meses",
            "detail": "Saldo marcado como reserva dividido pelo custo essencial mensal."
            if essential_monthly > Decimal("0.00")
            else "Defina despesas essenciais para medir a cobertura.",
            "status": p3_status,
        },
        {
            "key": "card_commitment",
            "label": "Cartão e Parcelas",
            "score": p4_score,
            "max_score": 20,
            "value_label": f"{str(card_pct).replace('.', ',')}%",
            "detail": "Manter faturas e parcelamentos até 20% da renda protege os próximos meses."
            if has_income
            else "Adicione entradas no mês para calcular.",
            "status": p4_status,
        },
        {
            "key": "budget_adherence",
            "label": "Aderência às Metas",
            "score": p5_score,
            "max_score": 20,
            "value_label": f"{str(adherence_pct).replace('.', ',')}%",
            "detail": "Percentual de tetos por categoria e meta de objetivos respeitados no mês."
            if p5_status != "empty"
            else "Configure metas de categoria ou de objetivos para acompanhar.",
            "status": p5_status,
        },
    ]

    total_score = sum(p["score"] for p in pillars)
    active_pillars = [p for p in pillars if p["status"] != "empty"]
    if not active_pillars:
        health_label = "Sem dados suficientes"
        health_tone = "empty"
    elif total_score >= 80:
        health_label = "Respirando com folga"
        health_tone = "good"
    elif total_score >= 60:
        health_label = "Caminho equilibrado"
        health_tone = "warn"
    elif total_score >= 40:
        health_label = "Pede atenção gentil"
        health_tone = "warn"
    else:
        health_label = "Mês apertado"
        health_tone = "alert"

    return {
        "month": target,
        "has_data": bool(active_pillars),
        "score": total_score,
        "max_score": 100,
        "label": health_label,
        "tone": health_tone,
        "pillars": pillars,
        "totals": {
            "income": float(total_inc),
            "expenses": float(total_exp),
            "fixed": float(fixed_exp),
            "card_or_installment": float(card_or_inst_exp),
            "goals_planned": float(goals_planned),
            "goals_contributed": float(goals_contributed),
        },
        "reserve": {
            "balance": float(reserve_balance),
            "essential_monthly": float(essential_monthly),
            "months_covered": float(reserve_months),
            "target_months": target_months,
            "thermometer_pct": thermometer_pct,
            "has_reserve_goal": bool(emergency_goals),
        },
    }


def compute_personal_inflation(conn: sqlite3.Connection, month: str) -> dict[str, Any]:
    target = valid_month(month)
    # Verifica quantos meses distintos nos ultimos 12m tem despesas reais
    months_back = [shift_month(target, -i) for i in range(12, 0, -1)]
    active_months: list[str] = []
    entries_by_month: dict[str, list[dict[str, Any]]] = {}
    for m in months_back + [target]:
        rows = fetch_entries_for_month(conn, m)
        entries_by_month[m] = rows
        if m != target and any(e["kind"] == "expense" for e in rows):
            active_months.append(m)

    if len(active_months) < 3:
        return {
            "month": target,
            "has_data": False,
            "history_months": len(active_months),
            "ref_6m": None,
            "ref_12m": None,
            "overall_6m_pct": None,
            "overall_12m_pct": None,
            "basket_count": 0,
            "top_increases": [],
            "message": "Precisamos de pelo menos 3 meses anteriores com despesas registradas para calcular a inflação pessoal da casa.",
        }

    ref_12m = shift_month(target, -12)
    ref_6m = shift_month(target, -6)
    has_12m = ref_12m in active_months
    has_6m = ref_6m in active_months
    fallback_ref = active_months[0]
    chosen_ref = ref_6m if has_6m else fallback_ref

    cur_map = _month_expense_by_category(entries_by_month[target])
    ref_6_map = _month_expense_by_category(entries_by_month[chosen_ref])
    ref_12_map = _month_expense_by_category(entries_by_month[ref_12m]) if has_12m else {}

    def _compare_baskets(cur_d: dict[str, Decimal], old_d: dict[str, Decimal]) -> tuple[Decimal | None, list[dict[str, Any]]]:
        common = [k for k in cur_d if k in old_d and old_d[k] > Decimal("0.00") and cur_d[k] > Decimal("0.00")]
        if not common:
            return None, []
        sum_cur = sum((cur_d[k] for k in common), Decimal("0.00"))
        sum_old = sum((old_d[k] for k in common), Decimal("0.00"))
        overall = ((sum_cur - sum_old) / sum_old * Decimal("100")).quantize(
            Decimal("0.1"), rounding=ROUND_HALF_UP
        ) if sum_old > Decimal("0.00") else None
        items: list[dict[str, Any]] = []
        for k in common:
            delta = cur_d[k] - old_d[k]
            pct = ((delta / old_d[k]) * Decimal("100")).quantize(
                Decimal("0.1"), rounding=ROUND_HALF_UP
            )
            items.append(
                {
                    "category": k,
                    "old_value": float(old_d[k]),
                    "current_value": float(cur_d[k]),
                    "diff": float(delta),
                    "pct_change": float(pct),
                }
            )
        items.sort(key=lambda x: x["pct_change"], reverse=True)
        return overall, items

    overall_6m, items_6m = _compare_baskets(cur_map, ref_6_map)
    overall_12m, items_12m = _compare_baskets(cur_map, ref_12_map) if has_12m else (None, [])
    top_increases = [it for it in items_6m if it["pct_change"] > 0][:5]

    return {
        "month": target,
        "has_data": bool(items_6m),
        "history_months": len(active_months),
        "ref_6m": chosen_ref,
        "ref_6m_label": month_label_short(chosen_ref),
        "is_exact_6m": has_6m,
        "ref_12m": ref_12m if has_12m else None,
        "ref_12m_label": month_label_short(ref_12m) if has_12m else None,
        "overall_6m_pct": float(overall_6m) if overall_6m is not None else None,
        "overall_12m_pct": float(overall_12m) if overall_12m is not None else None,
        "basket_count": len(items_6m),
        "top_increases": top_increases,
        "all_items": items_6m,
        "items_12m": items_12m[:5],
        "message": "" if items_6m else "Não há categorias em comum entre o mês atual e o período de referência.",
    }


def compute_cafezinho_effect(
    conn: sqlite3.Connection,
    month: str,
    max_ticket: float = 50.0,
) -> dict[str, Any]:
    target = valid_month(month)
    limit = money_decimal(max_ticket if max_ticket and max_ticket > 0 else 50.0)
    entries = fetch_entries_for_month(conn, target)
    categories = fetch_categories(conn)
    macros = fetch_macros(conn)
    essential_map = _build_category_essential_map(categories, macros)

    groups: dict[str, dict[str, Any]] = {}
    total_monthly = Decimal("0.00")
    total_count = 0

    for e in entries:
        if e["kind"] != "expense":
            continue
        amt = money_decimal(e["amount"])
        if amt <= Decimal("0.00") or amt > limit:
            continue
        cat_name = str(e.get("category") or "Outros").strip() or "Outros"
        if _is_essential_category(cat_name, essential_map):
            continue
        # Ignora parcelas de bens duraveis
        if e.get("installment_total"):
            continue
        key = cat_name.lower()
        if key not in groups:
            groups[key] = {
                "category": cat_name,
                "count": 0,
                "total": Decimal("0.00"),
                "items": [],
            }
        groups[key]["count"] += 1
        groups[key]["total"] += amt
        groups[key]["items"].append({"title": e["title"], "amount": float(amt)})
        total_monthly += amt
        total_count += 1

    group_list: list[dict[str, Any]] = []
    for g in groups.values():
        g_tot = g["total"]
        g_ann = (g_tot * Decimal("12")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        g_avg = (g_tot / Decimal(str(g["count"]))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        group_list.append(
            {
                "category": g["category"],
                "count": g["count"],
                "avg_ticket": float(g_avg),
                "monthly_total": float(g_tot),
                "annual_total": float(g_ann),
                "items": g["items"][:5],
            }
        )
    group_list.sort(key=lambda x: x["monthly_total"], reverse=True)

    annual_total = (total_monthly * Decimal("12")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return {
        "month": target,
        "max_ticket": float(limit),
        "has_data": total_count > 0,
        "total_count": total_count,
        "monthly_total": float(total_monthly),
        "annual_total": float(annual_total),
        "groups": group_list,
    }


def build_pomar_svg_spec(goal_pct: float) -> dict[str, Any]:
    pct = max(0.0, min(100.0, float(goal_pct or 0.0)))
    if pct >= 100.0:
        stage = 5
        stage_label = "Galho carregado"
        stage_desc = "Meta concluída! O galho está cheio de cerejas maduras."
    elif pct >= 75.0:
        stage = 4
        stage_label = "Cerejas formando"
        stage_desc = "Quase lá: as cerejas já estão ganhando cor no galho."
    elif pct >= 50.0:
        stage = 3
        stage_label = "Flores rosa"
        stage_desc = "Metade do caminho: o galho já abriu flores de cerejeira."
    elif pct >= 25.0:
        stage = 2
        stage_label = "Folhas verdes"
        stage_desc = "Ritmo firme: as folhas começaram a crescer."
    else:
        stage = 1
        stage_label = "Broto matcha"
        stage_desc = "Primeiro passo plantado com calma."

    # Dados parametricos deterministicos para render SVG inline sem JS
    leaves = [
        {"cx": 74, "cy": 84, "rx": 14, "ry": 7, "rot": -32, "color": "#2b8a65"},
        {"cx": 112, "cy": 68, "rx": 15, "ry": 7.5, "rot": -22, "color": "#1b664a"},
        {"cx": 148, "cy": 54, "rx": 14, "ry": 7, "rot": 18, "color": "#2b8a65"},
        {"cx": 180, "cy": 46, "rx": 13, "ry": 6.5, "rot": -15, "color": "#2b8a65"},
        {"cx": 96, "cy": 96, "rx": 12, "ry": 6, "rot": 24, "color": "#389c74"},
    ]
    blossoms = [
        {"x": 86, "y": 76, "r": 7.5, "petal": "#f4c0d2", "core": "#b5305e"},
        {"x": 128, "y": 58, "r": 8.5, "petal": "#fbeaf0", "core": "#b5305e"},
        {"x": 164, "y": 48, "r": 7.0, "petal": "#f4c0d2", "core": "#ae2335"},
        {"x": 102, "y": 66, "r": 6.5, "petal": "#f8d8e3", "core": "#b5305e"},
        {"x": 192, "y": 42, "r": 6.0, "petal": "#fbeaf0", "core": "#ae2335"},
    ]
    cherries = [
        {"sx": 98, "sy": 78, "cx": 92, "cy": 108, "r": 9.5, "fill": "#b5305e", "ripe": pct >= 100},
        {"sx": 122, "sy": 64, "cx": 124, "cy": 98, "r": 10.5, "fill": "#ae2335", "ripe": pct >= 100},
        {"sx": 146, "sy": 56, "cx": 152, "cy": 92, "r": 9.5, "fill": "#b5305e", "ripe": pct >= 100},
        {"sx": 170, "sy": 48, "cx": 176, "cy": 84, "r": 10.0, "fill": "#ae2335", "ripe": pct >= 100},
        {"sx": 188, "sy": 44, "cx": 198, "cy": 76, "r": 8.5, "fill": "#b5305e", "ripe": pct >= 100},
    ]

    if stage == 1:
        visible_leaves = leaves[:1]
        visible_blossoms = []
        visible_cherries = []
    elif stage == 2:
        visible_leaves = leaves[:4]
        visible_blossoms = []
        visible_cherries = []
    elif stage == 3:
        visible_leaves = leaves
        visible_blossoms = blossoms[:4]
        visible_cherries = []
    elif stage == 4:
        visible_leaves = leaves
        visible_blossoms = blossoms
        visible_cherries = [
            {**c, "fill": "#d45b84", "r": round(c["r"] * 0.85, 1)} for c in cherries[:3]
        ]
    else:
        visible_leaves = leaves
        visible_blossoms = blossoms
        visible_cherries = cherries

    branch_progress_path = "M28 118 Q62 104 92 82 Q132 54 198 38"
    return {
        "goal_pct": round(pct, 1),
        "stage": stage,
        "stage_label": stage_label,
        "stage_desc": stage_desc,
        "branch_path": branch_progress_path,
        "leaves": visible_leaves,
        "blossoms": visible_blossoms,
        "cherries": visible_cherries,
        "show_sprout": stage == 1,
        "show_sparkles": stage == 5,
    }
