from __future__ import annotations

import csv
import io
import json
import sqlite3

from fastapi import APIRouter, File, Form, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse

from core import config
from core.security import (
    clear_session_cookie,
    get_pin_config,
    hash_pin,
    is_pin_enabled,
    sanitize_csv_cell,
    set_session_cookie,
    verify_pin,
)
from repositories.backup import (
    export_backup_zip,
    export_encrypted_backup,
    export_full_backup,
    maybe_run_daily_auto_backup,
    quick_check_db,
    restore_encrypted_backup,
    restore_full_backup,
)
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


@router.get("/sw.js", include_in_schema=False)
def service_worker() -> Response:
    sw_path = config.STATIC_DIR / "sw.js"
    if not sw_path.exists() or not sw_path.is_file():
        return Response(status_code=404)
    return FileResponse(
        path=sw_path,
        media_type="application/javascript",
        headers={
            "Service-Worker-Allowed": "/",
            "Cache-Control": "no-cache",
        },
    )


@router.get("/manifest.webmanifest", include_in_schema=False)
def web_manifest() -> Response:
    manifest_path = config.STATIC_DIR / "manifest.webmanifest"
    if not manifest_path.exists() or not manifest_path.is_file():
        return Response(status_code=404)
    return FileResponse(
        path=manifest_path,
        media_type="application/manifest+json",
        headers={"Cache-Control": "no-cache"},
    )


@router.get("/health")
def health() -> JSONResponse:
    qc = quick_check_db()
    status = "ok" if qc == "ok" else "degraded"
    return JSONResponse(
        {
            "status": status,
            "schema_version": config.LATEST_SCHEMA_VERSION,
            "quick_check": qc,
        }
    )


@router.get("/lock", response_class=HTMLResponse)
def lock_page(request: Request) -> Response:
    if not is_pin_enabled():
        return RedirectResponse(url="/", status_code=303)
    return templates.TemplateResponse(
        request,
        "partials/lock_screen.html",
        {
            "asset_version": config.ASSET_VERSION,
            "error_message": "",
        },
    )


@router.post("/unlock", response_class=HTMLResponse)
def unlock_submit(request: Request, pin: str = Form(default="")) -> Response:
    pin_hash, pin_salt, timeout_min = get_pin_config()
    if not (pin_hash and pin_salt):
        return RedirectResponse(url="/", status_code=303)
    if verify_pin(pin.strip(), pin_hash, pin_salt):
        max_age = timeout_min * 60 if timeout_min > 0 else None
        if (request.headers.get("hx-request") or "").lower() == "true":
            resp: Response = Response(status_code=200, headers={"HX-Redirect": "/"})
        else:
            resp = RedirectResponse(url="/", status_code=303)
        set_session_cookie(resp, request=request, max_age=max_age)
        return resp
    return templates.TemplateResponse(
        request,
        "partials/lock_screen.html",
        {
            "asset_version": config.ASSET_VERSION,
            "error_message": "PIN incorreto. Tente novamente.",
        },
        status_code=422,
    )


@router.post("/logout")
def logout_submit(request: Request) -> Response:
    if (request.headers.get("hx-request") or "").lower() == "true":
        resp: Response = Response(status_code=200, headers={"HX-Redirect": "/lock"})
    else:
        resp = RedirectResponse(url="/lock", status_code=303)
    clear_session_cookie(resp)
    return resp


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
    maybe_run_daily_auto_backup()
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


def _backup_modal_ctx(
    month: str,
    *,
    error_message: str = "",
    success_message: str = "",
) -> dict:
    pin_hash, pin_salt, timeout_min = get_pin_config()
    return {
        "month": month,
        "db_in_onedrive": config.is_onedrive_path(),
        "db_filename": config.DB_PATH.name,
        "pin_enabled": bool(pin_hash and pin_salt),
        "pin_timeout_min": timeout_min,
        "error_message": error_message,
        "success_message": success_message,
    }


def _backup_modal_error(request: Request, target_month: str, err: str) -> HTMLResponse:
    resp = templates.TemplateResponse(
        request,
        "partials/backup_modal.html",
        _backup_modal_ctx(target_month, error_message=err),
        status_code=422,
    )
    resp.headers["HX-Retarget"] = "#dialog-content"
    resp.headers["HX-Reswap"] = "innerHTML"
    return resp


@router.get("/modal/backup", response_class=HTMLResponse)
def modal_backup(
    request: Request,
    month: str | None = Query(default=None),
) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "partials/backup_modal.html",
        _backup_modal_ctx(valid_month(month)),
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


@router.get("/backup.zip")
def download_backup_zip() -> Response:
    data = export_backup_zip()
    return Response(
        content=data,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="nossas-financas-backup.zip"'},
    )


@router.post("/backup/export-encrypted")
def export_encrypted_backup_route(
    request: Request,
    passphrase: str = Form(default=""),
    month: str | None = Query(default=None),
) -> Response:
    target_month = valid_month(month)
    try:
        encrypted = export_encrypted_backup(passphrase)
    except ValueError as exc:
        return _backup_modal_error(request, target_month, str(exc))
    return Response(
        content=encrypted,
        media_type="application/octet-stream",
        headers={"Content-Disposition": 'attachment; filename="nossas-financas-backup.nfbackup"'},
    )


@router.post("/backup/restore-encrypted", response_class=HTMLResponse)
async def restore_encrypted_backup_route(
    request: Request,
    backup_file: UploadFile = File(...),
    passphrase: str = Form(default=""),
    month: str | None = Query(default=None),
) -> HTMLResponse:
    target_month = valid_month(month)
    raw = await backup_file.read()
    err = ""
    if len(raw) > 15 * 1024 * 1024:
        err = "Arquivo muito grande (limite de 15 MB)."
    else:
        try:
            restore_encrypted_backup(raw, passphrase)
        except (ValueError, sqlite3.Error) as exc:
            err = str(exc)

    if err:
        return _backup_modal_error(request, target_month, err)

    ctx = build_workspace_context(target_month)
    ctx["cat_notice"] = ""
    ctx["global_notice"] = "Backup cifrado restaurado com sucesso."
    resp = templates.TemplateResponse(request, "partials/workspace.html", ctx)
    resp.headers["HX-Trigger"] = "closeModal"
    return resp


@router.post("/settings/pin", response_class=HTMLResponse)
def update_pin_route(
    request: Request,
    action: str = Form(default="set"),
    current_pin: str = Form(default=""),
    new_pin: str = Form(default=""),
    pin_timeout_min: str = Form(default="0"),
    month: str | None = Query(default=None),
) -> Response:
    target_month = valid_month(month)
    cur_hash, cur_salt, _ = get_pin_config()
    has_active_pin = bool(cur_hash and cur_salt)

    if has_active_pin and not verify_pin(current_pin.strip(), cur_hash, cur_salt):
        return _backup_modal_error(request, target_month, "PIN atual incorreto.")

    clean_action = action.strip().lower()
    if clean_action == "disable":
        with db_session() as conn:
            conn.execute(
                """
                UPDATE settings
                SET pin_hash = '', pin_salt = '', pin_timeout_min = 0, updated_at = CURRENT_TIMESTAMP
                WHERE id = 1
                """
            )
        resp = templates.TemplateResponse(
            request,
            "partials/backup_modal.html",
            _backup_modal_ctx(target_month, success_message="Bloqueio por PIN desativado."),
        )
        clear_session_cookie(resp)
        return resp

    if clean_action != "set":
        return _backup_modal_error(request, target_month, "Ação de PIN inválida.")

    clean_new = new_pin.strip()
    if len(clean_new) < 4 or len(clean_new) > 32:
        return _backup_modal_error(request, target_month, "O novo PIN deve ter entre 4 e 32 caracteres.")

    try:
        timeout_val = max(0, min(1440, int(pin_timeout_min.strip() or "0")))
    except ValueError:
        timeout_val = 0

    new_hash, new_salt = hash_pin(clean_new)
    with db_session() as conn:
        conn.execute(
            """
            UPDATE settings
            SET pin_hash = ?, pin_salt = ?, pin_timeout_min = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = 1
            """,
            (new_hash, new_salt, timeout_val),
        )
    resp = templates.TemplateResponse(
        request,
        "partials/backup_modal.html",
        _backup_modal_ctx(target_month, success_message="Bloqueio por PIN atualizado com sucesso."),
    )
    max_age = timeout_val * 60 if timeout_val > 0 else None
    set_session_cookie(resp, request=request, max_age=max_age)
    return resp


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
        return _backup_modal_error(request, target_month, err)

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
