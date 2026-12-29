from __future__ import annotations

import logging
import sqlite3

from fastapi import APIRouter, Form, Query, Request
from fastapi.responses import HTMLResponse

from repositories.categories import (
    create_category,
    create_macro,
    delete_category,
    delete_macro,
    move_macro,
    update_category,
    update_macro,
)
from routers.web import parse_history_months, templates
from services.finance import (
    build_workspace_context,
    validate_category_budget_cap,
    validate_macro_budget_cap,
)
from services.formatting import parse_pct, valid_month

router = APIRouter()
logger = logging.getLogger("nossas_financas.categories")


def _friendly_integrity_error(exc: sqlite3.IntegrityError, kind_label: str, name: str) -> str:
    msg = str(exc).lower()
    if "foreign key" in msg:
        return "A macrocategoria selecionada não existe mais."
    if "unique" in msg:
        return f"Já existe uma {kind_label} chamada '{name}'."
    return f"Não foi possível salvar a {kind_label}: violação de integridade."


@router.post("/macros", response_class=HTMLResponse)
def create_macro_route(
    request: Request,
    name: str = Form(""),
    target_pct: str = Form("0"),
    color_key: str = Form("rose"),
    includes_goals: str | None = Form(None),
    month: str = Form(""),
    filter_mode: str = Form("all"),
    selected_day: int | None = Form(None),
    macro: str = Form(""),
    status: str = Form("all"),
    q: str = Form(""),
    h: str = Form("6"),
) -> HTMLResponse:
    target_month = valid_month(month)
    clean_name = name.strip()[:40]
    clean_color = color_key if color_key in ("green", "rose", "red") else "rose"
    inc_goals = includes_goals in ("1", "true", "on", "yes")
    parsed_pct = parse_pct(target_pct)
    err = ""
    if not clean_name:
        err = "Informe um nome para a macrocategoria."
    elif parsed_pct is None:
        err = "Use um percentual entre 0 e 100."
    else:
        err = validate_macro_budget_cap(new_pct=parsed_pct)
    if not err:
        try:
            create_macro(clean_name, parsed_pct or 0.0, clean_color, inc_goals)
        except sqlite3.IntegrityError as exc:
            err = _friendly_integrity_error(exc, "macrocategoria", clean_name)
        except sqlite3.OperationalError as exc:
            logger.exception("Erro SQLite ao criar macrocategoria")
            err = f"Banco temporariamente ocupado ({exc}). Tente novamente."
    ctx = build_workspace_context(
        target_month,
        filter_mode,
        selected_day,
        macro_filter=macro,
        status_filter=status,
        search_q=q,
        history_months=parse_history_months(h),
    )
    ctx["cat_error"] = err
    ctx["cat_notice"] = "" if err else f"Macrocategoria '{clean_name}' criada."
    return templates.TemplateResponse(request, "partials/workspace.html", ctx, status_code=422 if err else 200)


@router.post("/macros/{macro_id}", response_class=HTMLResponse)
def update_macro_route(
    request: Request,
    macro_id: int,
    name: str = Form(""),
    target_pct: str = Form("0"),
    color_key: str = Form("rose"),
    includes_goals: str | None = Form(None),
    month: str = Form(""),
    filter_mode: str = Form("all"),
    selected_day: int | None = Form(None),
    macro: str = Form(""),
    status: str = Form("all"),
    q: str = Form(""),
    h: str = Form("6"),
) -> HTMLResponse:
    target_month = valid_month(month)
    clean_name = name.strip()[:40]
    clean_color = color_key if color_key in ("green", "rose", "red") else "rose"
    inc_goals = includes_goals in ("1", "true", "on", "yes")
    parsed_pct = parse_pct(target_pct)
    err = ""
    if not clean_name:
        err = "O nome da macrocategoria não pode ficar vazio."
    elif parsed_pct is None:
        err = "Use um percentual entre 0 e 100."
    else:
        err = validate_macro_budget_cap(new_pct=parsed_pct, exclude_macro_id=macro_id)
    if not err:
        try:
            ok = update_macro(
                macro_id,
                name=clean_name,
                target_pct=parsed_pct or 0.0,
                color_key=clean_color,
                includes_goals=inc_goals,
            )
            if not ok:
                err = "Macrocategoria não encontrada."
        except sqlite3.IntegrityError as exc:
            err = _friendly_integrity_error(exc, "macrocategoria", clean_name)
        except sqlite3.OperationalError as exc:
            logger.exception("Erro SQLite ao atualizar macrocategoria")
            err = f"Banco temporariamente ocupado ({exc}). Tente novamente."
    ctx = build_workspace_context(
        target_month,
        filter_mode,
        selected_day,
        macro_filter=macro,
        status_filter=status,
        search_q=q,
        history_months=parse_history_months(h),
    )
    ctx["cat_error"] = err
    ctx["cat_notice"] = "" if err else f"Macrocategoria '{clean_name}' atualizada."
    return templates.TemplateResponse(request, "partials/workspace.html", ctx, status_code=422 if err else 200)


@router.post("/macros/{macro_id}/move", response_class=HTMLResponse)
def move_macro_route(
    request: Request,
    macro_id: int,
    direction: str = Form("up"),
    month: str = Form(""),
    filter_mode: str = Form("all"),
    selected_day: int | None = Form(None),
    macro: str = Form(""),
    status: str = Form("all"),
    q: str = Form(""),
    h: str = Form("6"),
) -> HTMLResponse:
    dir_clean = "down" if direction == "down" else "up"
    move_macro(macro_id, dir_clean)
    ctx = build_workspace_context(
        valid_month(month),
        filter_mode,
        selected_day,
        macro_filter=macro,
        status_filter=status,
        search_q=q,
        history_months=parse_history_months(h),
    )
    return templates.TemplateResponse(request, "partials/workspace.html", ctx)


@router.delete("/macros/{macro_id}", response_class=HTMLResponse)
def delete_macro_route(
    request: Request,
    macro_id: int,
    month: str = Query(""),
    filter: str = Query("all"),
    day: int | None = Query(None),
    macro: str = Query(""),
    status: str = Query("all"),
    q: str = Query(""),
    h: str = Query("6"),
) -> HTMLResponse:
    ok = delete_macro(macro_id)
    ctx = build_workspace_context(
        valid_month(month),
        filter,
        day,
        macro_filter=macro,
        status_filter=status,
        search_q=q,
        history_months=parse_history_months(h),
    )
    if not ok:
        ctx["cat_error"] = "Macrocategoria não encontrada."
        ctx["cat_notice"] = ""
        return templates.TemplateResponse(request, "partials/workspace.html", ctx, status_code=404)
    ctx["cat_notice"] = "Macrocategoria excluída. As categorias dela foram movidas para Sem macrocategoria."
    return templates.TemplateResponse(request, "partials/workspace.html", ctx)


@router.post("/categories", response_class=HTMLResponse)
def create_category_route(
    request: Request,
    name: str = Form(""),
    macro_id: str = Form(""),
    target_pct: str = Form("0"),
    month: str = Form(""),
    filter_mode: str = Form("all"),
    selected_day: int | None = Form(None),
    macro: str = Form(""),
    status: str = Form("all"),
    q: str = Form(""),
    h: str = Form("6"),
) -> HTMLResponse:
    target_month = valid_month(month)
    clean_name = name.strip()[:40]
    parsed_pct = parse_pct(target_pct)
    parsed_macro: int | None = int(macro_id) if macro_id.strip().isdigit() else None
    err = ""
    if not clean_name:
        err = "Informe um nome para a categoria."
    elif parsed_pct is None:
        err = "Use um percentual entre 0 e 100."
    else:
        err = validate_category_budget_cap(new_pct=parsed_pct, exclude_name=clean_name)
    if not err:
        try:
            create_category(clean_name, parsed_macro, parsed_pct or 0.0)
        except sqlite3.IntegrityError as exc:
            err = _friendly_integrity_error(exc, "categoria", clean_name)
        except sqlite3.OperationalError as exc:
            logger.exception("Erro SQLite ao criar categoria")
            err = f"Banco temporariamente ocupado ({exc}). Tente novamente."
    ctx = build_workspace_context(
        target_month,
        filter_mode,
        selected_day,
        macro_filter=macro,
        status_filter=status,
        search_q=q,
        history_months=parse_history_months(h),
    )
    ctx["cat_error"] = err
    ctx["cat_notice"] = "" if err else f"Categoria '{clean_name}' criada."
    return templates.TemplateResponse(request, "partials/workspace.html", ctx, status_code=422 if err else 200)


@router.post("/categories/{cat_id}", response_class=HTMLResponse)
def update_category_route(
    request: Request,
    cat_id: int,
    name: str = Form(""),
    macro_id: str = Form(""),
    target_pct: str = Form("0"),
    month: str = Form(""),
    filter_mode: str = Form("all"),
    selected_day: int | None = Form(None),
    macro: str = Form(""),
    status: str = Form("all"),
    q: str = Form(""),
    h: str = Form("6"),
) -> HTMLResponse:
    target_month = valid_month(month)
    clean_name = name.strip()[:40]
    parsed_pct = parse_pct(target_pct)
    parsed_macro: int | None = int(macro_id) if macro_id.strip().isdigit() else None
    err = ""
    if not clean_name:
        err = "O nome da categoria não pode ficar vazio."
    elif parsed_pct is None:
        err = "Use um percentual entre 0 e 100."
    else:
        err = validate_category_budget_cap(new_pct=parsed_pct, exclude_cat_id=cat_id)
    if not err:
        try:
            ok = update_category(
                cat_id,
                name=clean_name,
                macro_id=parsed_macro,
                target_pct=parsed_pct or 0.0,
            )
            if not ok:
                err = "Categoria não encontrada."
        except sqlite3.IntegrityError as exc:
            err = _friendly_integrity_error(exc, "categoria", clean_name)
        except sqlite3.OperationalError as exc:
            logger.exception("Erro SQLite ao atualizar categoria")
            err = f"Banco temporariamente ocupado ({exc}). Tente novamente."
    ctx = build_workspace_context(
        target_month,
        filter_mode,
        selected_day,
        macro_filter=macro,
        status_filter=status,
        search_q=q,
        history_months=parse_history_months(h),
    )
    ctx["cat_error"] = err
    ctx["cat_notice"] = "" if err else f"Categoria '{clean_name}' salva."
    return templates.TemplateResponse(request, "partials/workspace.html", ctx, status_code=422 if err else 200)


@router.delete("/categories/{cat_id}", response_class=HTMLResponse)
def delete_category_route(
    request: Request,
    cat_id: int,
    move_to: str = Query(""),
    month: str = Query(""),
    filter: str = Query("all"),
    day: int | None = Query(None),
    macro: str = Query(""),
    status: str = Query("all"),
    q: str = Query(""),
    h: str = Query("6"),
) -> HTMLResponse:
    ok, blocking_count = delete_category(cat_id, move_to_name=move_to or None)
    ctx = build_workspace_context(
        valid_month(month),
        filter,
        day,
        macro_filter=macro,
        status_filter=status,
        search_q=q,
        history_months=parse_history_months(h),
    )
    if not ok:
        if blocking_count > 0:
            ctx["cat_error"] = (
                f"Esta categoria tem {blocking_count} lançamento(s). "
                "Escolha ou informe uma categoria de destino antes de excluir."
            )
        else:
            ctx["cat_error"] = "Não foi possível excluir a categoria."
        return templates.TemplateResponse(request, "partials/workspace.html", ctx, status_code=422)
    ctx["cat_notice"] = "Categoria excluída."
    return templates.TemplateResponse(request, "partials/workspace.html", ctx)
