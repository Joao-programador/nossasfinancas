from __future__ import annotations

import calendar
import re
import unicodedata
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from core.config import MONTH_NAMES, MONTH_NAMES_SHORT

MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
STRICT_NUM_RE = re.compile(r"^\d+(\.\d+)?$")
BR_THOUSANDS_ONLY_RE = re.compile(r"^[1-9]\d{0,2}(\.\d{3})+$")
COMMA_MULTI_THOUSANDS_RE = re.compile(r"^[1-9]\d{0,2}(,\d{3}){2,}$")
MAX_AMOUNT = Decimal("99999999.00")


def money_decimal(value: float | int | str | Decimal | None) -> Decimal:
    if value is None:
        return Decimal("0.00")
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return Decimal("0.00")
    if not d.is_finite():
        return Decimal("0.00")
    return d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def round_money(value: float | int | str | Decimal | None) -> float:
    return float(money_decimal(value))


def parse_brl_amount(raw: str, *, allow_zero: bool = False) -> Decimal | None:
    if raw is None:
        return None
    cleaned = raw.strip().replace("R$", "").replace("r$", "").replace(" ", "").replace("\u00a0", "")
    if not cleaned:
        return None
    if any(ch in cleaned for ch in ("e", "E", "_", "+", "-")):
        return None

    has_comma = "," in cleaned
    has_dot = "." in cleaned

    if has_comma and has_dot:
        # O separador que aparece por ultimo e o decimal (suporta pt-BR 1.500,50 e en-US 1,500.50)
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif has_comma:
        if COMMA_MULTI_THOUSANDS_RE.match(cleaned):
            cleaned = cleaned.replace(",", "")
        elif cleaned.count(",") == 1:
            cleaned = cleaned.replace(",", ".")
        else:
            return None
    elif has_dot:
        if BR_THOUSANDS_ONLY_RE.match(cleaned):
            cleaned = cleaned.replace(".", "")
        elif cleaned.count(".") > 1:
            return None

    if not STRICT_NUM_RE.match(cleaned):
        return None

    try:
        val = Decimal(cleaned)
    except InvalidOperation:
        return None

    if not val.is_finite():
        return None
    if allow_zero:
        if val < 0:
            return None
    else:
        if val <= 0:
            return None
    if val > MAX_AMOUNT:
        return None
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def parse_amount(raw: str) -> float | None:
    dec = parse_brl_amount(raw, allow_zero=False)
    return float(dec) if dec is not None else None


def parse_amount_allow_zero(raw: str) -> float | None:
    dec = parse_brl_amount(raw, allow_zero=True)
    return float(dec) if dec is not None else None


def parse_pct(raw: str) -> float | None:
    if raw is None:
        return None
    cleaned = raw.strip().replace("%", "").replace(" ", "").replace("\u00a0", "").replace(",", ".")
    if not cleaned:
        return 0.0
    if any(ch in cleaned for ch in ("e", "E", "_", "+", "-")):
        return None
    if not STRICT_NUM_RE.match(cleaned):
        return None
    try:
        val = Decimal(cleaned)
    except InvalidOperation:
        return None
    if not val.is_finite() or val < 0 or val > 100:
        return None
    return float(val.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def format_brl(value: float | Decimal, show_sign: bool = False) -> str:
    val = float(value)
    sign = ""
    if val < -0.004:
        sign = "-"
    elif show_sign and val > 0.004:
        sign = "+"
    abs_val = abs(val)
    formatted = f"{abs_val:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{sign}R$ {formatted}"


def format_brl_compact(value: float | Decimal) -> str:
    val = float(value)
    abs_val = abs(val)
    sign = "-" if val < -0.004 else ""
    if abs_val >= 10000:
        short = f"{abs_val / 1000:.1f}".replace(".", ",")
        if short.endswith(",0"):
            short = short[:-2]
        return f"{sign}R$ {short}k"
    if abs_val == int(abs_val):
        num = f"{int(abs_val):,}".replace(",", ".")
        return f"{sign}R$ {num}"
    num = f"{abs_val:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{sign}R$ {num}"


def format_pct(value: float) -> str:
    text = f"{float(value):.1f}".replace(".", ",")
    if text.endswith(",0"):
        text = text[:-2]
    return f"{text}%"


def fmt_pct_input(value: float) -> str:
    if value <= 0:
        return ""
    text = f"{float(value):.1f}".replace(".", ",")
    if text.endswith(",0"):
        text = text[:-2]
    return text


def amount_to_input(value: float | Decimal | None) -> str:
    if value is None:
        return ""
    return f"{float(value):.2f}".replace(".", ",")


def slugify_ascii(text: str) -> str:
    norm = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", norm.lower()).strip("-")
    return slug or "cat"


def normalize_search_text(text: str | None) -> str:
    if not text:
        return ""
    decomposed = unicodedata.normalize("NFKD", text)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return stripped.lower().strip()


def escape_like(term: str) -> str:
    if not term:
        return ""
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def format_hours_of_life(amount: float | Decimal, settings: dict) -> str:
    amt = money_decimal(amount)
    if amt <= Decimal("0.00") or not settings:
        return ""
    try:
        p1_h = Decimal(str(settings.get("p1_weekly_hours") or 0))
        p2_h = Decimal(str(settings.get("p2_weekly_hours") or 0))
    except (InvalidOperation, ValueError):
        return ""
    weekly_hours = p1_h + p2_h
    if weekly_hours <= Decimal("0"):
        return ""
    if settings.get("total_income"):
        monthly_income = money_decimal(settings.get("total_income"))
    elif settings.get("monthly_income"):
        monthly_income = money_decimal(settings.get("monthly_income"))
    else:
        p1_inc = money_decimal(
            settings.get("p1_monthly_income")
            or settings.get("p1_income")
            or 0
        )
        p2_inc = money_decimal(
            settings.get("p2_monthly_income")
            or settings.get("p2_income")
            or 0
        )
        monthly_income = p1_inc + p2_inc
    if monthly_income <= Decimal("0.00"):
        return ""
    monthly_hours = weekly_hours * (Decimal("52") / Decimal("12"))
    if monthly_hours <= Decimal("0"):
        return ""
    hourly_rate = monthly_income / monthly_hours
    if hourly_rate <= Decimal("0"):
        return ""
    hours = (amt / hourly_rate).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    if hours < Decimal("0.1"):
        return "< 0,1h"
    if hours >= Decimal("10"):
        rounded = hours.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        return f"~{int(rounded)}h"
    text = f"{hours:.1f}".replace(".", ",")
    if text.endswith(",0"):
        text = text[:-2]
    return f"~{text}h"


def current_month_str() -> str:
    today = date.today()
    return f"{today.year:04d}-{today.month:02d}"


def valid_month(raw: str | None) -> str:
    if raw and MONTH_RE.match(raw):
        return raw
    return current_month_str()


def shift_month(month: str, delta: int) -> str:
    year, mon = map(int, month.split("-"))
    total = year * 12 + (mon - 1) + delta
    new_year, new_mon_idx = divmod(total, 12)
    return f"{new_year:04d}-{new_mon_idx + 1:02d}"


def month_diff(start_month: str, end_month: str) -> int:
    sy, sm = map(int, start_month.split("-"))
    ey, em = map(int, end_month.split("-"))
    return (ey - sy) * 12 + (em - sm)


def month_label(month: str) -> str:
    year, mon = map(int, month.split("-"))
    return f"{MONTH_NAMES[mon]} {year}"


def month_label_short(month: str) -> str:
    year, mon = map(int, month.split("-"))
    return f"{MONTH_NAMES_SHORT[mon]}/{str(year)[2:]}"


def effective_day(due_day: int, month: str) -> int:
    year, mon = map(int, month.split("-"))
    last_day = calendar.monthrange(year, mon)[1]
    return min(due_day, last_day)


def owner_label(owner: str, settings: dict) -> str:
    if owner == "p1":
        return settings["partner1_name"]
    if owner == "p2":
        return settings["partner2_name"]
    return "Casal"
