from __future__ import annotations

import csv
import io
import re
import unicodedata
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

_PT_MONTHS = {
    "jan": 1,
    "fev": 2,
    "feb": 2,
    "mar": 3,
    "abr": 4,
    "apr": 4,
    "mai": 5,
    "may": 5,
    "jun": 6,
    "jul": 7,
    "ago": 8,
    "aug": 8,
    "set": 9,
    "sep": 9,
    "out": 10,
    "oct": 10,
    "nov": 11,
    "dez": 12,
    "dec": 12,
}

_DATE_ISO_RE = re.compile(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})")
_DATE_BR_RE = re.compile(r"^(\d{1,2})[-/](\d{1,2})[-/](\d{2,4})")
_DATE_SHORT_BR_RE = re.compile(r"^(\d{1,2})/(\d{1,2})$")
_DATE_TEXT_RE = re.compile(r"^(\d{1,2})\s+([a-z]{3})\.?(?:\s+(\d{2,4}))?$", re.IGNORECASE)
_STRICT_SIGNED_NUM_RE = re.compile(r"^-?\d+(\.\d+)?$")
_BR_THOUSANDS_RE = re.compile(r"^-?[1-9]\d{0,2}(\.\d{3})+$")
_COMMA_THOUSANDS_RE = re.compile(r"^-?[1-9]\d{0,2}(,\d{3}){2,}$")


def _norm_header(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", (text or "").replace("\ufeff", ""))
    ascii_txt = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", ascii_txt).strip().lower()


def decode_csv_bytes(raw_bytes: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            text = raw_bytes.decode(enc)
            if "\ufffd" not in text:
                return text
        except UnicodeDecodeError:
            continue
    return raw_bytes.decode("latin-1", errors="replace")


def detect_delimiter(text: str) -> str:
    sample_lines = [ln for ln in text.splitlines()[:25] if ln.strip()]
    if not sample_lines:
        return ";"
    counts = {sep: sum(ln.count(sep) for ln in sample_lines) for sep in (";", ",", "\t")}
    best = max(counts, key=lambda k: counts[k])
    if counts[best] > 0:
        return best
    return ";"


def parse_csv_date(raw: str, fallback_year: int | None = None) -> date | None:
    text = (raw or "").strip()
    if not text:
        return None
    m_iso = _DATE_ISO_RE.match(text)
    if m_iso:
        try:
            return date(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)))
        except ValueError:
            return None
    m_br = _DATE_BR_RE.match(text)
    if m_br:
        day, mon, year = int(m_br.group(1)), int(m_br.group(2)), int(m_br.group(3))
        if year < 100:
            year += 2000
        try:
            return date(year, mon, day)
        except ValueError:
            return None
    m_short = _DATE_SHORT_BR_RE.match(text)
    if m_short and fallback_year:
        try:
            return date(fallback_year, int(m_short.group(2)), int(m_short.group(1)))
        except ValueError:
            return None
    m_txt = _DATE_TEXT_RE.match(_norm_header(text))
    if m_txt:
        day = int(m_txt.group(1))
        mon = _PT_MONTHS.get(m_txt.group(2).lower())
        year_raw = m_txt.group(3)
        year = int(year_raw) if year_raw else (fallback_year or date.today().year)
        if year < 100:
            year += 2000
        if mon:
            try:
                return date(year, mon, day)
            except ValueError:
                return None
    return None


def parse_signed_amount(raw: str) -> Decimal | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None

    negative = False
    if text.startswith("(") and text.endswith(")"):
        negative = True
        text = text[1:-1].strip()

    upper = text.upper()
    if upper.endswith(" D") or upper.endswith("-D"):
        negative = True
        text = text[:-2].strip()
    elif upper.endswith(" C") or upper.endswith("-C"):
        text = text[:-2].strip()
    elif upper.endswith("-"):
        negative = True
        text = text[:-1].strip()

    cleaned = (
        text.replace("R$", "")
        .replace("r$", "")
        .replace("US$", "")
        .replace(" ", "")
        .replace("\u00a0", "")
        .replace("+", "")
    )
    if cleaned.startswith("-"):
        negative = not negative
        cleaned = cleaned[1:]
    if not cleaned:
        return None

    has_comma = "," in cleaned
    has_dot = "." in cleaned

    if has_comma and has_dot:
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif has_comma:
        if _COMMA_THOUSANDS_RE.match(cleaned):
            cleaned = cleaned.replace(",", "")
        elif cleaned.count(",") == 1:
            cleaned = cleaned.replace(",", ".")
        else:
            return None
    elif has_dot:
        if _BR_THOUSANDS_RE.match(cleaned):
            cleaned = cleaned.replace(".", "")
        elif cleaned.count(".") > 1:
            return None

    if not _STRICT_SIGNED_NUM_RE.match(cleaned):
        return None

    try:
        val = Decimal(cleaned)
    except InvalidOperation:
        return None
    if not val.is_finite() or val == Decimal("0"):
        return None
    val = val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return -val if negative else val


def _find_col(headers: list[str], candidates: tuple[str, ...]) -> int | None:
    for cand in candidates:
        for idx, h in enumerate(headers):
            if h == cand:
                return idx
    for cand in candidates:
        for idx, h in enumerate(headers):
            if cand in h:
                return idx
    return None


def _detect_header_and_profile(rows: list[list[str]]) -> tuple[int, str, list[str]]:
    best_idx = 0
    best_profile = "generic"
    best_headers: list[str] = []

    for idx, row in enumerate(rows[:25]):
        norm_row = [_norm_header(c) for c in row]
        non_empty = [c for c in norm_row if c]
        if len(non_empty) < 2:
            continue
        joined = set(norm_row)

        # C6 Bank fatura cartao
        if "data de compra" in joined and ("valor (em r$)" in joined or any("valor" in c for c in norm_row)):
            return idx, "c6", norm_row

        # Nubank conta corrente
        if {"data", "valor", "identificador", "descricao"}.issubset(joined):
            return idx, "nubank_account", norm_row

        # Nubank cartao
        if {"date", "title", "amount"}.issubset(joined):
            return idx, "nubank_card", norm_row

        # Banco Inter (extrato ou fatura)
        if any("data lancamento" in c for c in norm_row) and any("valor" in c for c in norm_row):
            return idx, "inter", norm_row
        if {"data", "lancamento", "valor"}.issubset(joined) and any(
            "tipo" in c or "categoria" in c or "saldo" in c for c in norm_row
        ):
            if any("tipo" in c for c in norm_row):
                return idx, "inter", norm_row

        # Bradesco (colunas separadas de credito/debito)
        has_date = any(c in ("data", "data mov.", "data lancamento") or c.startswith("data") for c in norm_row)
        has_cred = any("credito" in c for c in norm_row)
        has_deb = any("debito" in c for c in norm_row)
        if has_date and has_cred and has_deb:
            return idx, "bradesco", norm_row

        # Itau
        if has_date and any("lancamento" in c for c in norm_row) and (
            any("origem" in c or "ag./origem" in c or "agencia" in c for c in norm_row)
            or any("razao social" in c for c in norm_row)
        ):
            return idx, "itau", norm_row

        # Santander
        if has_date and any("documento" in c or "nr. doc" in c for c in norm_row) and any(
            "descricao" in c or "historico" in c for c in norm_row
        ):
            return idx, "santander", norm_row

        # Candidato generico / fallback
        has_desc = any(
            any(k in c for k in ("descricao", "historico", "lancamento", "title", "estabelecimento", "memo", "nome"))
            for c in norm_row
        )
        has_amt = any(any(k in c for k in ("valor", "amount", "quantia")) for c in norm_row)
        if has_date and (has_desc or has_amt) and not best_headers:
            best_idx = idx
            best_headers = norm_row
            if "lancamento" in joined and any("valor" in c for c in norm_row):
                best_profile = "itau"
            elif any("historico" in c for c in norm_row) and any("valor" in c for c in norm_row):
                best_profile = "santander"
            else:
                best_profile = "generic"

    if best_headers:
        return best_idx, best_profile, best_headers
    first_norm = [_norm_header(c) for c in rows[0]] if rows else []
    return 0, "generic", first_norm


def _parse_installment_cell(raw: str) -> tuple[int, int] | None:
    text = (raw or "").strip()
    if not text or text.lower() in ("unica", "única", "-", "a vista", "à vista"):
        return None
    m = re.search(r"(\d{1,2})\s*/\s*(\d{1,2})", text)
    if not m:
        return None
    idx, total = int(m.group(1)), int(m.group(2))
    if 1 <= idx <= total <= 48 and total >= 2:
        return (idx, total)
    return None


def _get_cell(row: list[str], idx: int | None) -> str:
    if idx is None or idx < 0 or idx >= len(row):
        return ""
    return row[idx].strip()


def parse_csv(raw_bytes: bytes, fallback_month: str | None = None) -> tuple[str, list[dict[str, Any]], list[str]]:
    text = decode_csv_bytes(raw_bytes)
    warnings: list[str] = []
    if not text.strip():
        return "generic", [], ["Arquivo CSV vazio."]

    delimiter = detect_delimiter(text)
    try:
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
        rows = [r for r in reader if any(c.strip() for c in r)]
    except csv.Error as exc:
        return "generic", [], [f"Arquivo CSV malformado: {exc}"]
    if not rows:
        return "generic", [], ["Nenhuma linha válida encontrada no CSV."]

    header_idx, profile, headers = _detect_header_and_profile(rows)
    data_rows = rows[header_idx + 1 :]
    if not data_rows:
        return profile, [], ["Arquivo CSV contém apenas cabeçalho, sem lançamentos."]

    fallback_year = int(fallback_month.split("-")[0]) if (fallback_month and "-" in fallback_month) else date.today().year

    date_col = _find_col(headers, ("data de compra", "data lancamento", "data", "date", "dt"))
    desc_col = _find_col(
        headers,
        ("descricao", "historico", "lancamento", "title", "estabelecimento", "memo", "nome", "detalhe"),
    )
    extra_desc_col = _find_col(headers, ("historico",)) if profile == "inter" else None
    amount_col = _find_col(headers, ("valor (em r$)", "valor (r$)", "valor", "amount", "quantia"))
    credit_col = _find_col(headers, ("credito (r$)", "credito"))
    debit_col = _find_col(headers, ("debito (r$)", "debito"))
    id_col = _find_col(headers, ("identificador", "documento", "nr. doc", "fitid", "id"))
    parc_col = _find_col(headers, ("parcela", "installment"))

    # Em faturas de cartao (Nubank Cartao / C6), valor positivo representa compra/despesa
    card_positive_is_expense = profile in ("nubank_card", "c6")

    if date_col is None:
        warnings.append("Coluna de data não identificada automaticamente; usando primeira coluna.")
        date_col = 0
    if desc_col is None:
        desc_col = 1 if len(headers) > 1 else 0
    if amount_col is None and (credit_col is None and debit_col is None):
        amount_col = len(headers) - 1

    items: list[dict[str, Any]] = []
    skipped = 0

    for row in data_rows:
        tx_date = parse_csv_date(_get_cell(row, date_col), fallback_year=fallback_year)
        if tx_date is None:
            skipped += 1
            continue

        desc_main = _get_cell(row, desc_col)
        if extra_desc_col is not None and extra_desc_col != desc_col:
            prefix = _get_cell(row, extra_desc_col)
            if prefix and prefix.lower() not in desc_main.lower():
                desc_main = f"{prefix} - {desc_main}" if desc_main else prefix
        description = re.sub(r"\s+", " ", desc_main).strip()[:160]
        if not description:
            description = f"Lançamento ({profile})"

        lower_desc = _norm_header(description)
        if lower_desc in ("saldo anterior", "saldo final", "saldo do dia", "s a l d o", "saldo"):
            continue

        signed_amount: Decimal | None = None
        if credit_col is not None or debit_col is not None:
            cred = parse_signed_amount(_get_cell(row, credit_col)) if credit_col is not None else None
            deb = parse_signed_amount(_get_cell(row, debit_col)) if debit_col is not None else None
            if cred is not None and cred != Decimal("0.00"):
                signed_amount = abs(cred)
            elif deb is not None and deb != Decimal("0.00"):
                signed_amount = -abs(deb)
        else:
            signed_amount = parse_signed_amount(_get_cell(row, amount_col))

        if signed_amount is None or signed_amount == Decimal("0.00"):
            skipped += 1
            continue

        if card_positive_is_expense:
            if signed_amount > Decimal("0.00"):
                kind = "expense"
            else:
                kind = "income"
        else:
            kind = "income" if signed_amount > Decimal("0.00") else "expense"

        abs_amount = abs(signed_amount).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        fitid = _get_cell(row, id_col)[:100]
        inst_hint = _parse_installment_cell(_get_cell(row, parc_col)) if parc_col is not None else None

        items.append(
            {
                "tx_date": tx_date.isoformat(),
                "due_day": tx_date.day,
                "amount": abs_amount,
                "kind": kind,
                "description": description,
                "fitid": fitid,
                "installment_hint": inst_hint,
                "flagged_for_review": False,
                "source_type": "csv",
                "profile": profile,
            }
        )

    if skipped:
        warnings.append(f"{skipped} linha(s) ignorada(s) (cabeçalho repetido, totalizador ou formato inválido).")
    return profile, items, warnings
