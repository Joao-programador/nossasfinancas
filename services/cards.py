from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from repositories.cards import (
    fetch_card_entries_for_month,
    fetch_card_entries_from_month,
    fetch_entry_months_map_for_entries,
    get_card,
    list_cards,
    list_statements_for_month,
    upsert_statement,
)
from repositories.connection import db_session
from repositories.settings import get_settings
from services.formatting import (
    MONTH_RE,
    effective_day,
    money_decimal,
    month_diff,
    owner_label,
    shift_month,
)

STATUS_LABELS = {
    "open": "Aberta",
    "closed": "Fechada",
    "paid": "Paga",
    "partial": "Parcial",
}


def best_purchase_day(closing_day: int) -> int:
    clamped = max(1, min(31, int(closing_day)))
    return (clamped % 31) + 1


def route_purchase_to_invoice_month(purchase_date_iso: str, closing_day: int) -> str:
    raw = (purchase_date_iso or "").strip()
    parsed = date.fromisoformat(raw[:10])
    clamped_closing = max(1, min(31, int(closing_day)))
    purchase_month = f"{parsed.year:04d}-{parsed.month:02d}"
    if parsed.day >= clamped_closing:
        return shift_month(purchase_month, 1)
    return purchase_month


def _entry_installment_end_month(entry: dict[str, Any]) -> str | None:
    end_m = (entry.get("end_month") or "").strip() or None
    if end_m:
        return end_m
    inst_total = entry.get("installment_total")
    if inst_total and int(inst_total) >= 2:
        return shift_month(str(entry["start_month"]), int(inst_total) - 1)
    return None


def _compute_committed_for_card(
    entries_from_month: list[dict[str, Any]],
    em_map: dict[tuple[int, str], dict[str, Any]],
    from_month: str,
) -> Decimal:
    total = Decimal("0.00")
    for e in entries_from_month:
        eid = int(e["id"])
        is_rec = bool(e["is_recurring"])
        start_m = str(e["start_month"])
        end_m = _entry_installment_end_month(e)
        base_amt = money_decimal(e["amount"])

        if not is_rec:
            if start_m >= from_month:
                em = em_map.get((eid, start_m))
                if em and (em["is_skipped"] or em["is_done"]):
                    continue
                amt = money_decimal(em["actual_amount"]) if (em and em.get("actual_amount") is not None) else base_amt
                total += amt
            continue

        if end_m is not None:
            cur_m = max(from_month, start_m)
            # Limite de seguranca para evitar loop caso dado legado esteja inconsistente
            max_steps = max(0, min(240, month_diff(cur_m, end_m) + 1))
            for step in range(max_steps):
                m = shift_month(cur_m, step)
                em = em_map.get((eid, m))
                if em and (em["is_skipped"] or em["is_done"]):
                    continue
                amt = money_decimal(em["actual_amount"]) if (em and em.get("actual_amount") is not None) else base_amt
                total += amt
        else:
            # Assinatura sem fim definido: compromete apenas a parcela do mes de referencia se aberta
            if start_m <= from_month:
                em = em_map.get((eid, from_month))
                if em and (em["is_skipped"] or em["is_done"]):
                    continue
                amt = money_decimal(em["actual_amount"]) if (em and em.get("actual_amount") is not None) else base_amt
                total += amt
    return total


def compute_cards_dashboard(month: str) -> list[dict[str, Any]]:
    target_month = month if MONTH_RE.match(month or "") else shift_month(date.today().strftime("%Y-%m"), 0)
    with db_session() as conn:
        st = get_settings(conn)
        cards = list_cards(conn, active_only=False)
        statements_map = list_statements_for_month(conn, target_month)
        dashboard: list[dict[str, Any]] = []

        for card in cards:
            cid = int(card["id"])
            cname = str(card["name"])
            closing_day = int(card["closing_day"])
            due_day = int(card["due_day"])
            credit_limit = money_decimal(card["credit_limit"])

            month_entries = fetch_card_entries_for_month(conn, cid, target_month, card_name=cname)
            future_entries = fetch_card_entries_from_month(conn, cid, target_month, card_name=cname)
            em_map = fetch_entry_months_map_for_entries(
                conn,
                [int(e["id"]) for e in future_entries],
                target_month,
            )

            invoice_total = Decimal("0.00")
            invoice_paid_total = Decimal("0.00")
            invoice_entries_out: list[dict[str, Any]] = []
            recurring_subs: list[dict[str, Any]] = []
            installment_items: list[dict[str, Any]] = []

            for e in month_entries:
                eid = int(e["id"])
                eff_amt = money_decimal(e["effective_amount"])
                invoice_total += eff_amt
                if e["is_done"]:
                    invoice_paid_total += eff_amt

                inst_total = e.get("installment_total")
                end_m = _entry_installment_end_month(e)
                inst_label = ""
                remaining_count = 0
                remaining_total = Decimal("0.00")

                if inst_total and int(inst_total) >= 2:
                    idx = max(1, min(int(inst_total), month_diff(str(e["start_month"]), target_month) + 1))
                    inst_label = f"{idx}/{int(inst_total)}"
                    if end_m and end_m >= target_month:
                        span = max(0, min(240, month_diff(target_month, end_m) + 1))
                        base_amt = money_decimal(e["amount"])
                        for step in range(span):
                            m = shift_month(target_month, step)
                            em = em_map.get((eid, m))
                            if em and (em["is_skipped"] or em["is_done"]):
                                continue
                            amt = (
                                money_decimal(em["actual_amount"])
                                if (em and em.get("actual_amount") is not None)
                                else base_amt
                            )
                            remaining_count += 1
                            remaining_total += amt
                elif e["is_recurring"] and not end_m:
                    recurring_subs.append(
                        {
                            "id": eid,
                            "title": str(e["title"]),
                            "category": str(e["category"]),
                            "amount": float(eff_amt),
                            "due_day": effective_day(int(e["due_day"]), target_month),
                            "is_done": bool(e["is_done"]),
                        }
                    )

                item_out = {
                    "id": eid,
                    "title": str(e["title"]),
                    "category": str(e["category"]),
                    "owner": str(e["owner"]),
                    "owner_label": owner_label(str(e["owner"]), st),
                    "amount": float(eff_amt),
                    "due_day": effective_day(int(e["due_day"]), target_month),
                    "is_done": bool(e["is_done"]),
                    "is_recurring": bool(e["is_recurring"]),
                    "installment_label": inst_label,
                    "installment_total": int(inst_total) if inst_total else None,
                    "end_month": end_m,
                    "remaining_count": remaining_count,
                    "remaining_total": float(remaining_total),
                }
                invoice_entries_out.append(item_out)
                if inst_total and int(inst_total) >= 2 and remaining_count >= 1:
                    installment_items.append(item_out)

            committed_total = _compute_committed_for_card(future_entries, em_map, target_month)
            limit_balance = credit_limit - committed_total
            available_limit = max(Decimal("0.00"), limit_balance)
            if credit_limit > Decimal("0.00"):
                util_pct = float(
                    min(Decimal("100.0"), (committed_total / credit_limit) * Decimal("100")).quantize(Decimal("0.1"))
                )
            else:
                util_pct = 0.0

            stmt = statements_map.get(cid)
            if stmt:
                status = str(stmt["status"])
                stmt_paid_amount = float(money_decimal(stmt["paid_amount"]))
                stmt_paid_at = stmt.get("paid_at")
            elif invoice_entries_out and all(x["is_done"] for x in invoice_entries_out):
                status = "paid"
                stmt_paid_amount = float(invoice_paid_total)
                stmt_paid_at = None
            elif invoice_paid_total > Decimal("0.00"):
                status = "partial"
                stmt_paid_amount = float(invoice_paid_total)
                stmt_paid_at = None
            else:
                status = "open"
                stmt_paid_amount = 0.0
                stmt_paid_at = None

            dashboard.append(
                {
                    "id": cid,
                    "name": cname,
                    "owner": str(card["owner"]),
                    "owner_label": owner_label(str(card["owner"]), st),
                    "closing_day": closing_day,
                    "due_day": due_day,
                    "effective_due_day": effective_day(due_day, target_month),
                    "best_day": best_purchase_day(closing_day),
                    "credit_limit": float(credit_limit),
                    "color_key": str(card["color_key"]),
                    "is_active": bool(card["is_active"]),
                    "invoice_month": target_month,
                    "invoice_total": float(invoice_total),
                    "invoice_paid_total": float(invoice_paid_total),
                    "invoice_open_total": float(max(Decimal("0.00"), invoice_total - invoice_paid_total)),
                    "invoice_count": len(invoice_entries_out),
                    "invoice_entries": invoice_entries_out,
                    "committed_total": float(committed_total),
                    "limit_balance": float(limit_balance),
                    "available_limit": float(available_limit),
                    "utilization_pct": util_pct,
                    "statement_status": status,
                    "statement_status_label": STATUS_LABELS.get(status, "Aberta"),
                    "statement_paid_amount": stmt_paid_amount,
                    "statement_paid_at": stmt_paid_at,
                    "recurring_subscriptions": recurring_subs,
                    "installment_entries": installment_items,
                }
            )
        return dashboard


def pay_statement(
    card_id: int,
    month: str,
    paid_amount: float | Decimal | None = None,
    partial: bool = False,
) -> dict[str, Any]:
    if not MONTH_RE.match(month or ""):
        return {"ok": False, "error": "Mês inválido para pagamento de fatura."}

    today_iso = date.today().isoformat()
    with db_session() as conn:
        card = get_card(conn, card_id)
        if not card:
            return {"ok": False, "error": "Cartão não encontrado."}

        entries = fetch_card_entries_for_month(conn, int(card["id"]), month, card_name=str(card["name"]))
        invoice_total = sum((money_decimal(e["effective_amount"]) for e in entries), Decimal("0.00"))

        if paid_amount is not None:
            paid_dec = money_decimal(paid_amount)
        else:
            paid_dec = invoice_total

        if paid_dec < Decimal("0.00"):
            return {"ok": False, "error": "O valor pago não pode ser negativo."}

        if partial:
            status = "partial"
            upsert_statement(conn, int(card["id"]), month, status, float(paid_dec), paid_at=today_iso)
            return {
                "ok": True,
                "card_id": int(card["id"]),
                "card_name": str(card["name"]),
                "month": month,
                "status": status,
                "invoice_total": float(invoice_total),
                "paid_amount": float(paid_dec),
                "entries_marked": 0,
            }

        marked = 0
        for e in entries:
            eid = int(e["id"])
            default_pb = e.get("default_paid_by")
            clean_pb = default_pb if default_pb in ("p1", "p2", "couple") else None
            conn.execute(
                """
                INSERT INTO entry_months (entry_id, month, is_done, is_skipped, paid_by)
                VALUES (?, ?, 1, 0, ?)
                ON CONFLICT(entry_id, month) DO UPDATE
                SET is_done = 1,
                    is_skipped = 0,
                    paid_by = COALESCE(entry_months.paid_by, excluded.paid_by)
                """,
                (eid, month, clean_pb),
            )
            marked += 1

        upsert_statement(conn, int(card["id"]), month, "paid", float(paid_dec), paid_at=today_iso)
        return {
            "ok": True,
            "card_id": int(card["id"]),
            "card_name": str(card["name"]),
            "month": month,
            "status": "paid",
            "invoice_total": float(invoice_total),
            "paid_amount": float(paid_dec),
            "entries_marked": marked,
        }


def anticipate_installments(
    entry_id: int,
    target_month: str,
    discount_amount: float | Decimal = 0.0,
) -> dict[str, Any]:
    if not MONTH_RE.match(target_month or ""):
        return {"ok": False, "error": "Mês de antecipação inválido."}

    discount_dec = max(Decimal("0.00"), money_decimal(discount_amount))
    with db_session() as conn:
        row = conn.execute("SELECT * FROM entries WHERE id = ?", (int(entry_id),)).fetchone()
        if not row:
            return {"ok": False, "error": "Lançamento parcelado não encontrado."}

        entry = dict(row)
        start_m = str(entry["start_month"])
        end_m = _entry_installment_end_month(entry)
        if not end_m:
            return {"ok": False, "error": "Este lançamento não possui parcelas futuras definidas."}
        if target_month < start_m:
            return {"ok": False, "error": "O mês alvo é anterior ao início do parcelamento."}
        if target_month > end_m:
            return {"ok": False, "error": "Este parcelamento já foi encerrado antes do mês alvo."}

        base_amt = money_decimal(entry["amount"])
        span = max(1, min(240, month_diff(target_month, end_m) + 1))
        em_rows = conn.execute(
            "SELECT month, is_done, is_skipped, actual_amount FROM entry_months WHERE entry_id = ? AND month >= ?",
            (int(entry_id), target_month),
        ).fetchall()
        em_map = {str(r["month"]): dict(r) for r in em_rows}

        gross_total = Decimal("0.00")
        installments_closed = 0
        for step in range(span):
            m = shift_month(target_month, step)
            em = em_map.get(m)
            if em and (em["is_skipped"] or em["is_done"]):
                continue
            amt = money_decimal(em["actual_amount"]) if (em and em.get("actual_amount") is not None) else base_amt
            gross_total += amt
            installments_closed += 1

        if installments_closed == 0 or gross_total <= Decimal("0.00"):
            return {"ok": False, "error": "Não há parcelas abertas para antecipar."}
        if discount_dec > gross_total:
            return {"ok": False, "error": "O desconto não pode ser maior que o saldo restante."}

        net_amount = gross_total - discount_dec
        conn.execute(
            "UPDATE entries SET end_month = ?, installment_total = NULL WHERE id = ?",
            (target_month, int(entry_id)),
        )
        conn.execute(
            """
            INSERT INTO entry_months (entry_id, month, is_done, is_skipped, actual_amount)
            VALUES (?, ?, 0, 0, ?)
            ON CONFLICT(entry_id, month) DO UPDATE
            SET actual_amount = excluded.actual_amount,
                is_skipped = 0
            """,
            (int(entry_id), target_month, float(net_amount)),
        )
        conn.execute(
            "DELETE FROM entry_months WHERE entry_id = ? AND month > ? AND is_done = 0",
            (int(entry_id), target_month),
        )
        return {
            "ok": True,
            "entry_id": int(entry_id),
            "title": str(entry["title"]),
            "target_month": target_month,
            "installments_closed": installments_closed,
            "gross_total": float(gross_total),
            "discount_amount": float(discount_dec),
            "net_amount": float(net_amount),
        }
