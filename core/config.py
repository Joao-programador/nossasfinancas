from __future__ import annotations

import hashlib
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"
TEMPLATES_DIR = BASE_DIR / "templates"


def resolve_db_path() -> Path:
    env_path = os.environ.get("FINANCAS_DB_PATH", "").strip()
    if env_path:
        return Path(env_path).expanduser().resolve()
    return (BASE_DIR / "financas.db").resolve()


DB_PATH: Path = resolve_db_path()


def resolve_attachments_dir() -> Path:
    env_dir = os.environ.get("FINANCAS_ATTACHMENTS_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    return (DB_PATH.parent / "attachments").resolve()


ATTACHMENTS_DIR: Path = resolve_attachments_dir()
ALLOW_LAN: bool = os.environ.get("FINANCAS_ALLOW_LAN", "").strip().lower() in ("1", "true", "yes")


def get_db_filename() -> str:
    return Path(DB_PATH).name


def is_onedrive_path(path: Path | None = None) -> bool:
    target = str(path if path is not None else DB_PATH).lower()
    return "onedrive" in target


def compute_asset_version() -> str:
    hasher = hashlib.sha256()
    candidates = [
        STATIC_DIR / "app.css",
        STATIC_DIR / "app.js",
        STATIC_DIR / "vida.css",
        STATIC_DIR / "vendor" / "fonts.css",
        STATIC_DIR / "manifest.webmanifest",
        STATIC_DIR / "sw.js",
    ]
    vendor_dir = STATIC_DIR / "vendor"
    if vendor_dir.exists():
        candidates.extend(sorted(vendor_dir.glob("*.js")))
    icons_dir = STATIC_DIR / "icons"
    if icons_dir.exists():
        candidates.extend(sorted(icons_dir.glob("*.png")))
    for fpath in candidates:
        if fpath.exists() and fpath.is_file():
            hasher.update(fpath.read_bytes())
    return hasher.hexdigest()[:10]


ASSET_VERSION: str = compute_asset_version()

DEFAULT_INCOME_CATEGORIES = [
    "Salário",
    "Freelance",
    "Benefício",
    "Investimentos",
    "Extra",
]

DEFAULT_EXPENSE_CATEGORIES = [
    "Moradia",
    "Mercado",
    "Contas fixas",
    "Transporte",
    "Lazer e encontros",
    "Saúde",
    "Assinaturas",
    "Outros",
]

MONTH_NAMES = [
    "",
    "Janeiro",
    "Fevereiro",
    "Março",
    "Abril",
    "Maio",
    "Junho",
    "Julho",
    "Agosto",
    "Setembro",
    "Outubro",
    "Novembro",
    "Dezembro",
]

MONTH_NAMES_SHORT = [
    "",
    "Jan",
    "Fev",
    "Mar",
    "Abr",
    "Mai",
    "Jun",
    "Jul",
    "Ago",
    "Set",
    "Out",
    "Nov",
    "Dez",
]

WEEKDAYS_SHORT = ["Dom", "Seg", "Ter", "Qua", "Qui", "Sex", "Sáb"]

WEEKDAYS_FULL = [
    "Segunda",
    "Terça",
    "Quarta",
    "Quinta",
    "Sexta",
    "Sábado",
    "Domingo",
]

LATEST_SCHEMA_VERSION = 6
BACKUP_KEEP_COUNT = 5
