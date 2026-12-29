from __future__ import annotations

import difflib
import hashlib
import re
import unicodedata
from decimal import Decimal
from typing import Any

from services.formatting import money_decimal, shift_month

_EXPLICIT_PARC_RE = re.compile(
    r"(?:parc(?:ela)?s?|prest(?:acao|ação)?)\s*[:.#-]?\s*(\d{1,2})\s*(?:/|de)\s*(\d{1,2})\b",
    re.IGNORECASE,
)
_GENERIC_SLASH_RE = re.compile(r"(?<![/\d])(\d{1,2})\s*/\s*(\d{1,2})(?![/\d])")
_DATE_CONTEXT_BEFORE_RE = re.compile(r"(?:\bem|\bdia|\bdata|\bref|\bpago\s+em|\bcompra)\s*$", re.IGNORECASE)
_STRIP_NOISE_RE = re.compile(
    r"(?:parc(?:ela)?s?\s*[:.#-]?\s*\d{1,2}\s*(?:/|de)\s*\d{1,2}|"
    r"\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b|"
    r"\b\d{4,}\b)",
    re.IGNORECASE,
)


def _norm(text: str | None) -> str:
    if not text:
        return ""
    decomposed = unicodedata.normalize("NFKD", str(text))
    ascii_txt = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", ascii_txt).strip().lower()


def compute_import_hash(
    tx_date: str,
    amount: Decimal | float | int | str,
    description: str,
    target_label: str = "",
) -> str:
    norm_date = (tx_date or "").strip()[:10]
    norm_amt = f"{money_decimal(amount):.2f}"
    norm_desc = _norm(description)
    norm_target = _norm(target_label)
    payload = f"{norm_date}|{norm_amt}|{norm_desc}|{norm_target}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def detect_installment(description: str) -> tuple[int, int] | None:
    if not description:
        return None

    m_explicit = _EXPLICIT_PARC_RE.search(description)
    if m_explicit:
        idx, total = int(m_explicit.group(1)), int(m_explicit.group(2))
        if 1 <= idx <= total <= 48 and total >= 2:
            return (idx, total)

    has_parc_word = bool(re.search(r"\bparc(?:ela)?s?\b", description, re.IGNORECASE))
    for match in _GENERIC_SLASH_RE.finditer(description):
        idx, total = int(match.group(1)), int(match.group(2))
        if not (1 <= idx <= total and total >= 2):
            continue
        before = description[: match.start()]
        if _DATE_CONTEXT_BEFORE_RE.search(before):
            continue
        if has_parc_word and total <= 48:
            return (idx, total)
        if total <= 24 and total != 12:
            return (idx, total)

    return None


def calculate_installment_start_month(ref_month: str, installment_index: int) -> str:
    if installment_index <= 1:
        return ref_month
    return shift_month(ref_month, -(installment_index - 1))


def clean_pattern_suggestion(description: str) -> str:
    cleaned = _STRIP_NOISE_RE.sub(" ", description or "")
    cleaned = re.sub(r"[^A-Za-zÀ-ÿ0-9\s]", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned:
        return (description or "").strip()[:40]
    words = cleaned.split()
    return " ".join(words[:3])[:40]


def _rule_matches(rule: dict[str, Any], raw_desc: str, norm_desc: str) -> bool:
    pattern = str(rule.get("pattern") or "").strip()
    if not pattern:
        return False
    match_type = str(rule.get("match_type") or "contains").lower()
    norm_pat = _norm(pattern)
    if match_type == "contains":
        return norm_pat in norm_desc
    if match_type == "startswith":
        return norm_desc.startswith(norm_pat)
    if match_type == "regex":
        try:
            return re.search(pattern, raw_desc, re.IGNORECASE) is not None
        except re.error:
            return False
    return False


def suggest_category_and_owner(
    description: str,
    rules: list[dict[str, Any]],
    categories: list[str],
    past_entries: list[dict[str, Any]],
    *,
    default_owner: str = "couple",
) -> dict[str, Any]:
    raw_desc = (description or "").strip()
    norm_desc = _norm(raw_desc)
    fallback_cat = "Outros" if any(_norm(c) == "outros" for c in categories) else (categories[0] if categories else "Outros")
    safe_default_owner = default_owner if default_owner in ("p1", "p2", "couple") else "couple"

    # 1. Regras aprendidas por prioridade DESC
    ordered_rules = sorted(
        rules,
        key=lambda r: (-int(r.get("priority") or 0), -int(r.get("hits_count") or 0), int(r.get("id") or 0)),
    )
    for rule in ordered_rules:
        if _rule_matches(rule, raw_desc, norm_desc):
            return {
                "category": str(rule.get("category") or fallback_cat),
                "owner": str(rule.get("owner") or safe_default_owner),
                "payment_method": str(rule.get("payment_method") or ""),
                "card_id": rule.get("card_id"),
                "default_paid_by": rule.get("default_paid_by"),
                "matched_rule_id": int(rule["id"]) if rule.get("id") is not None else None,
                "suggestion_source": "rule",
                "confidence": 1.0,
            }

    # 2. Fuzzy match contra historico de lancamentos
    best_entry: dict[str, Any] | None = None
    best_score = 0.0
    if norm_desc and past_entries:
        for entry in past_entries:
            title_norm = _norm(entry.get("title"))
            if not title_norm:
                continue
            if title_norm == norm_desc:
                score = 1.0
            elif len(title_norm) >= 4 and (title_norm in norm_desc or norm_desc in title_norm):
                score = 0.85
            else:
                score = difflib.SequenceMatcher(None, norm_desc, title_norm).ratio()
            if score > best_score:
                best_score = score
                best_entry = entry
        if best_entry is not None and best_score >= 0.62:
            return {
                "category": str(best_entry.get("category") or fallback_cat),
                "owner": str(best_entry.get("owner") or safe_default_owner),
                "payment_method": str(best_entry.get("payment_method") or ""),
                "card_id": best_entry.get("card_id"),
                "default_paid_by": best_entry.get("default_paid_by"),
                "matched_rule_id": None,
                "suggestion_source": "history",
                "confidence": round(best_score, 2),
            }

    # 3. Fuzzy match contra nomes de categorias
    if norm_desc and categories:
        cat_map = {_norm(c): c for c in categories if c.strip()}
        for norm_cat, orig_cat in cat_map.items():
            if len(norm_cat) >= 4 and norm_cat in norm_desc:
                return {
                    "category": orig_cat,
                    "owner": safe_default_owner,
                    "payment_method": "",
                    "card_id": None,
                    "default_paid_by": None,
                    "matched_rule_id": None,
                    "suggestion_source": "category",
                    "confidence": 0.72,
                }
        matches = difflib.get_close_matches(norm_desc, list(cat_map.keys()), n=1, cutoff=0.55)
        if matches:
            return {
                "category": cat_map[matches[0]],
                "owner": safe_default_owner,
                "payment_method": "",
                "card_id": None,
                "default_paid_by": None,
                "matched_rule_id": None,
                "suggestion_source": "category",
                "confidence": 0.58,
            }

    # 4. Fallback padrao
    return {
        "category": fallback_cat,
        "owner": safe_default_owner,
        "payment_method": "",
        "card_id": None,
        "default_paid_by": None,
        "matched_rule_id": None,
        "suggestion_source": "default",
        "confidence": 0.0,
    }
