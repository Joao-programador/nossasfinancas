from __future__ import annotations

import html
import re
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

_STMTTRN_BLOCK_RE = re.compile(
    r"<STMTTRN\b[^>]*>(.*?)(?:</STMTTRN>|(?=<STMTTRN\b)|</BANKTRANLIST>|</CCACCTSTMT>|</OFX>)",
    re.IGNORECASE | re.DOTALL,
)
_DTPOSTED_RE = re.compile(r"(\d{4})(\d{2})(\d{2})")
_CHARSET_RE = re.compile(r"^\s*CHARSET\s*:\s*([^\r\n]+)", re.IGNORECASE | re.MULTILINE)
_ENCODING_RE = re.compile(r"^\s*ENCODING\s*:\s*([^\r\n]+)", re.IGNORECASE | re.MULTILINE)
_AMOUNT_CLEAN_RE = re.compile(r"[^0-9,.\-+]")


def decode_ofx_bytes(raw_bytes: bytes) -> str:
    if not raw_bytes:
        return ""
    head = raw_bytes[:1024].decode("latin-1", errors="ignore")
    candidates: list[str] = []

    enc_match = _ENCODING_RE.search(head)
    cs_match = _CHARSET_RE.search(head)
    enc_val = enc_match.group(1).strip().upper() if enc_match else ""
    cs_val = cs_match.group(1).strip().upper() if cs_match else ""

    if "UTF-8" in enc_val or "UTF8" in enc_val or "65001" in cs_val:
        candidates.extend(["utf-8-sig", "utf-8"])
    if "1252" in cs_val or "WINDOWS" in cs_val or "USASCII" in enc_val:
        candidates.append("cp1252")
    if "8859-1" in cs_val or "ISO-8859-1" in cs_val or "LATIN" in cs_val:
        candidates.append("latin-1")

    for fallback in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        if fallback not in candidates:
            candidates.append(fallback)

    for enc in candidates:
        try:
            text = raw_bytes.decode(enc)
            if "\ufffd" not in text:
                return text
        except UnicodeDecodeError:
            continue
    return raw_bytes.decode("latin-1", errors="replace")


def _extract_tag(block: str, tag: str) -> str:
    # XML fechado: <TAG>valor</TAG>
    closed = re.search(
        rf"<{tag}\b[^>]*>(.*?)</{tag}>",
        block,
        re.IGNORECASE | re.DOTALL,
    )
    if closed:
        return html.unescape(re.sub(r"\s+", " ", closed.group(1)).strip())
    # SGML aberto: <TAG>valor até próxima tag ou quebra de linha
    opened = re.search(
        rf"<{tag}\b[^>]*>([^<\r\n]*)",
        block,
        re.IGNORECASE,
    )
    if opened:
        return html.unescape(re.sub(r"\s+", " ", opened.group(1)).strip())
    return ""


def _parse_ofx_date(raw: str) -> date | None:
    if not raw:
        return None
    m = _DTPOSTED_RE.search(raw)
    if not m:
        return None
    year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _parse_ofx_amount(raw: str) -> Decimal | None:
    if not raw:
        return None
    cleaned = _AMOUNT_CLEAN_RE.sub("", raw.strip())
    if not cleaned:
        return None
    if "," in cleaned and "." in cleaned:
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif "," in cleaned:
        if cleaned.count(",") == 1:
            cleaned = cleaned.replace(",", ".")
        else:
            return None
    try:
        val = Decimal(cleaned)
    except InvalidOperation:
        return None
    if not val.is_finite() or val == Decimal("0"):
        return None
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def detect_ofx_label(raw_bytes: bytes) -> str:
    text = decode_ofx_bytes(raw_bytes)
    org = _extract_tag(text, "ORG")
    acct_id = _extract_tag(text, "ACCTID")
    parts = [p for p in (org, acct_id[-4:] if len(acct_id) >= 4 else acct_id) if p]
    return " ".join(parts).strip()[:80]


def parse_ofx(raw_bytes: bytes) -> tuple[list[dict[str, Any]], list[str]]:
    text = decode_ofx_bytes(raw_bytes)
    warnings: list[str] = []
    if not text.strip():
        return [], ["Arquivo OFX vazio."]

    blocks = _STMTTRN_BLOCK_RE.findall(text)
    if not blocks:
        return [], ["Nenhuma transação <STMTTRN> encontrada no arquivo OFX."]

    items: list[dict[str, Any]] = []
    skipped_invalid = 0

    for block in blocks:
        raw_amt = _extract_tag(block, "TRNAMT")
        raw_dt = _extract_tag(block, "DTPOSTED") or _extract_tag(block, "DTUSER")
        memo = _extract_tag(block, "MEMO")
        name = _extract_tag(block, "NAME")
        fitid = _extract_tag(block, "FITID")
        trntype = _extract_tag(block, "TRNTYPE").upper()

        signed_amount = _parse_ofx_amount(raw_amt)
        tx_date = _parse_ofx_date(raw_dt)

        if signed_amount is None or tx_date is None:
            skipped_invalid += 1
            continue

        if name and memo:
            if name.lower() in memo.lower():
                description = memo
            elif memo.lower() in name.lower():
                description = name
            else:
                description = f"{name} - {memo}"
        else:
            description = memo or name or trntype or "Lançamento OFX"

        description = re.sub(r"\s+", " ", description).strip()[:160]
        kind = "income" if signed_amount > Decimal("0.00") else "expense"
        abs_amount = abs(signed_amount).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        items.append(
            {
                "tx_date": tx_date.isoformat(),
                "due_day": tx_date.day,
                "amount": abs_amount,
                "kind": kind,
                "description": description,
                "fitid": fitid[:100],
                "installment_hint": None,
                "flagged_for_review": False,
                "source_type": "ofx",
                "raw_type": trntype,
            }
        )

    if skipped_invalid:
        warnings.append(f"{skipped_invalid} registro(s) OFX ignorados por data ou valor inválido.")
    return items, warnings
