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
from routers.web import maybe_set_push_url, templates
from services.finance import build_history_series, build_workspace_context
from services.formatting import format_brl, month_label_short, owner_label, valid_month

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
    return templates.TemplateResponse(request, "index.html", ctx)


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
    ctx = build_workspace_context(
        valid_month(month),
        filter,
        day,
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


@router.get("/modal/search", response_class=HTMLResponse)
def modal_search(
    request: Request,
    month: str | None = Query(default=None),
    q: str = Query(default=""),
) -> HTMLResponse:
    target_month = valid_month(month)
    with db_session() as conn:
        settings = get_settings(conn)
        results = search_entries(conn, q, limit=30) if q.strip() else []
    for item in results:
        item["owner_label"] = owner_label(item["owner"], settings)
        item["start_label"] = month_label_short(item["start_month"])
    return templates.TemplateResponse(
        request,
        "partials/search_modal.html",
        {"month": target_month, "q": q, "results": results, "settings": settings},
    )


@router.get("/search", response_class=HTMLResponse)
def search_results_partial(
    request: Request,
    month: str | None = Query(default=None),
    q: str = Query(default=""),
) -> HTMLResponse:
    target_month = valid_month(month)
    with db_session() as conn:
        settings = get_settings(conn)
        results = search_entries(conn, q, limit=30) if q.strip() else []
    for item in results:
        item["owner_label"] = owner_label(item["owner"], settings)
        item["start_label"] = month_label_short(item["start_month"])
    return templates.TemplateResponse(
        request,
        "partials/search_results.html",
        {"month": target_month, "q": q, "results": results, "settings": settings},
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
                "error_message": err,
                "success_message": "",
            },
            status_code=422,
        )
        resp.headers["HX-Retarget"] = "#dialog-content"
        resp.headers["HX-Reswap"] = "innerHTML"
        return resp

    ctx = build_workspace_context(target_month)
    ctx["cat_notice"] = "Backup restaurado com sucesso."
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
        status_pt = ("Recebido" if item["kind"] == "income" else "Pago") if item["is_done"] else "Pendente"
        paid_by_pt = owner_label(item["effective_paid_by"], settings) if item.get("effective_paid_by") else ""
        writer.writerow(
            [
                target_month,
                f"{item['display_day']:02d}",
                kind_pt,
                sanitize_csv_cell(item["title"]),
                sanitize_csv_cell(item["category"]),
                sanitize_csv_cell(owner_label(item["owner"], settings)),
                f"{item['amount']:.2f}".replace(".", ","),
                "Mensal" if item["is_recurring"] else "Avulso",
                sanitize_csv_cell(item["card_name"] if item["payment_method"] == "card" else ""),
                sanitize_csv_cell(item["installment_label"]),
                sanitize_csv_cell(paid_by_pt),
                "Sim" if item["has_month_amount_override"] else "Não",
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
