from __future__ import annotations

from datetime import date

from jinja2 import Environment, FileSystemLoader, select_autoescape

from core import config
from repositories.connection import db_session
from repositories.entries import fetch_entries_for_month
from repositories.goals import fetch_goals_for_month
from repositories.settings import get_settings
from services.analytics import build_category_evolution, build_retrospective, build_sankey_svg
from services.formatting import (
    format_brl,
    format_brl_compact,
    format_pct,
    money_decimal,
    month_label,
    valid_month,
)
from services.intelligence import (
    compute_cafezinho_effect,
    compute_financial_health,
    compute_personal_inflation,
    detect_anomalies,
)


def _standalone_env() -> Environment:
    env = Environment(
        loader=FileSystemLoader(str(config.TEMPLATES_DIR)),
        autoescape=select_autoescape(["html", "xml"]),
    )
    env.filters["brl"] = format_brl
    env.filters["brl_compact"] = format_brl_compact
    env.filters["pct"] = format_pct
    return env


def render_standalone_html(month: str, kind: str = "month") -> str:
    """Gera HTML único 100% autocontido (CSS inline + SVG inline, abre offline)."""
    env = _standalone_env()
    tmpl = env.get_template("financas/report_standalone.html")
    generated_at = date.today().strftime("%d/%m/%Y")

    if kind == "year":
        try:
            year = int(str(month)[:4])
        except (TypeError, ValueError):
            year = date.today().year
        year = max(2020, min(2100, year))
        with db_session() as conn:
            settings = get_settings(conn)
            retro = build_retrospective(conn, year)
        return tmpl.render(
            report_kind="year",
            title=f"Retrospectiva {year} - Nosso Caderninho",
            period_title=f"Ano de {year}",
            generated_at=generated_at,
            settings=settings,
            retro=retro,
            health=None,
            sankey=None,
            anomalies=None,
            inflation=None,
            cafezinho=None,
            evolution=None,
            entries=[],
            goals=[],
            totals=None,
        )

    target_month = valid_month(month)
    with db_session() as conn:
        settings = get_settings(conn)
        entries = fetch_entries_for_month(conn, target_month)
        goals = fetch_goals_for_month(conn, target_month)
        health = compute_financial_health(conn, target_month)
        sankey = build_sankey_svg(conn, target_month, span_months=1)
        anomalies = detect_anomalies(conn, target_month)
        inflation = compute_personal_inflation(conn, target_month)
        cafezinho = compute_cafezinho_effect(conn, target_month)
        evolution = build_category_evolution(conn, target_month, months_count=6)

    inc = sum((money_decimal(e["amount"]) for e in entries if e["kind"] == "income"), money_decimal(0))
    exp = sum((money_decimal(e["amount"]) for e in entries if e["kind"] == "expense"), money_decimal(0))
    gol = sum((money_decimal(g.get("monthly_this_month")) for g in goals), money_decimal(0))
    totals = {
        "income": float(inc),
        "expenses": float(exp),
        "goals": float(gol),
        "free": float(inc - exp - gol),
    }

    return tmpl.render(
        report_kind="month",
        title=f"Relatório {month_label(target_month)} - Nosso Caderninho",
        period_title=month_label(target_month),
        generated_at=generated_at,
        settings=settings,
        retro=None,
        health=health,
        sankey=sankey,
        anomalies=anomalies,
        inflation=inflation,
        cafezinho=cafezinho,
        evolution=evolution,
        entries=entries,
        goals=goals,
        totals=totals,
    )
