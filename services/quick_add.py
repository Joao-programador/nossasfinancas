from __future__ import annotations

import re
import sqlite3
from datetime import date
from decimal import Decimal
from typing import Any
from urllib.parse import urlencode

from repositories import entries as entry_repo
from repositories import notes as notes_repo
from repositories.connection import db_session
from services.formatting import (
    format_brl,
    normalize_search_text,
    owner_label,
    parse_brl_amount,
    valid_month,
)

VALID_TARGETS: tuple[str, ...] = (
    "auto",
    "expense",
    "income",
    "note",
    "buy",
    "grocery",
    "repair",
    "task",
    "date_idea",
    "reminder",
)

TARGET_META: dict[str, dict[str, str]] = {
    "expense": {"label": "Gasto", "color": "red", "module_table": "entries", "redirect": ""},
    "income": {"label": "Receita", "color": "green", "module_table": "entries", "redirect": ""},
    "note": {"label": "Nota", "color": "rose", "module_table": "notes_plan", "redirect": ""},
    "buy": {"label": "Comprar", "color": "amber", "module_table": "shopping_items", "redirect": "/compras?tab=precisamos"},
    "grocery": {"label": "Mercado", "color": "green", "module_table": "grocery_items", "redirect": "/compras?tab=mercado"},
    "repair": {"label": "Conserto", "color": "red", "module_table": "house_repairs", "redirect": "/casa?tab=consertos"},
    "task": {"label": "Tarefa", "color": "rose", "module_table": "house_tasks", "redirect": "/casa?tab=tarefas"},
    "date_idea": {"label": "Passeio", "color": "rose", "module_table": "date_ideas", "redirect": "/planos?tab=passeios"},
    "reminder": {"label": "Lembrete", "color": "amber", "module_table": "couple_reminders", "redirect": "/agenda?tab=lembretes"},
}

PREFIX_TARGETS: tuple[tuple[str, str], ...] = (
    ("comprar", "buy"),
    ("mercado", "grocery"),
    ("consertar", "repair"),
    ("tarefa", "task"),
    ("passeio", "date_idea"),
    ("lembrar", "reminder"),
    ("nota", "note"),
)

INSTALLMENT_RE = re.compile(r"(?<!\w)(\d{1,2})\s*[xX](?!\w)")
DUE_DAY_RE = re.compile(r"(?<!\w)dia\s+(\d{1,2})(?!\w)", re.IGNORECASE)
TODAY_RE = re.compile(r"(?<!\w)hoje(?!\w)", re.IGNORECASE)
AMOUNT_RE = re.compile(r"(?:r\$\s*)?[\d.,]+", re.IGNORECASE)
LEADING_PLUS_RE = re.compile(r"^\s*\+\s*")
TOKEN_SPAN_RE = re.compile(r"\S+")
EDGE_CONNECTORS = {"de", "do", "da", "dos", "das", "no", "na", "nos", "nas", "em", "para", "pra", "com", "por"}
CARD_KEYWORD_RE = re.compile(r"(?<!\w)(?:cart[aã]o|cr[eé]dito)(?!\w)", re.IGNORECASE)


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def _clean_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _clean_title(text: str) -> str:
    cleaned = re.sub(r"\s+", " ", text).strip(" ,.;:|-/")
    tokens = cleaned.split(" ") if cleaned else []
    while tokens and normalize_search_text(tokens[0]) in EDGE_CONNECTORS:
        tokens.pop(0)
    while tokens and normalize_search_text(tokens[-1]) in EDGE_CONNECTORS:
        tokens.pop()
    result = " ".join(tokens).strip(" ,.;:|-/")
    if result and result.islower():
        result = result[0].upper() + result[1:]
    return result[:60]


def _pop_phrase(text: str, candidates: list[str]) -> tuple[str, str | None]:
    """Remove a maior frase candidata encontrada por token normalizado."""
    spans = [(m.start(), m.end(), m.group(0)) for m in TOKEN_SPAN_RE.finditer(text)]
    if not spans or not candidates:
        return text, None

    norm_tokens = [normalize_search_text(tok.strip(",.;:()[]{}\"'")) for _, _, tok in spans]
    indexed: list[tuple[list[str], str]] = []
    for cand in candidates:
        clean_cand = (cand or "").strip()
        if not clean_cand:
            continue
        parts = [normalize_search_text(p) for p in clean_cand.split() if normalize_search_text(p)]
        if parts:
            indexed.append((parts, clean_cand))
    indexed.sort(key=lambda item: (-len(item[0]), -len(item[1])))

    for parts, original in indexed:
        n = len(parts)
        for idx in range(0, len(norm_tokens) - n + 1):
            if norm_tokens[idx : idx + n] == parts:
                start = spans[idx][0]
                end = spans[idx + n - 1][1]
                trailing = text[end:]
                lead_trim = text[:start]
                new_text = _clean_whitespace(f"{lead_trim} {trailing}")
                return new_text, original
    return text, None


def _detect_prefix_target(text: str) -> tuple[str | None, str]:
    stripped = text.strip()
    if not stripped:
        return None, ""
    if LEADING_PLUS_RE.match(stripped):
        return "income", LEADING_PLUS_RE.sub("", stripped, count=1).strip()

    first_match = TOKEN_SPAN_RE.match(stripped)
    if not first_match:
        return None, stripped
    raw_first = first_match.group(0)
    has_colon = raw_first.endswith(":")
    norm_first = normalize_search_text(raw_first.rstrip(":"))
    rest = stripped[first_match.end() :].strip()
    if has_colon:
        for prefix, target in PREFIX_TARGETS:
            if norm_first == prefix:
                return target, rest
    elif rest:
        for prefix, target in PREFIX_TARGETS:
            if norm_first == prefix:
                return target, rest
    return None, stripped


def _extract_amount(text: str) -> tuple[str, Decimal | None]:
    best: tuple[int, int, int, Decimal] | None = None
    for match in AMOUNT_RE.finditer(text):
        raw = match.group(0).strip()
        if not any(ch.isdigit() for ch in raw):
            continue
        # Ignora tokens numericos que claramente fazem parte de palavras (ex: "b12" ou "s24")
        start, end = match.span()
        if start > 0 and text[start - 1].isalpha() and not raw.lower().startswith("r$"):
            continue
        if end < len(text) and text[end].isalpha():
            continue
        dec = parse_brl_amount(raw, allow_zero=False)
        if dec is None:
            continue
        priority = 1
        if "r$" in raw.lower():
            priority = 3
        elif "," in raw or "." in raw:
            priority = 2
        candidate = (priority, start, end, dec)
        if best is None or candidate[0] > best[0] or (candidate[0] == best[0] and candidate[1] > best[1]):
            best = candidate

    if best is None:
        return text, None
    _, start, end, dec = best
    new_text = _clean_whitespace(f"{text[:start]} {text[end:]}")
    return new_text, dec


def _extract_installments(text: str) -> tuple[str, int | None]:
    for match in INSTALLMENT_RE.finditer(text):
        try:
            count = int(match.group(1))
        except ValueError:
            continue
        if 2 <= count <= 120:
            new_text = _clean_whitespace(f"{text[:match.start()]} {text[match.end():]}")
            return new_text, count
    return text, None


def _extract_due_day(text: str, today_day: int) -> tuple[str, int | None]:
    match = DUE_DAY_RE.search(text)
    if match:
        try:
            day_num = int(match.group(1))
        except ValueError:
            day_num = 0
        if 1 <= day_num <= 31:
            new_text = _clean_whitespace(f"{text[:match.start()]} {text[match.end():]}")
            return new_text, day_num

    today_match = TODAY_RE.search(text)
    if today_match:
        new_text = _clean_whitespace(f"{text[:today_match.start()]} {text[today_match.end():]}")
        return new_text, today_day

    return text, None


def _extract_owner(text: str, settings: dict[str, Any]) -> tuple[str, str | None]:
    p1_name = str(settings.get("partner1_name") or "").strip()
    p2_name = str(settings.get("partner2_name") or "").strip()

    options: list[tuple[list[str], str]] = []
    if p1_name:
        options.append(([p1_name], "p1"))
        p1_first = p1_name.split()[0]
        if len(p1_first) >= 2 and normalize_search_text(p1_first) not in ("voce", "p1"):
            options.append(([p1_first], "p1"))
    if p2_name:
        options.append(([p2_name], "p2"))
        p2_first = p2_name.split()[0]
        if len(p2_first) >= 2 and normalize_search_text(p2_first) not in ("namorada", "namorado", "p2"):
            options.append(([p2_first], "p2"))

    options.append((["casal"], "couple"))
    options.append((["p1"], "p1"))
    options.append((["p2"], "p2"))

    # Prefere nomes especificos e mais longos primeiro
    candidates_flat: list[str] = []
    owner_map: dict[str, str] = {}
    for names, key in options:
        for nm in names:
            norm_nm = normalize_search_text(nm)
            if norm_nm and norm_nm not in owner_map:
                owner_map[norm_nm] = key
                candidates_flat.append(nm)

    new_text, matched = _pop_phrase(text, candidates_flat)
    if matched:
        return new_text, owner_map.get(normalize_search_text(matched))
    return text, None


def _build_full_modal_url(
    *,
    target: str,
    month: str,
    title: str,
    amount: Decimal | None,
    due_day: int,
    owner: str,
    category: str,
) -> str:
    if target in ("expense", "income"):
        params = {
            "month": month,
            "kind": target,
            "owner": owner,
            "category": category,
            "day": str(due_day),
            "title": title,
            "amount": f"{amount:.2f}".replace(".", ",") if amount is not None else "",
        }
        return "/modal/entry/new?" + urlencode(params)
    if target == "note":
        return f"/?month={month}#notes-section"
    redirect = TARGET_META.get(target, {}).get("redirect", "")
    return redirect or f"/?month={month}"


def parse_quick_add(
    raw_text: str,
    *,
    settings: dict[str, Any],
    categories: list[str],
    card_names: list[str],
    month: str,
    today_iso: str,
    force_target: str = "auto",
) -> dict[str, Any]:
    target_month = valid_month(month)
    try:
        ref_date = date.fromisoformat((today_iso or "").strip()[:10])
    except ValueError:
        ref_date = date.today()
    today_day = ref_date.day

    clean_force = force_target if force_target in VALID_TARGETS else "auto"
    text = (raw_text or "").strip()

    prefix_target, without_prefix = _detect_prefix_target(text)
    if clean_force == "auto":
        _, probe_amount = _extract_amount(text)
        if prefix_target == "grocery" and probe_amount is not None:
            target = "expense"
            work = text
        elif prefix_target:
            target = prefix_target
            work = without_prefix
        else:
            target = "expense" if probe_amount is not None else "note"
            work = text
    else:
        target = clean_force
        work = without_prefix if (prefix_target == clean_force) else text

    installment_total: int | None = None
    due_day = today_day
    owner = "p1" if target == "income" else "couple"
    payment_method = "normal"
    card_name = ""
    category = "Extra" if target == "income" else "Outros"
    amount_dec: Decimal | None = None

    if target in ("expense", "income"):
        if target == "expense":
            work, installment_total = _extract_installments(work)
        work, parsed_day = _extract_due_day(work, today_day)
        if parsed_day is not None:
            due_day = parsed_day
        work, amount_dec = _extract_amount(work)
        work, parsed_owner = _extract_owner(work, settings)
        if parsed_owner:
            owner = parsed_owner
        if target == "expense":
            work, matched_card = _pop_phrase(work, card_names)
            if matched_card:
                payment_method = "card"
                card_name = matched_card
            else:
                card_kw = CARD_KEYWORD_RE.search(work)
                if card_kw:
                    payment_method = "card"
                    work = _clean_whitespace(f"{work[:card_kw.start()]} {work[card_kw.end():]}")
        work, matched_cat = _pop_phrase(work, categories)
        if matched_cat:
            category = matched_cat
    else:
        if target in ("buy", "repair", "date_idea", "note", "grocery"):
            work, amount_dec = _extract_amount(work)
        if target in ("note", "buy", "grocery", "reminder", "task"):
            work, parsed_owner = _extract_owner(work, settings)
            if parsed_owner:
                owner = parsed_owner
        if target in ("reminder", "task"):
            work, parsed_day = _extract_due_day(work, today_day)
            if parsed_day is not None:
                due_day = parsed_day

    title = _clean_title(work)
    if target in ("expense", "income") and not title and category and category not in ("Outros", "Extra"):
        title = category

    meta = TARGET_META[target]
    amount_float = float(amount_dec) if amount_dec is not None else None
    amount_brl = format_brl(amount_dec) if amount_dec is not None else ""
    o_label = owner_label(owner, settings)

    chips: list[dict[str, str]] = [{"label": meta["label"], "color": meta["color"]}]
    if amount_brl:
        chips.append({"label": amount_brl, "color": "green" if target == "income" else "red"})
    if target in ("expense", "income"):
        chips.append({"label": o_label, "color": "rose" if owner == "couple" else "green"})
        chips.append({"label": category, "color": "amber"})
        if payment_method == "card":
            chips.append({"label": card_name or "Cartão", "color": "rose"})
        if installment_total:
            chips.append({"label": f"{installment_total}x", "color": "rose"})
        chips.append({"label": f"Dia {due_day:02d}", "color": "amber"})
    elif target in ("note", "buy", "grocery", "reminder", "task"):
        chips.append({"label": o_label, "color": "rose" if owner == "couple" else "green"})
        if target in ("reminder", "task"):
            chips.append({"label": f"Dia {due_day:02d}", "color": "amber"})

    error = ""
    if not text:
        ready = False
    elif target in ("expense", "income"):
        if not title:
            ready = False
            error = "Informe uma descrição para o lançamento."
        elif amount_dec is None or amount_dec <= Decimal("0.00"):
            ready = False
            error = "Informe um valor maior que zero (ex: 45,90)."
        else:
            ready = True
    else:
        if not title:
            ready = False
            error = "Escreva o que deseja salvar."
        else:
            ready = True

    full_modal_url = _build_full_modal_url(
        target=target,
        month=target_month,
        title=title,
        amount=amount_dec,
        due_day=due_day,
        owner=owner,
        category=category,
    )

    return {
        "target": target,
        "target_label": meta["label"],
        "ready": ready,
        "title": title,
        "amount": amount_float,
        "amount_brl": amount_brl,
        "due_day": due_day,
        "start_month": target_month,
        "owner": owner,
        "owner_label": o_label,
        "category": category,
        "payment_method": payment_method,
        "card_name": card_name,
        "installment_total": installment_total,
        "chips": chips,
        "error": error,
        "full_modal_url": full_modal_url,
    }


def commit_quick_add(parsed: dict[str, Any], month: str) -> tuple[bool, str, int | None, str]:
    target_month = valid_month(month or parsed.get("start_month"))
    target = str(parsed.get("target") or "note")
    title = str(parsed.get("title") or "").strip()
    if not parsed.get("ready") or not title:
        return False, str(parsed.get("error") or "Preencha os dados antes de salvar."), None, ""

    if target in ("expense", "income"):
        amount = parsed.get("amount")
        if amount is None or float(amount) <= 0:
            return False, "Informe um valor maior que zero.", None, ""
        due_day = int(parsed.get("due_day") or date.today().day)
        due_day = max(1, min(31, due_day))
        inst_total = parsed.get("installment_total")
        if inst_total is not None and (int(inst_total) < 2 or int(inst_total) > 120):
            inst_total = None
        entry_repo.create_entry(
            kind=target,
            title=title[:60],
            category=str(parsed.get("category") or ("Extra" if target == "income" else "Outros"))[:40],
            owner=str(parsed.get("owner") or ("p1" if target == "income" else "couple")),
            amount=float(amount),
            due_day=due_day,
            is_recurring=bool(inst_total),
            start_month=target_month,
            payment_method=str(parsed.get("payment_method") or "normal"),
            card_name=str(parsed.get("card_name") or ""),
            installment_total=int(inst_total) if inst_total else None,
        )
        amt_txt = parsed.get("amount_brl") or format_brl(amount)
        label = TARGET_META[target]["label"]
        return True, f"{label} salvo: {title} ({amt_txt}).", None, ""

    if target == "note":
        est = float(parsed["amount"]) if parsed.get("amount") else None
        owner = str(parsed.get("owner") or "couple")
        if owner not in ("p1", "p2", "couple"):
            owner = "couple"
        notes_repo.create_note(title[:140], "idea", est, owner)
        return True, f"Nota salva: {title[:60]}.", None, ""

    meta = TARGET_META.get(target)
    if not meta:
        return False, "Tipo de registro não reconhecido.", None, ""

    table_name = meta["module_table"]
    redirect = meta["redirect"]
    owner = str(parsed.get("owner") or "couple")
    if owner not in ("p1", "p2", "couple"):
        owner = "couple"
    amount = float(parsed["amount"]) if parsed.get("amount") else None

    with db_session() as conn:
        if not _table_exists(conn, table_name):
            return False, "Este módulo será ativado nos próximos passos. Use Nota por enquanto.", None, ""

        today_str = date.today().isoformat()
        due_day = max(1, min(31, int(parsed.get("due_day") or date.today().day)))
        year, mon = map(int, target_month.split("-"))
        import calendar
        last_day = calendar.monthrange(year, mon)[1]
        due_iso = f"{year:04d}-{mon:02d}-{min(due_day, last_day):02d}"

        if target == "buy":
            conn.execute(
                """
                INSERT INTO shopping_items (title, owner, estimated_price, status)
                VALUES (?, ?, ?, 'pending')
                """,
                (title[:120], owner, round(amount, 2) if amount else None),
            )
        elif target == "grocery":
            conn.execute(
                """
                INSERT INTO grocery_items (name, added_by, estimated_price, in_cart)
                VALUES (?, ?, ?, 0)
                """,
                (title[:120], owner, round(amount, 2) if amount else None),
            )
        elif target == "repair":
            conn.execute(
                """
                INSERT INTO house_repairs (title, urgency, status, estimated_cost)
                VALUES (?, 'month', 'open', ?)
                """,
                (title[:120], round(amount, 2) if amount else None),
            )
        elif target == "task":
            conn.execute(
                """
                INSERT INTO house_tasks (title, assign_mode, current_assignee, next_due_date, is_active)
                VALUES (?, 'rotate', ?, ?, 1)
                """,
                (title[:120], owner if owner in ("p1", "p2", "couple") else "p1", due_iso),
            )
        elif target == "date_idea":
            conn.execute(
                """
                INSERT INTO date_ideas (title, estimated_cost, status)
                VALUES (?, ?, 'idea')
                """,
                (title[:120], round(amount, 2) if amount else None),
            )
        elif target == "reminder":
            conn.execute(
                """
                INSERT INTO couple_reminders (text, owner, due_date, is_done)
                VALUES (?, ?, ?, 0)
                """,
                (title[:160], owner, due_iso if parsed.get("due_day") else today_str),
            )
        else:
            return False, "Este módulo será ativado nos próximos passos. Use Nota por enquanto.", None, ""

    return True, f"{meta['label']} salvo: {title[:60]}.", None, redirect
