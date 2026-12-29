from __future__ import annotations

import calendar
import sqlite3
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from repositories.categories import fetch_categories
from repositories.connection import db_session
from repositories.entries import fetch_entries_for_month
from repositories.goals import fetch_goals_for_month
from services.formatting import (
    MONTH_RE,
    format_brl,
    format_pct,
    money_decimal,
    shift_month,
    valid_month,
)


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def _table_columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
    if not _table_exists(conn, table_name):
        return set()
    return {r["name"] for r in conn.execute(f"PRAGMA table_info({table_name})").fetchall()}


def _load_dismissed_keys(conn: sqlite3.Connection, current_month: str) -> set[str]:
    if not _table_exists(conn, "dismissed_alerts"):
        return set()
    rows = conn.execute(
        """
        SELECT alert_key
        FROM dismissed_alerts
        WHERE snooze_until_month IS NULL OR snooze_until_month > ?
        """,
        (current_month,),
    ).fetchall()
    return {str(r["alert_key"]) for r in rows}


def _next_occurrence_for_mmdd(mmdd: str, ref_today: date, is_annual: bool, exact_year: int | None) -> date | None:
    parts = (mmdd or "").strip().split("-")
    if len(parts) != 2:
        return None
    try:
        mon = int(parts[0])
        day = int(parts[1])
    except ValueError:
        return None
    if not (1 <= mon <= 12 and 1 <= day <= 31):
        return None

    def _safe_date(year: int) -> date | None:
        max_d = calendar.monthrange(year, mon)[1]
        try:
            return date(year, mon, min(day, max_d))
        except ValueError:
            return None

    if not is_annual and exact_year:
        return _safe_date(int(exact_year))

    this_year = _safe_date(ref_today.year)
    if this_year and this_year >= ref_today:
        return this_year
    return _safe_date(ref_today.year + 1)


def _next_closing_date(closing_day: int, ref_today: date) -> date:
    max_this = calendar.monthrange(ref_today.year, ref_today.month)[1]
    this_date = date(ref_today.year, ref_today.month, min(max(1, closing_day), max_this))
    if this_date >= ref_today:
        return this_date
    next_month_str = shift_month(f"{ref_today.year:04d}-{ref_today.month:02d}", 1)
    ny, nm = map(int, next_month_str.split("-"))
    max_next = calendar.monthrange(ny, nm)[1]
    return date(ny, nm, min(max(1, closing_day), max_next))


def _make_alert(
    *,
    key: str,
    group: str,
    title: str,
    detail: str,
    color: str,
    action_label: str,
    action_url: str,
    action_method: str,
    dismissible: bool = True,
) -> dict[str, Any]:
    return {
        "key": key,
        "group": group,
        "title": title,
        "detail": detail,
        "color": color,
        "action_label": action_label,
        "action_url": action_url,
        "action_method": action_method,
        "dismissible": dismissible,
    }


def build_local_alerts(month: str | None = None, today: date | None = None) -> dict[str, Any]:
    target_month = valid_month(month)
    ref_today = today or date.today()
    ref_iso = ref_today.isoformat()
    current_month = f"{ref_today.year:04d}-{ref_today.month:02d}"

    urgent: list[dict[str, Any]] = []
    attention: list[dict[str, Any]] = []
    dates: list[dict[str, Any]] = []

    with db_session() as conn:
        dismissed = _load_dismissed_keys(conn, target_month)
        entries = fetch_entries_for_month(conn, target_month)
        categories = fetch_categories(conn)
        goals = fetch_goals_for_month(conn, target_month)

        total_income = sum(
            (money_decimal(e["amount"]) for e in entries if e["kind"] == "income"),
            Decimal("0.00"),
        )
        spent_by_cat: dict[str, Decimal] = {}

        # 1. Contas vencidas ou vencendo em <= 3 dias no mes atual
        for entry in entries:
            if entry["kind"] != "expense":
                continue
            amt = money_decimal(entry["amount"])
            cat_key = str(entry.get("category") or "").strip().lower()
            if cat_key:
                spent_by_cat[cat_key] = spent_by_cat.get(cat_key, Decimal("0.00")) + amt

            if target_month == current_month and not entry["is_done"]:
                due_day = int(entry["display_day"])
                days_left = due_day - ref_today.day
                if days_left <= 3:
                    key = f"due:{target_month}:{entry['id']}"
                    if key not in dismissed:
                        if days_left < 0:
                            detail = f"Venceu há {abs(days_left)} dia(s) · {format_brl(amt)}"
                            color = "red"
                        elif days_left == 0:
                            detail = f"Vence hoje · {format_brl(amt)}"
                            color = "red"
                        else:
                            detail = f"Vence em {days_left} dia(s) (dia {due_day:02d}) · {format_brl(amt)}"
                            color = "amber"
                        urgent.append(
                            _make_alert(
                                key=key,
                                group="urgent",
                                title=str(entry["title"]),
                                detail=detail,
                                color=color,
                                action_label="Abrir",
                                action_url=f"/modal/entry/{entry['id']}/edit?month={target_month}",
                                action_method="modal",
                            )
                        )

            # 3. Contas compartilhadas pagas sem paid_by
            if entry["owner"] == "couple" and entry["is_done"] and not entry.get("effective_paid_by"):
                key = f"paidby:{target_month}:{entry['id']}"
                if key not in dismissed:
                    attention.append(
                        _make_alert(
                            key=key,
                            group="attention",
                            title=f"Quem pagou: {entry['title']}?",
                            detail=f"{format_brl(amt)} marcado como pago sem pagador definido.",
                            color="amber",
                            action_label="Definir",
                            action_url=f"/modal/entry/{entry['id']}/edit?month={target_month}",
                            action_method="modal",
                        )
                    )

        # 2. Categorias com target_pct > 0 em >= 85% do teto
        if total_income > Decimal("0.00"):
            for cat in categories:
                target_pct = Decimal(str(cat.get("target_pct") or 0))
                if target_pct <= Decimal("0"):
                    continue
                cap = (total_income * target_pct / Decimal("100")).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
                if cap <= Decimal("0.00"):
                    continue
                spent = spent_by_cat.get(str(cat["name"]).strip().lower(), Decimal("0.00"))
                ratio = (spent * Decimal("100") / cap).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
                if ratio >= Decimal("85.0"):
                    key = f"catcap:{target_month}:{cat['id']}"
                    if key not in dismissed:
                        is_over = spent > cap
                        attention.append(
                            _make_alert(
                                key=key,
                                group="attention",
                                title=f"{cat['name']} {'acima do teto' if is_over else 'em alerta'}",
                                detail=f"{format_brl(spent)} de {format_brl(cap)} ({format_pct(float(ratio))}).",
                                color="red" if is_over else "amber",
                                action_label="Metas",
                                action_url=f"/modal/budgets?month={target_month}",
                                action_method="modal",
                            )
                        )

        # 4. Itens da Geladeira prontos para decisao
        notes_cols = _table_columns(conn, "notes_plan")
        if "wish_status" in notes_cols and "wait_until_date" in notes_cols:
            wish_rows = conn.execute(
                """
                SELECT id, text, estimated_saving, wait_until_date
                FROM notes_plan
                WHERE kind = 'wish'
                  AND wish_status = 'cooling'
                  AND wait_until_date IS NOT NULL
                  AND wait_until_date != ''
                  AND wait_until_date <= ?
                  AND is_done = 0
                ORDER BY wait_until_date ASC
                """,
                (ref_iso,),
            ).fetchall()
            for r in wish_rows:
                key = f"fridge:{r['id']}"
                if key not in dismissed:
                    est = f" · {format_brl(r['estimated_saving'])}" if r["estimated_saving"] else ""
                    dates.append(
                        _make_alert(
                            key=key,
                            group="dates",
                            title=f"Geladeira: {r['text']}",
                            detail=f"Período de espera terminou em {r['wait_until_date']}{est}.",
                            color="rose",
                            action_label="Revisar",
                            action_url=f"/?month={target_month}#notes-section",
                            action_method="get",
                        )
                    )

        # 5. Objetivos atingidos
        for goal in goals:
            target_dec = money_decimal(goal.get("target_amount"))
            saved_dec = money_decimal(goal.get("current_saved"))
            if target_dec > Decimal("0.00") and saved_dec >= target_dec:
                key = f"goal:{goal['id']}"
                if key not in dismissed:
                    dates.append(
                        _make_alert(
                            key=key,
                            group="dates",
                            title=f"Objetivo atingido: {goal['title']}",
                            detail=f"{format_brl(saved_dec)} guardados de {format_brl(target_dec)}.",
                            color="green",
                            action_label="Ver",
                            action_url=f"/modal/goal/{goal['id']}/edit?month={target_month}",
                            action_method="modal",
                        )
                    )

        # 6. Fontes condicionais v4/v5/v6
        if _table_exists(conn, "pantry_items"):
            rows = conn.execute(
                "SELECT id, name, aisle FROM pantry_items WHERE stock_level = 'out' ORDER BY name COLLATE NOCASE"
            ).fetchall()
            for r in rows:
                key = f"pantry:{r['id']}"
                if key not in dismissed:
                    attention.append(
                        _make_alert(
                            key=key,
                            group="attention",
                            title=f"Em falta: {r['name']}",
                            detail=f"Despensa sem estoque ({r['aisle']}).",
                            color="amber",
                            action_label="Compras",
                            action_url="/compras?tab=despensa",
                            action_method="get",
                        )
                    )

        if _table_exists(conn, "house_repairs"):
            rows = conn.execute(
                """
                SELECT id, title, room
                FROM house_repairs
                WHERE urgency = 'urgent' AND status != 'done'
                ORDER BY id DESC
                """
            ).fetchall()
            for r in rows:
                key = f"repair:{r['id']}"
                if key not in dismissed:
                    urgent.append(
                        _make_alert(
                            key=key,
                            group="urgent",
                            title=f"Conserto urgente: {r['title']}",
                            detail=f"Cômodo: {r['room']}.",
                            color="red",
                            action_label="Casa",
                            action_url="/casa?tab=consertos",
                            action_method="get",
                        )
                    )

        if _table_exists(conn, "maintenance_plans"):
            limit_15 = (ref_today + timedelta(days=15)).isoformat()
            rows = conn.execute(
                """
                SELECT id, title, room, next_due_date
                FROM maintenance_plans
                WHERE is_active = 1
                  AND next_due_date IS NOT NULL
                  AND next_due_date != ''
                  AND next_due_date <= ?
                ORDER BY next_due_date ASC
                """,
                (limit_15,),
            ).fetchall()
            for r in rows:
                key = f"maint:{r['id']}:{r['next_due_date']}"
                if key not in dismissed:
                    attention.append(
                        _make_alert(
                            key=key,
                            group="attention",
                            title=f"Manutenção: {r['title']}",
                            detail=f"{r['room']} · prevista para {r['next_due_date']}.",
                            color="amber",
                            action_label="Casa",
                            action_url="/casa?tab=consertos",
                            action_method="get",
                        )
                    )

        if _table_exists(conn, "home_assets"):
            limit_30 = (ref_today + timedelta(days=30)).isoformat()
            rows = conn.execute(
                """
                SELECT id, name, warranty_until
                FROM home_assets
                WHERE warranty_until IS NOT NULL
                  AND warranty_until != ''
                  AND warranty_until >= ?
                  AND warranty_until <= ?
                ORDER BY warranty_until ASC
                """,
                (ref_iso, limit_30),
            ).fetchall()
            for r in rows:
                key = f"warranty:{r['id']}:{r['warranty_until']}"
                if key not in dismissed:
                    dates.append(
                        _make_alert(
                            key=key,
                            group="dates",
                            title=f"Garantia acabando: {r['name']}",
                            detail=f"Vence em {r['warranty_until']}.",
                            color="amber",
                            action_label="Cofre",
                            action_url="/casa?tab=cofre",
                            action_method="get",
                        )
                    )

        if _table_exists(conn, "important_dates"):
            rows = conn.execute(
                """
                SELECT id, title, date_mmdd, remind_days_before, is_annual, exact_year
                FROM important_dates
                """
            ).fetchall()
            for r in rows:
                occ = _next_occurrence_for_mmdd(
                    str(r["date_mmdd"] or ""),
                    ref_today,
                    bool(r["is_annual"]),
                    int(r["exact_year"]) if r["exact_year"] is not None else None,
                )
                if not occ:
                    continue
                delta = (occ - ref_today).days
                remind = int(r["remind_days_before"] or 0)
                if 0 <= delta <= remind:
                    key = f"impdate:{r['id']}:{occ.isoformat()}"
                    if key not in dismissed:
                        when_txt = "Hoje" if delta == 0 else f"Em {delta} dia(s)"
                        dates.append(
                            _make_alert(
                                key=key,
                                group="dates",
                                title=str(r["title"]),
                                detail=f"{when_txt} ({occ.strftime('%d/%m')}).",
                                color="rose",
                                action_label="Agenda",
                                action_url="/agenda?tab=datas",
                                action_method="get",
                            )
                        )

        if _table_exists(conn, "credit_cards"):
            rows = conn.execute(
                "SELECT id, name, closing_day FROM credit_cards WHERE is_active = 1"
            ).fetchall()
            for r in rows:
                closing = _next_closing_date(int(r["closing_day"] or 1), ref_today)
                delta = (closing - ref_today).days
                if 0 <= delta <= 3:
                    key = f"cardclose:{r['id']}:{closing.isoformat()}"
                    if key not in dismissed:
                        when_txt = "fecha hoje" if delta == 0 else f"fecha em {delta} dia(s)"
                        attention.append(
                            _make_alert(
                                key=key,
                                group="attention",
                                title=f"Cartão {r['name']} {when_txt}",
                                detail=f"Fechamento previsto em {closing.strftime('%d/%m')}.",
                                color="rose",
                                action_label="Fluxo",
                                action_url="/financas/fluxo",
                                action_method="get",
                            )
                        )

        if _table_exists(conn, "attachments"):
            limit_30 = (ref_today + timedelta(days=30)).isoformat()
            rows = conn.execute(
                """
                SELECT id, entity_type, entity_id, original_name, warranty_until
                FROM attachments
                WHERE warranty_until IS NOT NULL
                  AND warranty_until != ''
                  AND warranty_until >= ?
                  AND warranty_until <= ?
                ORDER BY warranty_until ASC
                """,
                (ref_iso, limit_30),
            ).fetchall()
            for r in rows:
                key = f"attwarranty:{r['id']}:{r['warranty_until']}"
                if key not in dismissed:
                    etype = str(r["entity_type"] or "")
                    dest = "/casa?tab=cofre" if etype in ("asset", "vault", "repair") else f"/financas?month={target_month}"
                    dates.append(
                        _make_alert(
                            key=key,
                            group="dates",
                            title=f"Garantia do anexo: {r['original_name']}",
                            detail=f"Vence em {r['warranty_until']}.",
                            color="amber",
                            action_label="Ver",
                            action_url=dest,
                            action_method="get",
                        )
                    )

        try:
            from services.intelligence import detect_anomalies

            anomalies = detect_anomalies(conn, target_month)
            if anomalies.get("has_sufficient_history"):
                for spike in (anomalies.get("category_spikes") or [])[:3]:
                    cat_name = str(spike.get("category") or "")
                    key = f"anomaly:{target_month}:{cat_name.lower()}"
                    if key not in dismissed:
                        attention.append(
                            _make_alert(
                                key=key,
                                group="attention",
                                title=f"{cat_name} {format_pct(float(spike.get('pct_above') or 0))} acima da mediana",
                                detail=f"{format_brl(spike.get('current'))} vs mediana de {format_brl(spike.get('median'))}.",
                                color="amber",
                                action_label="Analisar",
                                action_url=f"/financas/analises?month={target_month}",
                                action_method="get",
                            )
                        )
        except Exception:
            pass

    return {
        "urgent": urgent,
        "attention": attention,
        "dates": dates,
        "total_count": len(urgent) + len(attention) + len(dates),
        "month": target_month,
    }


def dismiss_alert(alert_key: str, snooze_until_month: str | None = None) -> None:
    clean_key = (alert_key or "").strip()[:120]
    if not clean_key:
        return
    clean_snooze = snooze_until_month.strip() if snooze_until_month else None
    if clean_snooze and not MONTH_RE.match(clean_snooze):
        clean_snooze = None
    with db_session() as conn:
        if not _table_exists(conn, "dismissed_alerts"):
            return
        conn.execute(
            """
            INSERT OR REPLACE INTO dismissed_alerts (alert_key, snooze_until_month, dismissed_at)
            VALUES (?, ?, CURRENT_TIMESTAMP)
            """,
            (clean_key, clean_snooze),
        )


def count_active_alerts(month: str | None = None) -> int:
    return int(build_local_alerts(month=month)["total_count"])
