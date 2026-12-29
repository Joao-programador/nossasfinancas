from __future__ import annotations

from pathlib import Path
from typing import Any

from services.importers.csv_profiles import parse_csv
from services.importers.ofx_parser import detect_ofx_label, parse_ofx
from services.importers.pdf_parser import PYPDF_AVAILABLE, parse_pdf
from services.importers.rule_engine import (
    calculate_installment_start_month,
    clean_pattern_suggestion,
    compute_import_hash,
    detect_installment,
    suggest_category_and_owner,
)


def parse_statement_file(
    raw_bytes: bytes,
    filename: str,
    *,
    fallback_month: str | None = None,
    assume_card: bool = False,
) -> tuple[str, str, list[dict[str, Any]], list[str]]:
    ext = Path(filename or "").suffix.lower()
    if ext == ".ofx":
        items, warnings = parse_ofx(raw_bytes)
        detected_label = detect_ofx_label(raw_bytes) or "OFX"
        return "ofx", detected_label, items, warnings
    if ext == ".csv":
        profile, items, warnings = parse_csv(raw_bytes, fallback_month=fallback_month)
        return "csv", profile, items, warnings
    if ext == ".pdf":
        items, warnings = parse_pdf(
            raw_bytes,
            fallback_month=fallback_month,
            assume_card=assume_card,
        )
        return "pdf", "pdf_assistido", items, warnings
    return "", "", [], [f"Formato não suportado: {ext or '(sem extensão)'}. Use .ofx, .csv ou .pdf."]


__all__ = [
    "PYPDF_AVAILABLE",
    "calculate_installment_start_month",
    "clean_pattern_suggestion",
    "compute_import_hash",
    "detect_installment",
    "detect_ofx_label",
    "parse_csv",
    "parse_ofx",
    "parse_pdf",
    "parse_statement_file",
    "suggest_category_and_owner",
]
