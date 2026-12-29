from __future__ import annotations

import io
import re
import unicodedata
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

try:
    import pypdf  # type: ignore[import-not-found]

    PYPDF_AVAILABLE = True
except ImportError:
    pypdf = None
    PYPDF_AVAILABLE = False

_PDF_LINE_RE = re.compile(
    r"^\s*(?P<date>\d{2}/\d{2}(?:/\d{2,4})?)\s+"
    r"(?P<desc>.+?)\s+"
    r"(?P<sign_pre>-)?\s*(?:R\$\s*)?"
    r"(?P<amount>\d{1,3}(?:\.\d{3})*,\d{2}|\d+,\d{2})"
    r"\s*(?P<sign_post>[-CD])?\s*$",
    re.IGNORECASE,
)

_SKIP_KEYWORDS = (
    "saldo anterior",
    "saldo final",
    "saldo atual",
    "saldo disponivel",
    "total da fatura",
    "total desta fatura",
    "total dos lancamentos",
    "subtotal",
    "pagamento minimo",
    "limite total",
    "limite disponivel",
    "vencimento",
    "resumo da fatura",
    "fatura anterior",
)


def _norm(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).lower().strip()


def _parse_pdf_date(raw: str, fallback_year: int) -> date | None:
    parts = raw.split("/")
    if len(parts) < 2:
        return None
    day, mon = int(parts[0]), int(parts[1])
    if len(parts) == 3:
        year = int(parts[2])
        if year < 100:
            year += 2000
    else:
        year = fallback_year
    try:
        return date(year, mon, day)
    except ValueError:
        return None


def _parse_brl_decimal(raw: str) -> Decimal | None:
    cleaned = raw.replace(".", "").replace(",", ".").strip()
    try:
        val = Decimal(cleaned)
    except InvalidOperation:
        return None
    if not val.is_finite() or val <= Decimal("0"):
        return None
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def parse_pdf(
    raw_bytes: bytes,
    *,
    fallback_month: str | None = None,
    assume_card: bool = False,
) -> tuple[list[dict[str, Any]], list[str]]:
    if not PYPDF_AVAILABLE or pypdf is None:
        return [], [
            "Suporte a PDF assistido indisponível neste ambiente (pacote pypdf não instalado). "
            "Exporte sua fatura/extrato como OFX ou CSV para importar."
        ]

    if not raw_bytes:
        return [], ["Arquivo PDF vazio."]

    fallback_year = (
        int(fallback_month.split("-")[0])
        if (fallback_month and "-" in fallback_month)
        else date.today().year
    )

    warnings: list[str] = [
        "Importação assistida de PDF: os layouts bancários variam bastante. "
        "Todos os itens abaixo foram marcados para revisão manual antes de salvar."
    ]

    try:
        reader = pypdf.PdfReader(io.BytesIO(raw_bytes))
    except Exception as exc:
        return [], [f"Não foi possível abrir o PDF: {exc}"]

    if reader.is_encrypted:
        try:
            reader.decrypt("")
        except Exception:
            return [], ["PDF protegido por senha. Remova a senha ou exporte em OFX/CSV."]
        if reader.is_encrypted:
            return [], ["PDF protegido por senha. Remova a senha ou exporte em OFX/CSV."]

    items: list[dict[str, Any]] = []
    for page in reader.pages:
        try:
            page_text = page.extract_text() or ""
        except Exception:
            continue
        for raw_line in page_text.splitlines():
            line = re.sub(r"\s+", " ", raw_line).strip()
            if len(line) < 10:
                continue
            m = _PDF_LINE_RE.match(line)
            if not m:
                continue
            desc = re.sub(r"\s+", " ", m.group("desc")).strip()[:160]
            norm_desc = _norm(desc)
            if not desc or any(k in norm_desc for k in _SKIP_KEYWORDS):
                continue

            tx_date = _parse_pdf_date(m.group("date"), fallback_year)
            amount = _parse_brl_decimal(m.group("amount"))
            if tx_date is None or amount is None:
                continue

            sign_pre = (m.group("sign_pre") or "").strip()
            sign_post = (m.group("sign_post") or "").strip().upper()
            is_negative = sign_pre == "-" or sign_post in ("-", "D")
            is_credit = sign_post == "C"

            if assume_card:
                kind = "income" if (is_negative or is_credit) else "expense"
            else:
                kind = "income" if is_credit else ("expense" if is_negative else "expense")

            items.append(
                {
                    "tx_date": tx_date.isoformat(),
                    "due_day": tx_date.day,
                    "amount": amount,
                    "kind": kind,
                    "description": desc,
                    "fitid": "",
                    "installment_hint": None,
                    "flagged_for_review": True,
                    "source_type": "pdf",
                }
            )

    if not items:
        warnings.append(
            "Nenhuma linha no padrão DD/MM + descrição + valor BRL foi reconhecida neste PDF. "
            "Prefira exportar como OFX ou CSV."
        )
    return items, warnings
