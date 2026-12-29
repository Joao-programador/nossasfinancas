from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse

from repositories.categories import list_all_categories
from repositories.connection import db_session
from repositories.entries import (
    create_entry,
    delete_entry,
    fetch_card_names,
    fetch_entry,
    set_entry_month_paid_by,
    toggle_entry_done,
    update_entry,
)
from repositories.settings import get_settings
from routers.web import parse_history_months, templates
from services.finance import build_workspace_context
from services.undo import (
    make_toast_header,
    record_entry_delete_undo,
    record_entry_toggle_undo,
)
from services.formatting import (
    MONTH_RE,
    amount_to_input,
    current_month_str,
    parse_amount,
    parse_amount_allow_zero,
    valid_month,
)

router = APIRouter()


def _load_modal_lookups():
    with db_session() as conn:
        return (
            get_settings(conn),
            list_all_categories(conn, "income"),
            list_all_categories(conn, "expense"),
            fetch_card_names(conn),
        )


def _validate_entry_form(
    kind: str,
    title: str,
    category: str,
    owner: str,
    amount_raw: str,
    due_day_raw: str,
    start_month: str,
    end_month: str,
    notes: str,
    payment_method: str,
    card_name: str,
    installment_total_raw: str,
    default_paid_by: str,
    month_actual_amount_raw: str = "",
) -> tuple[dict[str, Any], dict[str, str]]:
    errors: dict[str, str] = {}
    clean_kind = kind if kind in ("income", "expense") else "expense"
    clean_title = title.strip()
    clean_category = category.strip()
    clean_owner = owner if owner in ("p1", "p2", "couple") else ("p1" if clean_kind == "income" else "couple")
    clean_notes = notes.strip()
    clean_payment = payment_method if (payment_method == "card" and clean_kind == "expense") else "normal"
    clean_card_name = card_name.strip()[:40] if clean_payment == "card" else ""
    clean_paid_by = default_paid_by if (default_paid_by in ("p1", "p2", "couple") and clean_kind == "expense") else ""

    if not clean_title:
        errors["title"] = "Informe um nome para este lançamento."
    elif len(clean_title) > 60:
        errors["title"] = "Use no máximo 60 caracteres."

    if not clean_category:
        clean_category = "Extra" if clean_kind == "income" else "Outros"
    elif len(clean_category) > 40:
        errors["category"] = "Use no máximo 40 caracteres."

    parsed_amount = parse_amount(amount_raw)
    if parsed_amount is None:
        errors["amount"] = "Digite um valor maior que zero (ex: 1.500,50 ou 1500)."

    try:
        due_day = int(due_day_raw)
        if not 1 <= due_day <= 31:
            raise ValueError()
    except ValueError:
        due_day = 1
        errors["due_day"] = "Escolha um dia entre 1 e 31."

    clean_start_month = start_month.strip()
    if not MONTH_RE.match(clean_start_month):
        errors["start_month"] = "Selecione um mês válido."
        clean_start_month = current_month_str()

    clean_end_month = end_month.strip()
    if clean_end_month:
        if not MONTH_RE.match(clean_end_month):
            errors["end_month"] = "Selecione um mês final válido ou deixe em branco."
        elif "start_month" not in errors and clean_end_month < clean_start_month:
            errors["end_month"] = "O mês final não pode ser anterior ao mês inicial."

    inst_total: int | None = None
    raw_inst = installment_total_raw.strip()
    if raw_inst and clean_kind == "expense":
        try:
            n = int(raw_inst)
            if n == 1:
                inst_total = None
            elif 2 <= n <= 120:
                inst_total = n
            else:
                errors["installment_total"] = "Informe entre 2 e 120 parcelas (ou deixe em branco)."
        except ValueError:
            errors["installment_total"] = "Número de parcelas inválido."

    parsed_actual: float | None = None
    raw_actual = month_actual_amount_raw.strip()
    if raw_actual:
        val_actual = parse_amount_allow_zero(raw_actual)
        if val_actual is None or val_actual <= 0:
            errors["month_actual_amount"] = "Digite um valor mensal maior que zero ou deixe vazio."
        else:
            parsed_actual = val_actual

    if len(clean_notes) > 200:
        errors["notes"] = "A observação pode ter até 200 caracteres."

    cleaned = {
        "kind": clean_kind,
        "title": clean_title,
        "category": clean_category,
        "owner": clean_owner,
        "amount": parsed_amount,
        "due_day": due_day,
        "start_month": clean_start_month,
        "end_month": clean_end_month,
        "notes": clean_notes,
        "payment_method": clean_payment,
        "card_name": clean_card_name,
        "installment_total": inst_total,
        "default_paid_by": clean_paid_by,
        "month_actual_amount": parsed_actual,
    }
    return cleaned, errors


@router.get("/modal/entry/new", response_class=HTMLResponse)
def modal_new_entry(
    request: Request,
    month: str | None = Query(default=None),
    kind: str = Query(default="expense"),
    owner: str | None = Query(default=None),
    category: str = Query(default=""),
    day: int | None = Query(default=None),
    title: str = Query(default=""),
    amount: str = Query(default=""),
    filter: str = Query(default="all"),
    macro: str = Query(default=""),
    status: str = Query(default="all"),
    q: str = Query(default=""),
    h: str = Query(default="6"),
    from_shopping_id: str = Query(default=""),
    from_repair_id: str = Query(default=""),
) -> HTMLResponse:
    target_month = valid_month(month)
    if kind not in ("income", "expense"):
        kind = "expense"
    if owner not in ("p1", "p2", "couple"):
        owner = "p1" if kind == "income" else "couple"

    settings, income_cats, expense_cats, card_names = _load_modal_lookups()
    today = date.today()
    default_day = day if (day and 1 <= day <= 31) else today.day

    ctx = {
        "mode": "create",
        "entry_id": None,
        "month": target_month,
        "filter_mode": filter,
        "macro_filter": macro,
        "status_filter": status,
        "search_q": q,
        "history_months": parse_history_months(h),
        "selected_day": day or today.day,
        "from_shopping_id": from_shopping_id,
        "from_repair_id": from_repair_id,
        "settings": settings,
        "income_categories": income_cats,
        "expense_categories": expense_cats,
        "card_names": card_names,
        "form": {
            "kind": kind,
            "title": title[:60],
            "category": category or (income_cats[0] if kind == "income" else expense_cats[0]),
            "owner": owner,
            "amount": amount,
            "due_day": default_day,
            "is_recurring": True,
            "start_month": target_month,
            "end_month": "",
            "notes": "",
            "payment_method": "normal",
            "card_name": "",
            "installment_total": "",
            "default_paid_by": "",
            "month_actual_amount": "",
            "month_paid_by": "",
            "from_shopping_id": from_shopping_id,
            "from_repair_id": from_repair_id,
        },
        "errors": {},
    }
    return templates.TemplateResponse(request, "partials/entry_modal.html", ctx)


@router.get("/modal/entry/{entry_id}/edit", response_class=HTMLResponse)
def modal_edit_entry(
    request: Request,
    entry_id: int,
    month: str | None = Query(default=None),
    filter: str = Query(default="all"),
    day: int | None = Query(default=None),
    macro: str = Query(default=""),
    status: str = Query(default="all"),
    q: str = Query(default=""),
    h: str = Query(default="6"),
    from_shopping_id: str = Query(default=""),
    from_repair_id: str = Query(default=""),
) -> HTMLResponse:
    target_month = valid_month(month)
    with db_session() as conn:
        entry = fetch_entry(conn, entry_id, month=target_month)
        if not entry:
            raise HTTPException(status_code=404, detail="Lançamento não encontrado.")
        settings = get_settings(conn)
        income_cats = list_all_categories(conn, "income")
        expense_cats = list_all_categories(conn, "expense")
        card_names = fetch_card_names(conn)

    ctx = {
        "mode": "edit",
        "entry_id": entry_id,
        "month": target_month,
        "filter_mode": filter,
        "macro_filter": macro,
        "status_filter": status,
        "search_q": q,
        "history_months": parse_history_months(h),
        "selected_day": day or entry["due_day"],
        "settings": settings,
        "income_categories": income_cats,
        "expense_categories": expense_cats,
        "card_names": card_names,
        "form": {
            "kind": entry["kind"],
            "title": entry["title"],
            "category": entry["category"],
            "owner": entry["owner"],
            "amount": amount_to_input(entry["amount"]),
            "due_day": entry["due_day"],
            "is_recurring": entry["is_recurring"],
            "start_month": entry["start_month"],
            "end_month": entry.get("end_month") or "",
            "notes": entry["notes"],
            "payment_method": entry["payment_method"],
            "card_name": entry["card_name"],
            "installment_total": str(entry["installment_total"]) if entry.get("installment_total") else "",
            "default_paid_by": entry.get("default_paid_by") or "",
            "split_override_p1_pct": "" if entry.get("split_override_p1_pct") is None else str(entry["split_override_p1_pct"]).replace(".", ","),
            "purchase_date": entry.get("purchase_date") or "",
            "month_actual_amount": amount_to_input(entry.get("month_actual_amount")),
            "month_paid_by": entry.get("month_paid_by") or "",
        },
        "errors": {},
    }
    return templates.TemplateResponse(request, "partials/entry_modal.html", ctx)


@router.post("/entries", response_class=HTMLResponse)
def create_entry_route(
    request: Request,
    kind: str = Form("expense"),
    title: str = Form(""),
    category: str = Form(""),
    owner: str = Form("couple"),
    amount: str = Form(""),
    due_day: str = Form("1"),
    is_recurring: str | None = Form(None),
    start_month: str = Form(""),
    end_month: str = Form(""),
    notes: str = Form(""),
    payment_method: str = Form("normal"),
    card_name: str = Form(""),
    installment_total: str = Form(""),
    default_paid_by: str = Form(""),
    purchase_date: str = Form(""),
    split_override_p1_pct: str = Form(""),
    mark_done: str | None = Form(None),
    from_shopping_id: str = Form(""),
    from_repair_id: str = Form(""),
    view_month: str = Form(""),
    filter_mode: str = Form("all"),
    selected_day: int | None = Form(None),
    macro: str = Form(""),
    status: str = Form("all"),
    q: str = Form(""),
    h: str = Form("6"),
) -> HTMLResponse:
    cleaned, errors = _validate_entry_form(
        kind, title, category, owner, amount, due_day, start_month, end_month,
        notes, payment_method, card_name, installment_total, default_paid_by,
    )
    recurring_flag = is_recurring in ("1", "true", "on", "yes")
    target_month = valid_month(view_month or cleaned["start_month"])
    hist_months = parse_history_months(h)

    split_ov: float | None = None
    if split_override_p1_pct.strip() and cleaned["kind"] == "expense" and cleaned["owner"] == "couple":
        try:
            v = float(split_override_p1_pct.strip().replace(",", "."))
            if 0.0 <= v <= 100.0:
                split_ov = round(v, 1)
            else:
                errors["split_override_p1_pct"] = "Use um percentual entre 0 e 100."
        except ValueError:
            errors["split_override_p1_pct"] = "Percentual de divisão inválido."

    if errors:
        settings, income_cats, expense_cats, card_names = _load_modal_lookups()
        resp = templates.TemplateResponse(
            request,
            "partials/entry_modal.html",
            {
                "mode": "create",
                "entry_id": None,
                "month": target_month,
                "filter_mode": filter_mode,
                "macro_filter": macro,
                "status_filter": status,
                "search_q": q,
                "history_months": hist_months,
                "selected_day": selected_day or cleaned["due_day"],
                "settings": settings,
                "income_categories": income_cats,
                "expense_categories": expense_cats,
                "card_names": card_names,
                "form": {
                    **cleaned,
                    "amount": amount,
                    "installment_total": installment_total,
                    "is_recurring": recurring_flag,
                },
                "errors": errors,
            },
            status_code=422,
        )
        resp.headers["HX-Retarget"] = "#dialog-content"
        resp.headers["HX-Reswap"] = "innerHTML"
        return resp

    new_entry_id = create_entry(
        kind=cleaned["kind"],
        title=cleaned["title"],
        category=cleaned["category"],
        owner=cleaned["owner"],
        amount=cleaned["amount"],
        due_day=cleaned["due_day"],
        is_recurring=recurring_flag,
        start_month=cleaned["start_month"],
        end_month=cleaned["end_month"] or None,
        notes=cleaned["notes"],
        payment_method=cleaned["payment_method"],
        card_name=cleaned["card_name"],
        installment_total=cleaned["installment_total"],
        default_paid_by=cleaned["default_paid_by"] or None,
        split_override_p1_pct=split_ov,
        purchase_date=purchase_date.strip() or None,
        mark_done=mark_done in ("1", "true", "on", "yes"),
    )

    if from_shopping_id.strip().isdigit():
        try:
            with db_session() as conn:
                conn.execute(
                    "UPDATE shopping_items SET status = 'bought', linked_entry_id = ?, bought_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (new_entry_id, int(from_shopping_id)),
                )
        except Exception:
            pass
    if from_repair_id.strip().isdigit():
        try:
            with db_session() as conn:
                conn.execute(
                    "UPDATE house_repairs SET status = 'done', linked_entry_id = ?, actual_cost = COALESCE(actual_cost, ?), resolved_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (new_entry_id, cleaned["amount"], int(from_repair_id)),
                )
                row = conn.execute("SELECT provider_id FROM house_repairs WHERE id = ?", (int(from_repair_id),)).fetchone()
                if row and row["provider_id"]:
                    conn.execute(
                        "UPDATE service_providers SET last_price = ? WHERE id = ?",
                        (cleaned["amount"], int(row["provider_id"])),
                    )
        except Exception:
            pass

    ctx = build_workspace_context(
        target_month,
        filter_mode,
        selected_day or cleaned["due_day"],
        macro_filter=macro,
        status_filter=status,
        search_q=q,
        history_months=hist_months,
    )
    response = templates.TemplateResponse(request, "partials/workspace.html", ctx)
    response.headers["HX-Trigger"] = make_toast_header("Lançamento salvo.", close_modal=True)
    return response


@router.post("/entries/{entry_id}", response_class=HTMLResponse)
def update_entry_route(
    request: Request,
    entry_id: int,
    kind: str = Form("expense"),
    title: str = Form(""),
    category: str = Form(""),
    owner: str = Form("couple"),
    amount: str = Form(""),
    due_day: str = Form("1"),
    is_recurring: str | None = Form(None),
    start_month: str = Form(""),
    end_month: str = Form(""),
    notes: str = Form(""),
    payment_method: str = Form("normal"),
    card_name: str = Form(""),
    installment_total: str = Form(""),
    default_paid_by: str = Form(""),
    purchase_date: str = Form(""),
    split_override_p1_pct: str = Form(""),
    month_actual_amount: str = Form(""),
    month_paid_by: str = Form(""),
    view_month: str = Form(""),
    filter_mode: str = Form("all"),
    selected_day: int | None = Form(None),
    macro: str = Form(""),
    status: str = Form("all"),
    q: str = Form(""),
    h: str = Form("6"),
) -> HTMLResponse:
    cleaned, errors = _validate_entry_form(
        kind, title, category, owner, amount, due_day, start_month, end_month,
        notes, payment_method, card_name, installment_total, default_paid_by,
        month_actual_amount_raw=month_actual_amount,
    )
    recurring_flag = is_recurring in ("1", "true", "on", "yes")
    target_month = valid_month(view_month or cleaned["start_month"])
    hist_months = parse_history_months(h)
    clean_month_paid_by = month_paid_by.strip() if month_paid_by.strip() in ("p1", "p2", "couple") else ""

    split_ov: float | None = None
    if split_override_p1_pct.strip() and cleaned["kind"] == "expense" and cleaned["owner"] == "couple":
        try:
            v = float(split_override_p1_pct.strip().replace(",", "."))
            if 0.0 <= v <= 100.0:
                split_ov = round(v, 1)
            else:
                errors["split_override_p1_pct"] = "Use um percentual entre 0 e 100."
        except ValueError:
            errors["split_override_p1_pct"] = "Percentual de divisão inválido."

    if errors:
        settings, income_cats, expense_cats, card_names = _load_modal_lookups()
        resp = templates.TemplateResponse(
            request,
            "partials/entry_modal.html",
            {
                "mode": "edit",
                "entry_id": entry_id,
                "month": target_month,
                "filter_mode": filter_mode,
                "macro_filter": macro,
                "status_filter": status,
                "search_q": q,
                "history_months": hist_months,
                "selected_day": selected_day or cleaned["due_day"],
                "settings": settings,
                "income_categories": income_cats,
                "expense_categories": expense_cats,
                "card_names": card_names,
                "form": {
                    **cleaned,
                    "amount": amount,
                    "installment_total": installment_total,
                    "month_actual_amount": month_actual_amount,
                    "month_paid_by": month_paid_by,
                    "is_recurring": recurring_flag,
                },
                "errors": errors,
            },
            status_code=422,
        )
        resp.headers["HX-Retarget"] = "#dialog-content"
        resp.headers["HX-Reswap"] = "innerHTML"
        return resp

    ok = update_entry(
        entry_id,
        kind=cleaned["kind"],
        title=cleaned["title"],
        category=cleaned["category"],
        owner=cleaned["owner"],
        amount=cleaned["amount"],
        due_day=cleaned["due_day"],
        is_recurring=recurring_flag,
        start_month=cleaned["start_month"],
        end_month=cleaned["end_month"] or None,
        notes=cleaned["notes"],
        payment_method=cleaned["payment_method"],
        card_name=cleaned["card_name"],
        installment_total=cleaned["installment_total"],
        default_paid_by=cleaned["default_paid_by"] or None,
        split_override_p1_pct=split_ov,
        purchase_date=purchase_date.strip() or None,
        update_month_fields=True,
        month_context=target_month,
        month_actual_amount=cleaned["month_actual_amount"] if month_actual_amount.strip() else None,
        month_paid_by=(clean_month_paid_by or None),
    )
    if not ok:
        raise HTTPException(status_code=404, detail="Lançamento não encontrado.")

    ctx = build_workspace_context(
        target_month,
        filter_mode,
        selected_day or cleaned["due_day"],
        macro_filter=macro,
        status_filter=status,
        search_q=q,
        history_months=hist_months,
    )
    response = templates.TemplateResponse(request, "partials/workspace.html", ctx)
    response.headers["HX-Trigger"] = "closeModal"
    return response


@router.post("/entries/{entry_id}/toggle-done", response_class=HTMLResponse)
def toggle_done_route(
    request: Request,
    entry_id: int,
    month: str = Form(""),
    filter_mode: str = Form("all"),
    selected_day: int | None = Form(None),
    paid_by: str = Form(""),
    macro: str = Form(""),
    status: str = Form("all"),
    q: str = Form(""),
    h: str = Form("6"),
) -> HTMLResponse:
    target_month = valid_month(month)
    clean_paid_by = paid_by if paid_by in ("p1", "p2", "couple") else None
    with db_session() as conn:
        prev_em = conn.execute(
            "SELECT is_done, paid_by FROM entry_months WHERE entry_id = ? AND month = ?",
            (entry_id, target_month),
        ).fetchone()
    prev_done = int(prev_em["is_done"]) if prev_em else 0
    prev_pb = prev_em["paid_by"] if prev_em else None
    res = toggle_entry_done(entry_id, target_month, paid_by=clean_paid_by)
    if res is None:
        raise HTTPException(status_code=404, detail="Lançamento não encontrado.")
    undo_id = record_entry_toggle_undo(entry_id, target_month, prev_done, prev_pb)
    ctx = build_workspace_context(
        target_month,
        filter_mode,
        selected_day,
        macro_filter=macro,
        status_filter=status,
        search_q=q,
        history_months=parse_history_months(h),
    )
    resp = templates.TemplateResponse(request, "partials/workspace.html", ctx)
    resp.headers["HX-Trigger"] = make_toast_header("Status atualizado.", undo_id=undo_id)
    return resp


@router.post("/entries/{entry_id}/paid-by", response_class=HTMLResponse)
def set_paid_by_route(
    request: Request,
    entry_id: int,
    paid_by: str = Form(""),
    month: str = Form(""),
    filter_mode: str = Form("all"),
    selected_day: int | None = Form(None),
    macro: str = Form(""),
    status: str = Form("all"),
    q: str = Form(""),
    h: str = Form("6"),
) -> HTMLResponse:
    if paid_by not in ("p1", "p2", "couple", ""):
        raise HTTPException(status_code=422, detail="Responsável pelo pagamento inválido.")
    target_month = valid_month(month)
    ok = set_entry_month_paid_by(entry_id, target_month, paid_by or None)
    if not ok:
        raise HTTPException(status_code=404, detail="Lançamento não encontrado.")
    ctx = build_workspace_context(
        target_month,
        filter_mode,
        selected_day,
        macro_filter=macro,
        status_filter=status,
        search_q=q,
        history_months=parse_history_months(h),
    )
    return templates.TemplateResponse(request, "partials/workspace.html", ctx)


@router.delete("/entries/{entry_id}", response_class=HTMLResponse)
def delete_entry_route(
    request: Request,
    entry_id: int,
    month: str = Query(""),
    scope: str = Query("all"),
    filter: str = Query("all"),
    day: int | None = Query(None),
    macro: str = Query(""),
    status: str = Query("all"),
    q: str = Query(""),
    h: str = Query("6"),
) -> HTMLResponse:
    if scope not in ("all", "this_month", "from_month"):
        scope = "all"
    target_month = valid_month(month)
    undo_id: int | None = None
    with db_session() as conn:
        entry_row = conn.execute("SELECT * FROM entries WHERE id = ?", (entry_id,)).fetchone()
        if not entry_row:
            raise HTTPException(status_code=404, detail="Lançamento não encontrado.")
        em_rows = [
            dict(r)
            for r in conn.execute("SELECT * FROM entry_months WHERE entry_id = ?", (entry_id,)).fetchall()
        ]
    if scope == "all" or not entry_row["is_recurring"]:
        undo_id = record_entry_delete_undo(dict(entry_row), em_rows)
    ok = delete_entry(entry_id, target_month, scope=scope)
    if not ok:
        raise HTTPException(status_code=404, detail="Lançamento não encontrado.")
    ctx = build_workspace_context(
        target_month,
        filter,
        day,
        macro_filter=macro,
        status_filter=status,
        search_q=q,
        history_months=parse_history_months(h),
    )
    response = templates.TemplateResponse(request, "partials/workspace.html", ctx)
    response.headers["HX-Trigger"] = make_toast_header("Lançamento excluído.", undo_id=undo_id, close_modal=True)
    return response
