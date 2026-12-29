from __future__ import annotations

import re
from decimal import Decimal
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, Form, Query, Request, UploadFile
from fastapi.responses import HTMLResponse

from repositories.categories import list_all_categories
from repositories.connection import db_session
from repositories.imports import (
    check_existing_hashes,
    commit_import_batch,
    create_import_rule,
    delete_import_rule,
    fetch_accounts_simple,
    fetch_credit_cards_simple,
    fetch_import_batches,
    fetch_import_rules,
    fetch_past_entries_for_matching,
    rollback_import_batch,
)
from routers.web import build_shell_context, templates
from services.formatting import (
    MONTH_RE,
    amount_to_input,
    format_brl,
    money_decimal,
    parse_brl_amount,
    shift_month,
    valid_month,
)
from services.importers import (
    PYPDF_AVAILABLE,
    calculate_installment_start_month,
    clean_pattern_suggestion,
    compute_import_hash,
    detect_installment,
    parse_statement_file,
    suggest_category_and_owner,
)
from services.undo import make_toast_header

router = APIRouter()

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
ALLOWED_EXTENSIONS = {".ofx", ".csv", ".pdf"}

_PROFILE_LABELS = {
    "ofx": "OFX / SGML",
    "nubank_card": "Nubank Cartão (CSV)",
    "nubank_account": "Nubank Conta (CSV)",
    "inter": "Banco Inter (CSV)",
    "itau": "Itaú (CSV)",
    "bradesco": "Bradesco (CSV)",
    "santander": "Santander (CSV)",
    "c6": "C6 Bank (CSV)",
    "generic": "CSV Genérico",
    "pdf_assistido": "PDF Assistido",
}


def _safe_int(raw: str | int | None) -> int | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    try:
        return int(text)
    except ValueError:
        return None


def _render_block(block_name: str, ctx: dict[str, Any]) -> str:
    tmpl = templates.env.get_template("financas/importar.html")
    block_fn = tmpl.blocks[block_name]
    return "".join(block_fn(tmpl.new_context(ctx)))


def _base_import_context(month: str) -> dict[str, Any]:
    shell = build_shell_context("financas", month=month)
    with db_session() as conn:
        batches = fetch_import_batches(conn)
        rules = fetch_import_rules(conn)
        expense_cats = list_all_categories(conn, "expense")
        income_cats = list_all_categories(conn, "income")
        cards = fetch_credit_cards_simple(conn)
        accounts = fetch_accounts_simple(conn)
    all_cats = list(dict.fromkeys(list(expense_cats) + list(income_cats)))
    return {
        **shell,
        "step": 1,
        "batches": batches,
        "rules": rules,
        "expense_categories": expense_cats,
        "income_categories": income_cats,
        "all_categories": all_cats,
        "credit_cards": cards,
        "accounts": accounts,
        "pypdf_available": PYPDF_AVAILABLE,
        "profile_labels": _PROFILE_LABELS,
        "warnings": [],
        "error_message": "",
        "rule_error": "",
        "parsed_items": [],
        "commit_result": None,
        "batch_meta": {},
        "review_summary": {},
        "target_type": "account",
        "selected_card_id": "",
        "selected_account_id": "",
        "target_label": "",
        "default_owner": "couple",
        "financas_subtab": "importar",
    }


@router.get("/financas/importar", response_class=HTMLResponse)
async def importar_page(
    request: Request,
    month: str | None = Query(default=None),
):
    target_month = valid_month(month)
    ctx = _base_import_context(target_month)
    return templates.TemplateResponse(request, "financas/importar.html", ctx)


@router.post("/imports/parse", response_class=HTMLResponse)
async def parse_import_file(
    request: Request,
    file: UploadFile = File(...),
    target_month: str = Form(""),
    target_type: str = Form("account"),
    card_id: str = Form(""),
    account_id: str = Form(""),
    target_label: str = Form(""),
    default_owner: str = Form("couple"),
):
    month = valid_month(target_month)
    ctx = _base_import_context(month)
    ctx["target_type"] = target_type if target_type in ("account", "card") else "account"
    ctx["selected_card_id"] = card_id.strip()
    ctx["selected_account_id"] = account_id.strip()
    ctx["target_label"] = target_label.strip()
    ctx["default_owner"] = default_owner if default_owner in ("p1", "p2", "couple") else "couple"

    filename = Path(file.filename or "").name.strip() or "arquivo"
    ext = Path(filename).suffix.lower()

    if ext not in ALLOWED_EXTENSIONS:
        ctx["error_message"] = "Formato não suportado. Envie um arquivo .ofx, .csv ou .pdf."
        return HTMLResponse(_render_block("flow_section", ctx), status_code=422)

    raw_bytes = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        ctx["error_message"] = "Arquivo excede o limite de 10 MB."
        return HTMLResponse(_render_block("flow_section", ctx), status_code=422)
    if not raw_bytes:
        ctx["error_message"] = "O arquivo enviado está vazio."
        return HTMLResponse(_render_block("flow_section", ctx), status_code=422)

    chosen_card_id = _safe_int(card_id) if ctx["target_type"] == "card" else None
    chosen_account_id = _safe_int(account_id) if ctx["target_type"] == "account" else None
    assume_card = ctx["target_type"] == "card"

    source_type, detected_profile, raw_items, warnings = parse_statement_file(
        raw_bytes,
        filename,
        fallback_month=month,
        assume_card=assume_card,
    )

    if not raw_items:
        ctx["error_message"] = warnings[0] if warnings else "Nenhum lançamento encontrado no arquivo."
        ctx["warnings"] = warnings[1:]
        return HTMLResponse(_render_block("flow_section", ctx), status_code=422)

    if source_type == "csv" and detected_profile in ("nubank_card", "c6"):
        assume_card = True
        ctx["target_type"] = "card"

    eff_label = target_label.strip()
    if not eff_label:
        if chosen_card_id:
            for c in ctx["credit_cards"]:
                if int(c["id"]) == chosen_card_id:
                    eff_label = str(c["name"])
                    break
        elif chosen_account_id:
            for a in ctx["accounts"]:
                if int(a["id"]) == chosen_account_id:
                    eff_label = str(a["name"])
                    break
    if not eff_label:
        eff_label = detected_profile if source_type == "ofx" else _PROFILE_LABELS.get(detected_profile, source_type.upper())

    with db_session() as conn:
        rules = fetch_import_rules(conn)
        past_entries = fetch_past_entries_for_matching(conn)
        expense_cats = ctx["expense_categories"]
        income_cats = ctx["income_categories"]

        all_hashes = [
            compute_import_hash(it["tx_date"], it["amount"], it["description"], eff_label)
            for it in raw_items
        ]
        existing_hashes = check_existing_hashes(conn, all_hashes)

    seen_hashes: set[str] = set()
    parsed_items: list[dict[str, Any]] = []
    total_expense = Decimal("0.00")
    total_income = Decimal("0.00")
    dup_count = 0
    flagged_count = 0
    installment_count = 0
    rule_hit_count = 0

    for idx, it in enumerate(raw_items):
        imp_hash = all_hashes[idx]
        is_db_dup = imp_hash in existing_hashes
        is_file_dup = imp_hash in seen_hashes
        is_duplicate = is_db_dup or is_file_dup
        seen_hashes.add(imp_hash)

        kind = it.get("kind") or "expense"
        cats_pool = income_cats if kind == "income" else expense_cats
        suggestion = suggest_category_and_owner(
            it["description"],
            rules,
            cats_pool,
            past_entries,
            default_owner=ctx["default_owner"],
        )

        hint = it.get("installment_hint") or detect_installment(it["description"])
        tx_month = it["tx_date"][:7] if len(it["tx_date"]) >= 7 else month
        if hint:
            inst_idx, inst_total = hint
            start_month = calculate_installment_start_month(tx_month, inst_idx)
            end_month = shift_month(start_month, inst_total - 1)
            installment_label = f"{inst_idx}/{inst_total}"
            installment_count += 1
        else:
            inst_idx, inst_total = None, None
            start_month = tx_month
            end_month = ""
            installment_label = ""

        item_pm = "card" if assume_card else (suggestion.get("payment_method") or "normal")
        item_card_id = chosen_card_id if assume_card else suggestion.get("card_id")
        if item_card_id and not item_pm:
            item_pm = "card"

        flagged = bool(it.get("flagged_for_review"))
        if is_duplicate:
            dup_count += 1
        if flagged:
            flagged_count += 1
        if suggestion.get("suggestion_source") == "rule":
            rule_hit_count += 1

        amt = money_decimal(it["amount"])
        if not is_duplicate:
            if kind == "income":
                total_income += amt
            else:
                total_expense += amt

        parsed_items.append(
            {
                "index": idx,
                "selected": not is_duplicate,
                "tx_date": it["tx_date"],
                "due_day": int(it["due_day"]),
                "amount": amt,
                "amount_input": amount_to_input(amt),
                "amount_brl": format_brl(amt),
                "kind": kind,
                "description": it["description"],
                "title": it["description"],
                "fitid": it.get("fitid") or "",
                "import_hash": imp_hash,
                "is_duplicate": is_duplicate,
                "duplicate_reason": "Já importado" if is_db_dup else ("Repetido no arquivo" if is_file_dup else ""),
                "flagged_for_review": flagged,
                "installment_index": inst_idx,
                "installment_total": inst_total,
                "installment_label": installment_label,
                "start_month": start_month,
                "end_month": end_month,
                "category": suggestion["category"],
                "owner": suggestion["owner"],
                "payment_method": item_pm,
                "card_id": item_card_id or "",
                "account_id": chosen_account_id or "",
                "default_paid_by": suggestion.get("default_paid_by") or "",
                "matched_rule_id": suggestion.get("matched_rule_id") or "",
                "suggestion_source": suggestion["suggestion_source"],
                "rule_pattern": clean_pattern_suggestion(it["description"]),
            }
        )

    ctx["step"] = 2
    ctx["parsed_items"] = parsed_items
    ctx["warnings"] = warnings
    ctx["batch_meta"] = {
        "source_type": source_type,
        "profile": detected_profile,
        "profile_label": _PROFILE_LABELS.get(detected_profile, source_type.upper()),
        "filename": filename,
        "target_label": eff_label,
        "card_id": chosen_card_id or "",
        "account_id": chosen_account_id or "",
    }
    ctx["review_summary"] = {
        "total_rows": len(parsed_items),
        "new_rows": len(parsed_items) - dup_count,
        "duplicate_rows": dup_count,
        "flagged_rows": flagged_count,
        "installment_rows": installment_count,
        "rule_hits": rule_hit_count,
        "total_expense": total_expense,
        "total_income": total_income,
    }
    return HTMLResponse(_render_block("flow_section", ctx))


@router.post("/imports/commit", response_class=HTMLResponse)
async def commit_import(request: Request):
    form = await request.form()
    month = valid_month(str(form.get("target_month") or ""))
    row_count = max(0, _safe_int(str(form.get("row_count") or "0")) or 0)
    source_type = str(form.get("source_type") or "csv").lower()
    if source_type not in ("ofx", "csv", "pdf"):
        source_type = "csv"
    filename = str(form.get("filename") or "arquivo").strip()[:160]
    target_label = str(form.get("target_label") or "").strip()[:120]

    items_to_save: list[dict[str, Any]] = []
    new_rules: list[dict[str, Any]] = []
    skipped_unselected = 0
    skipped_invalid = 0

    for i in range(row_count):
        if form.get(f"selected_{i}") != "1":
            skipped_unselected += 1
            continue

        raw_amount = str(form.get(f"amount_{i}") or "")
        amt = parse_brl_amount(raw_amount, allow_zero=False)
        if amt is None:
            skipped_invalid += 1
            continue

        kind = str(form.get(f"kind_{i}") or "expense")
        if kind not in ("income", "expense"):
            kind = "expense"

        title = str(form.get(f"title_{i}") or "").strip()[:160] or "Lançamento importado"
        category = str(form.get(f"category_{i}") or "Outros").strip()[:60] or "Outros"
        owner = str(form.get(f"owner_{i}") or "couple")
        if owner not in ("p1", "p2", "couple"):
            owner = "couple"

        tx_date = str(form.get(f"tx_date_{i}") or "").strip()
        due_day = max(1, min(31, _safe_int(str(form.get(f"due_day_{i}") or "1")) or 1))
        start_month = str(form.get(f"start_month_{i}") or "").strip()
        if not MONTH_RE.match(start_month):
            start_month = tx_date[:7] if (len(tx_date) >= 7 and MONTH_RE.match(tx_date[:7])) else month

        inst_total_raw = _safe_int(str(form.get(f"installment_total_{i}") or ""))
        inst_total = inst_total_raw if (inst_total_raw and 2 <= inst_total_raw <= 48) else None

        payment_method = str(form.get(f"payment_method_{i}") or "normal")
        if payment_method not in ("normal", "card"):
            payment_method = "normal"

        card_id = _safe_int(str(form.get(f"card_id_{i}") or ""))
        account_id = _safe_int(str(form.get(f"account_id_{i}") or ""))
        default_paid_by = str(form.get(f"default_paid_by_{i}") or "").strip() or None
        matched_rule_id = _safe_int(str(form.get(f"matched_rule_id_{i}") or ""))
        imp_hash = str(form.get(f"import_hash_{i}") or "").strip()
        if not imp_hash:
            imp_hash = compute_import_hash(tx_date or f"{start_month}-{due_day:02d}", amt, title, target_label)

        items_to_save.append(
            {
                "kind": kind,
                "title": title,
                "category": category,
                "owner": owner,
                "amount": amt,
                "due_day": due_day,
                "tx_date": tx_date,
                "start_month": start_month,
                "installment_total": inst_total,
                "payment_method": payment_method,
                "card_id": card_id,
                "account_id": account_id,
                "default_paid_by": default_paid_by,
                "import_hash": imp_hash,
                "matched_rule_id": matched_rule_id,
                "notes": f"Importado de {filename}",
            }
        )

        if form.get(f"save_rule_{i}") == "1":
            pattern = str(form.get(f"rule_pattern_{i}") or "").strip() or clean_pattern_suggestion(title)
            if pattern:
                new_rules.append(
                    {
                        "pattern": pattern,
                        "match_type": "contains",
                        "category": category,
                        "owner": owner,
                        "payment_method": payment_method,
                        "card_id": card_id,
                        "default_paid_by": default_paid_by,
                        "priority": 10,
                    }
                )

    if not items_to_save:
        ctx = _base_import_context(month)
        ctx["error_message"] = "Selecione ao menos um lançamento com valor válido para importar."
        resp = HTMLResponse(_render_block("flow_section", ctx), status_code=422)
        resp.headers["HX-Trigger"] = make_toast_header("Nenhum item selecionado.", level="warn")
        return resp

    result = commit_import_batch(
        {"source_type": source_type, "filename": filename, "target_label": target_label},
        items_to_save,
        new_rules,
    )
    result["filename"] = filename
    result["target_label"] = target_label
    result["source_type"] = source_type
    result["unselected_count"] = skipped_unselected
    result["invalid_count"] = skipped_invalid

    ctx = _base_import_context(month)
    ctx["step"] = 3
    ctx["commit_result"] = result

    flow_html = _render_block("flow_section", ctx)
    batches_html = _render_block("batches_section", ctx).replace(
        '<section id="batches-section"',
        '<section id="batches-section" hx-swap-oob="outerHTML"',
        1,
    )
    rules_html = _render_block("rules_section", ctx).replace(
        '<section id="rules-section"',
        '<section id="rules-section" hx-swap-oob="outerHTML"',
        1,
    )
    resp = HTMLResponse(flow_html + batches_html + rules_html)
    toast_msg = f"Lote #{result['batch_id']}: {result['inserted_count']} lançamento(s) importado(s)."
    resp.headers["HX-Trigger"] = make_toast_header(toast_msg, level="ok")
    return resp


@router.delete("/imports/{batch_id}", response_class=HTMLResponse)
async def undo_import_batch(
    batch_id: int,
    month: str | None = Query(default=None),
):
    target_month = valid_month(month)
    deleted = rollback_import_batch(batch_id)
    ctx = _base_import_context(target_month)
    if deleted is None:
        resp = HTMLResponse(_render_block("batches_section", ctx), status_code=404)
        resp.headers["HX-Trigger"] = make_toast_header("Lote não encontrado.", level="warn")
        return resp

    html = _render_block("batches_section", ctx)
    resp = HTMLResponse(html)
    resp.headers["HX-Trigger"] = make_toast_header(
        f"Lote #{batch_id} desfeito ({deleted['deleted_entries']} lançamento(s) removido(s)).",
        level="info",
    )
    return resp


@router.post("/import-rules", response_class=HTMLResponse)
async def add_import_rule(
    pattern: str = Form(""),
    match_type: str = Form("contains"),
    category: str = Form("Outros"),
    owner: str = Form("couple"),
    payment_method: str = Form("normal"),
    card_id: str = Form(""),
    default_paid_by: str = Form(""),
    priority: str = Form("10"),
    month: str = Form(""),
):
    target_month = valid_month(month)
    clean_pat = pattern.strip()
    clean_match = match_type if match_type in ("contains", "startswith", "regex") else "contains"

    if not clean_pat:
        ctx = _base_import_context(target_month)
        ctx["rule_error"] = "Informe o texto ou padrão da regra."
        return HTMLResponse(_render_block("rules_section", ctx), status_code=422)

    if clean_match == "regex":
        try:
            re.compile(clean_pat, re.IGNORECASE)
        except re.error as exc:
            ctx = _base_import_context(target_month)
            ctx["rule_error"] = f"Expressão regular inválida: {exc}"
            return HTMLResponse(_render_block("rules_section", ctx), status_code=422)

    prio_val = _safe_int(priority)
    if prio_val is None:
        prio_val = 10

    create_import_rule(
        pattern=clean_pat,
        match_type=clean_match,
        category=category.strip() or "Outros",
        owner=owner if owner in ("p1", "p2", "couple") else "couple",
        payment_method=payment_method if payment_method in ("normal", "card") else "normal",
        card_id=_safe_int(card_id),
        default_paid_by=default_paid_by.strip() or None,
        priority=prio_val,
    )

    ctx = _base_import_context(target_month)
    resp = HTMLResponse(_render_block("rules_section", ctx))
    resp.headers["HX-Trigger"] = make_toast_header("Regra de importação salva.", level="ok")
    return resp


@router.delete("/import-rules/{rule_id}", response_class=HTMLResponse)
async def remove_import_rule(
    rule_id: int,
    month: str | None = Query(default=None),
):
    target_month = valid_month(month)
    ok = delete_import_rule(rule_id)
    ctx = _base_import_context(target_month)
    resp = HTMLResponse(_render_block("rules_section", ctx), status_code=200 if ok else 404)
    if ok:
        resp.headers["HX-Trigger"] = make_toast_header("Regra removida.", level="info")
    else:
        resp.headers["HX-Trigger"] = make_toast_header("Regra não encontrada.", level="warn")
    return resp
