from __future__ import annotations

import csv
import io
import json
import sqlite3

from fastapi import APIRouter, File, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, Response, StreamingResponse

from core import config
from core.security import sanitize_csv_cell
from repositories.backup import export_full_backup, restore_full_backup
from repositories.categories import fetch_categories, fetch_macros
from repositories.connection import db_session
from repositories.entries import fetch_entries_for_month, search_entries
from repositories.goals import fetch_goals_for_month
from repositories.notes import fetch_notes
from repositories.settings import get_settings
from routers.web import build_shell_context, maybe_set_push_url, parse_history_months, templates
from services.finance import build_day_panel_context, build_history_series, build_workspace_context
from services.formatting import (
    format_brl,
    money_decimal,
    month_label_short,
    normalize_search_text,
    owner_label,
    valid_month,
)
from services.home_today import build_today_context

router = APIRouter()


@router.get("/favicon.ico", include_in_schema=False)
def favicon() -> Response:
    return Response(status_code=204)


@router.get("/health")
def health() -> JSONResponse:
    return JSONResponse({"status": "ok", "schema_version": config.LATEST_SCHEMA_VERSION})


@router.get("/", response_class=HTMLResponse)
def index(
    request: Request,
    month: str | None = Query(default=None),
    filter: str = Query(default="all"),
    day: int | None = Query(default=None),
    macro: str = Query(default=""),
    status: str = Query(default="all"),
    q: str = Query(default=""),
    h: str = Query(default="6"),
) -> HTMLResponse:
    has_fin_params = any([month is not None, filter != "all", day is not None, bool(macro), status != "all", bool(q), h == "12"])
    if not has_fin_params:
        with db_session() as conn:
            st = get_settings(conn)
        if st.get("default_home_tab", "today") == "today":
            shell = build_shell_context("today", show_month_nav=False)
            ctx = {**shell, **build_today_context()}
            return templates.TemplateResponse(request, "today/page.html", ctx)
    ctx = build_workspace_context(
        valid_month(month),
        filter,
        day,
        macro_filter=macro,
        status_filter=status,
        search_q=q,
        history_months=parse_history_months(h),
    )
    return templates.TemplateResponse(request, "index.html", ctx)


@router.get("/financas", response_class=HTMLResponse)
def financas_page(
    request: Request,
    month: str | None = Query(default=None),
    filter: str = Query(default="all"),
    day: int | None = Query(default=None),
    macro: str = Query(default=""),
    status: str = Query(default="all"),
    q: str = Query(default=""),
    h: int = Query(default=6),
) -> HTMLResponse:
    return index(
        request=request,
        month=month,
        filter=filter,
        day=day,
        macro=macro,
        status=status,
        q=q,
        h=h,
    )


@router.get("/workspace", response_class=HTMLResponse)
def workspace_partial(
    request: Request,
    month: str | None = Query(default=None),
    filter: str = Query(default="all"),
    day: int | None = Query(default=None),
    macro: str = Query(default=""),
    status: str = Query(default="all"),
    q: str = Query(default=""),
    h: int = Query(default=6),
) -> HTMLResponse:
    ctx = build_workspace_context(
        valid_month(month),
        filter,
        day,
        macro_filter=macro,
        status_filter=status,
        search_q=q,
        history_months=h,
    )
    resp = templates.TemplateResponse(request, "partials/workspace.html", ctx)
    maybe_set_push_url(request, resp, ctx)
    return resp


@router.get("/calendar-day", response_class=HTMLResponse)
def calendar_day_partial(
    request: Request,
    month: str = Query(...),
    day: int = Query(...),
    filter: str = Query(default="all"),
    macro: str = Query(default=""),
    status: str = Query(default="all"),
    q: str = Query(default=""),
) -> HTMLResponse:
    ctx = build_day_panel_context(
        valid_month(month),
        day,
        filter,
        macro_filter=macro,
        status_filter=status,
        search_q=q,
    )
    return templates.TemplateResponse(request, "partials/day_panel.html", ctx)


@router.get("/history", response_class=HTMLResponse)
def history_partial(
    request: Request,
    month: str = Query(...),
    h: int = Query(default=6),
) -> HTMLResponse:
    hist = build_history_series(valid_month(month), 12 if h == 12 else 6)
    return templates.TemplateResponse(
        request,
        "partials/history_section.html",
        {"history": hist, "month": hist["month"]},
    )


def _build_search_context(target_month: str, q: str) -> dict:
    q_norm = normalize_search_text(q)
    goal_results: list[dict] = []
    note_results: list[dict] = []
    category_results: list[dict] = []
    with db_session() as conn:
        settings = get_settings(conn)
        results = search_entries(conn, q, limit=30) if (q.strip() and q_norm) else []
        if q.strip() and q_norm:
            for g in fetch_goals_for_month(conn, target_month):
                hay = normalize_search_text(f"{g.get('title', '')} {g.get('notes', '')}")
                if q_norm in hay:
                    g["owner_label"] = owner_label(g["owner"], settings)
                    goal_results.append(g)
            for n in fetch_notes(conn):
                hay = normalize_search_text(f"{n.get('text', '')} {n.get('kind', '')}")
                if q_norm in hay:
                    n["owner_label"] = owner_label(n["owner"], settings)
                    note_results.append(n)
            for c in fetch_categories(conn):
                hay = normalize_search_text(f"{c.get('name', '')} {c.get('macro_name') or ''}")
                if q_norm in hay:
                    category_results.append(c)
    for item in results:
        item["owner_label"] = owner_label(item["owner"], settings)
        item["start_label"] = month_label_short(item["start_month"])
    return {
        "month": target_month,
        "q": q,
        "results": results,
        "goal_results": goal_results,
        "note_results": note_results,
        "category_results": category_results,
        "life_results": _search_life_modules(q_norm),
        "settings": settings,
    }


def _search_life_modules(q_norm: str) -> list[dict]:
    if not q_norm:
        return []
    out: list[dict] = []
    specs = (
        ("shopping_items", "title", "Compras", "/compras?tab=precisamos"),
        ("grocery_items", "name", "Mercado", "/compras?tab=mercado"),
        ("house_repairs", "title", "Conserto", "/casa?tab=consertos"),
        ("house_tasks", "title", "Tarefa", "/casa?tab=tarefas"),
        ("service_providers", "name", "Prestador", "/casa?tab=cofre"),
        ("date_ideas", "title", "Passeio", "/planos?tab=passeios"),
        ("trips", "title", "Viagem", "/planos?tab=viagens"),
        ("agenda_events", "title", "Agenda", "/agenda?tab=calendario"),
        ("important_dates", "title", "Data Importante", "/agenda?tab=datas"),
        ("couple_reminders", "text", "Lembrete", "/agenda?tab=lembretes"),
    )
    with db_session() as conn:
        for table, col, badge, url in specs:
            exists = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                (table,),
            ).fetchone()
            if not exists:
                continue
            rows = conn.execute(f"SELECT id, {col} AS label FROM {table} LIMIT 200").fetchall()
            for r in rows:
                if q_norm in normalize_search_text(r["label"]):
                    out.append({"badge": badge, "label": r["label"], "url": url})
                    if len(out) >= 25:
                        return out
    return out


@router.get("/modal/search", response_class=HTMLResponse)
def modal_search(
    request: Request,
    month: str | None = Query(default=None),
    q: str = Query(default=""),
) -> HTMLResponse:
    target_month = valid_month(month)
    return templates.TemplateResponse(
        request,
        "partials/search_modal.html",
        _build_search_context(target_month, q),
    )


@router.get("/search", response_class=HTMLResponse)
def search_results_partial(
    request: Request,
    month: str | None = Query(default=None),
    q: str = Query(default=""),
) -> HTMLResponse:
    target_month = valid_month(month)
    return templates.TemplateResponse(
        request,
        "partials/search_results.html",
        _build_search_context(target_month, q),
    )


@router.get("/modal/shortcuts", response_class=HTMLResponse)
def modal_shortcuts(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(request, "partials/shortcuts_modal.html", {})


@router.get("/modal/backup", response_class=HTMLResponse)
def modal_backup(
    request: Request,
    month: str | None = Query(default=None),
) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "partials/backup_modal.html",
        {
            "month": valid_month(month),
            "db_in_onedrive": config.is_onedrive_path(),
            "db_filename": config.DB_PATH.name,
            "error_message": "",
            "success_message": "",
        },
    )


@router.get("/backup.json")
def download_backup_json() -> Response:
    payload = export_full_backup()
    data = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    return Response(
        content=data,
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="nossas-financas-backup.json"'},
    )


@router.post("/backup/restore", response_class=HTMLResponse)
async def restore_backup_route(
    request: Request,
    backup_file: UploadFile = File(...),
    month: str | None = Query(default=None),
) -> HTMLResponse:
    target_month = valid_month(month)
    raw = await backup_file.read()
    err = ""
    if len(raw) > 10 * 1024 * 1024:
        err = "Arquivo muito grande (limite de 10 MB)."
    else:
        try:
            payload = json.loads(raw.decode("utf-8"))
            ok, msg, _ = restore_full_backup(payload)
            if not ok:
                err = msg
        except (UnicodeDecodeError, json.JSONDecodeError):
            err = "Arquivo JSON inválido ou corrompido."
        except (ValueError, sqlite3.Error) as exc:
            err = f"Não foi possível restaurar o backup: {exc}"

    if err:
        resp = templates.TemplateResponse(
            request,
            "partials/backup_modal.html",
            {
                "month": target_month,
                "db_in_onedrive": config.is_onedrive_path(),
                "db_filename": config.DB_PATH.name,
                "error_message": err,
                "success_message": "",
            },
            status_code=422,
        )
        resp.headers["HX-Retarget"] = "#dialog-content"
        resp.headers["HX-Reswap"] = "innerHTML"
        return resp

    ctx = build_workspace_context(target_month)
    ctx["cat_notice"] = ""
    ctx["global_notice"] = "Backup restaurado com sucesso."
    resp = templates.TemplateResponse(request, "partials/workspace.html", ctx)
    resp.headers["HX-Trigger"] = "closeModal"
    return resp


@router.get("/export.csv")
def export_csv(
    month: str | None = Query(default=None),
    scope: str = Query(default="month"),
) -> StreamingResponse:
    target_month = valid_month(month)
    with db_session() as conn:
        settings = get_settings(conn)
        if scope == "full":
            entries = [
                dict(r)
                for r in conn.execute("SELECT * FROM entries ORDER BY start_month, due_day, id").fetchall()
            ]
        else:
            entries = fetch_entries_for_month(conn, target_month)
        goals = fetch_goals_for_month(conn, target_month)
        macros = fetch_macros(conn)
        categories = fetch_categories(conn)
        notes = fetch_notes(conn)

    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";")
    writer.writerow(
        [
            "Mês",
            "Dia",
            "Tipo",
            "Título",
            "Categoria",
            "Responsável",
            "Valor (BRL)",
            "Recorrente",
            "Cartão",
            "Parcela",
            "Pago por",
            "Ajuste mensal",
            "Status",
            "Observações",
        ]
    )
    for item in entries:
        kind_pt = "Entrada" if item["kind"] == "income" else "Gasto"
        if scope == "full":
            row_month = item["start_month"]
            row_day = f"{int(item['due_day']):02d}"
            inst_total = item.get("installment_total")
            inst_label = f"{inst_total}x" if inst_total and int(inst_total) >= 2 else ""
            paid_by_pt = owner_label(item["default_paid_by"], settings) if item.get("default_paid_by") else ""
            override_pt = "Não"
            status_pt = "Ativo"
        else:
            row_month = target_month
            row_day = f"{item['display_day']:02d}"
            inst_label = item["installment_label"]
            paid_by_pt = owner_label(item["effective_paid_by"], settings) if item.get("effective_paid_by") else ""
            override_pt = "Sim" if item["has_month_amount_override"] else "Não"
            status_pt = ("Recebido" if item["kind"] == "income" else "Pago") if item["is_done"] else "Pendente"
        writer.writerow(
            [
                row_month,
                row_day,
                kind_pt,
                sanitize_csv_cell(item["title"]),
                sanitize_csv_cell(item["category"]),
                sanitize_csv_cell(owner_label(item["owner"], settings)),
                f"{money_decimal(item['amount']):.2f}".replace(".", ","),
                "Mensal" if item["is_recurring"] else "Avulso",
                sanitize_csv_cell(item["card_name"] if item["payment_method"] == "card" else ""),
                sanitize_csv_cell(inst_label),
                sanitize_csv_cell(paid_by_pt),
                override_pt,
                status_pt,
                sanitize_csv_cell(item["notes"]),
            ]
        )
    for g in goals:
        writer.writerow(
            [
                target_month,
                "-",
                "Objetivo",
                sanitize_csv_cell(g["title"]),
                sanitize_csv_cell(f"Meta {format_brl(g['target_amount'])}"),
                sanitize_csv_cell(owner_label(g["owner"], settings)),
                f"{g['monthly_this_month']:.2f}".replace(".", ","),
                "Mensal",
                "",
                "",
                "",
                "Sim" if g["has_month_override"] else "Não",
                "Guardado" if g["is_contributed"] else "Planejado",
                sanitize_csv_cell(g["notes"]),
            ]
        )

    if scope == "full":
        for m in macros:
            writer.writerow(
                [
                    target_month,
                    "-",
                    "Macrocategoria",
                    sanitize_csv_cell(m["name"]),
                    f"Cor {m['color_key']}",
                    "Casal",
                    f"{m['target_pct']:.1f}%".replace(".", ","),
                    "Global",
                    "",
                    "",
                    "",
                    "Não",
                    "Inclui Objetivos" if m["includes_goals"] else "Sem Objetivos",
                    "",
                ]
            )
        for c in categories:
            if float(c["target_pct"] or 0.0) > 0:
                writer.writerow(
                    [
                        target_month,
                        "-",
                        "Meta % Categoria",
                        sanitize_csv_cell(c["name"]),
                        sanitize_csv_cell(c.get("macro_name") or "Sem macrocategoria"),
                        "Casal",
                        f"{float(c['target_pct']):.1f}%".replace(".", ","),
                        "Global",
                        "",
                        "",
                        "",
                        "Não",
                        "Ativa",
                        "",
                    ]
                )
        for n in notes:
            writer.writerow(
                [
                    target_month,
                    "-",
                    "Caderno",
                    sanitize_csv_cell(n["text"]),
                    sanitize_csv_cell(n["kind"]),
                    sanitize_csv_cell(owner_label(n["owner"], settings)),
                    f"{n['estimated_saving']:.2f}".replace(".", ",") if n["estimated_saving"] else "",
                    "Livre",
                    "",
                    "",
                    "",
                    "Não",
                    "Feito" if n["is_done"] else "Aberto",
                    "",
                ]
            )

    data = ("\ufeff" + buffer.getvalue()).encode("utf-8")
    suffix = "completo" if scope == "full" else target_month
    filename = f"nossas-financas-{suffix}.csv"
    return StreamingResponse(
        iter([data]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
