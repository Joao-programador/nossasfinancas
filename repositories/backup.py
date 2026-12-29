from __future__ import annotations

import io
import json
import logging
import secrets
import sqlite3
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from core import config
from core.config import LATEST_SCHEMA_VERSION
from repositories.categories import ensure_category
from repositories.connection import create_backup_snapshot, db_session

logger = logging.getLogger("nossas_financas.backup")

ENCRYPTED_BACKUP_MAGIC = b"NFBK1\n"
ENCRYPTED_SALT_LEN = 16
ENCRYPTED_NONCE_LEN = 12
ENCRYPTED_KDF_ITERATIONS = 200_000


BACKUP_TABLES = (
    "settings",
    "month_settings",
    "macro_categories",
    "categories",
    "credit_cards",
    "accounts",
    "import_batches",
    "entries",
    "entry_months",
    "goals",
    "goal_months",
    "notes_plan",
    "settlements",
    "month_closures",
    "undo_history",
    "dismissed_alerts",
    "entry_templates",
    "tags",
    "entry_tags",
    "card_statements",
    "seasonal_events",
    "import_rules",
    "transfers",
    "debts",
    "debt_amortizations",
    "investments",
    "investment_snapshots",
    "category_rollovers",
    "grocery_items",
    "grocery_price_history",
    "shopping_items",
    "pantry_items",
    "home_measurements",
    "house_tasks",
    "house_task_logs",
    "house_checklists",
    "service_providers",
    "house_repairs",
    "maintenance_plans",
    "home_assets",
    "home_vault",
    "date_ideas",
    "trips",
    "trip_days",
    "trip_packing",
    "recipes",
    "weekly_menu",
    "media_shelf",
    "agenda_events",
    "important_dates",
    "couple_reminders",
    "couple_agreements",
    "couple_milestones",
    "attachments",
)


def export_full_backup() -> dict[str, Any]:
    with db_session() as conn:
        tables: dict[str, list[dict[str, Any]]] = {}
        for table in BACKUP_TABLES:
            rows = conn.execute(f"SELECT * FROM {table}").fetchall()
            tables[table] = [dict(r) for r in rows]
    return {
        "app": "nossas-financas",
        "schema_version": LATEST_SCHEMA_VERSION,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "tables": tables,
    }


def _validate_backup_payload(payload: Any) -> tuple[dict[str, list[dict[str, Any]]] | None, str]:
    if not isinstance(payload, dict):
        return None, "O arquivo enviado não é um objeto JSON válido."
    if payload.get("app") != "nossas-financas":
        return None, "Este JSON não parece ser um backup do Nossas Finanças."
    schema_version = payload.get("schema_version")
    if schema_version is not None:
        if not isinstance(schema_version, int) or isinstance(schema_version, bool):
            return None, "Versão de esquema inválida no backup."
        if schema_version > LATEST_SCHEMA_VERSION:
            return (
                None,
                f"Backup da versão v{schema_version} é mais recente que a versão suportada (v{LATEST_SCHEMA_VERSION}).",
            )
    tables = payload.get("tables")
    if not isinstance(tables, dict):
        return None, "Estrutura de backup inválida (bloco 'tables' ausente)."
    for required in ("settings", "entries", "goals", "categories", "macro_categories"):
        if required not in tables or not isinstance(tables[required], list):
            return None, f"Tabela obrigatória '{required}' ausente ou inválida no backup."
    return tables, ""


def restore_full_backup(payload: Any) -> tuple[bool, str, dict[str, int]]:
    tables, err = _validate_backup_payload(payload)
    if err or tables is None:
        return False, err, {}

    create_backup_snapshot(label="pre-restore")

    counts: dict[str, int] = {}
    with db_session() as conn:
        # Limpa em ordem segura para chaves estrangeiras
        for table in reversed(BACKUP_TABLES):
            conn.execute(f"DELETE FROM {table}")

        has_seq = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'sqlite_sequence'"
        ).fetchone()
        if has_seq:
            conn.execute("DELETE FROM sqlite_sequence")

        for table in BACKUP_TABLES:
            rows = tables.get(table, [])
            if not isinstance(rows, list):
                raise ValueError(f"Tabela '{table}' deve ser uma lista.")
            valid_cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
            inserted = 0
            for raw_row in rows:
                if not isinstance(raw_row, dict):
                    raise ValueError(f"Registro inválido na tabela '{table}'.")
                filtered = {k: v for k, v in raw_row.items() if k in valid_cols}
                if not filtered:
                    continue
                cols = list(filtered.keys())
                placeholders = ", ".join("?" for _ in cols)
                col_sql = ", ".join(cols)
                conn.execute(
                    f"INSERT INTO {table} ({col_sql}) VALUES ({placeholders})",
                    [filtered[c] for c in cols],
                )
                inserted += 1
            counts[table] = inserted

        # Garante categorias e category_id para despesas (compatibilidade com backups v2)
        exp_rows = conn.execute(
            "SELECT id, category, category_id FROM entries WHERE kind = 'expense'"
        ).fetchall()
        for r in exp_rows:
            cat_name = str(r["category"] or "").strip()
            if not cat_name:
                continue
            cat_id = ensure_category(conn, cat_name)
            if r["category_id"] is None:
                conn.execute("UPDATE entries SET category_id = ? WHERE id = ?", (cat_id, int(r["id"])))

        # Garante linha unica em settings se backup vier sem ela
        conn.execute(
            """
            INSERT OR IGNORE INTO settings
                (id, partner1_name, partner2_name, split_mode, custom_p1_pct, goals_target_pct, free_notes)
            VALUES (1, 'Você', 'Namorada', 'proportional', 50.0, 0.0, '')
            """
        )

        fk_errors = conn.execute("PRAGMA foreign_key_check").fetchall()
        if fk_errors:
            raise ValueError("Backup contém referências inconsistentes entre tabelas.")

    return True, "Backup restaurado com sucesso.", counts


export_backup_payload = export_full_backup
restore_backup_payload = restore_full_backup


def quick_check_db() -> str:
    db_path = Path(config.DB_PATH)
    if not db_path.exists() or db_path.stat().st_size == 0:
        return "missing"
    conn: sqlite3.Connection | None = None
    try:
        uri = f"{db_path.resolve().as_uri()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=2.0)
        rows = conn.execute("PRAGMA quick_check").fetchall()
        msgs = [str(r[0]) for r in rows if r and r[0] is not None]
        if len(msgs) == 1 and msgs[0].strip().lower() == "ok":
            return "ok"
        return "; ".join(msgs) if msgs else "erro desconhecido"
    except (sqlite3.Error, OSError, ValueError) as exc:
        return f"erro: {exc}"
    finally:
        if conn is not None:
            conn.close()


def maybe_run_daily_auto_backup() -> Path | None:
    try:
        db_path = Path(config.DB_PATH)
        if not db_path.exists() or db_path.stat().st_size == 0:
            return None
        today = date.today().isoformat()
        with db_session() as conn:
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(settings)").fetchall()}
            if "last_auto_backup_date" not in cols:
                return None
            row = conn.execute("SELECT last_auto_backup_date FROM settings WHERE id = 1").fetchone()
            if not row:
                return None
            if str(row["last_auto_backup_date"] or "").strip() == today:
                return None
        dest = create_backup_snapshot(label="daily")
        if dest is not None:
            with db_session() as conn:
                conn.execute(
                    "UPDATE settings SET last_auto_backup_date = ?, updated_at = CURRENT_TIMESTAMP WHERE id = 1",
                    (today,),
                )
        return dest
    except Exception as exc:
        logger.warning("Backup automático diário não executado: %s", exc)
        return None


def _derive_backup_key(passphrase: str, salt: bytes) -> bytes:
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=ENCRYPTED_KDF_ITERATIONS,
    )
    return kdf.derive(passphrase.encode("utf-8"))


def export_encrypted_backup(passphrase: str) -> bytes:
    pwd = passphrase or ""
    if len(pwd) < 4:
        raise ValueError("A senha do backup cifrado deve ter pelo menos 4 caracteres.")
    payload = export_backup_payload()
    plaintext = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    salt = secrets.token_bytes(ENCRYPTED_SALT_LEN)
    nonce = secrets.token_bytes(ENCRYPTED_NONCE_LEN)
    key = _derive_backup_key(pwd, salt)
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, ENCRYPTED_BACKUP_MAGIC)
    return ENCRYPTED_BACKUP_MAGIC + salt + nonce + ciphertext


def restore_encrypted_backup(raw_bytes: bytes, passphrase: str) -> dict[str, Any]:
    min_len = len(ENCRYPTED_BACKUP_MAGIC) + ENCRYPTED_SALT_LEN + ENCRYPTED_NONCE_LEN + 16
    if not raw_bytes or not raw_bytes.startswith(ENCRYPTED_BACKUP_MAGIC) or len(raw_bytes) < min_len:
        raise ValueError("Arquivo de backup cifrado inválido ou corrompido.")
    if not passphrase:
        raise ValueError("Informe a senha para descriptografar o backup.")
    offset = len(ENCRYPTED_BACKUP_MAGIC)
    salt = raw_bytes[offset : offset + ENCRYPTED_SALT_LEN]
    offset += ENCRYPTED_SALT_LEN
    nonce = raw_bytes[offset : offset + ENCRYPTED_NONCE_LEN]
    offset += ENCRYPTED_NONCE_LEN
    ciphertext = raw_bytes[offset:]
    key = _derive_backup_key(passphrase, salt)
    try:
        plaintext = AESGCM(key).decrypt(nonce, ciphertext, ENCRYPTED_BACKUP_MAGIC)
    except InvalidTag as exc:
        raise ValueError("Senha incorreta ou arquivo cifrado corrompido.") from exc
    try:
        payload = json.loads(plaintext.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("Conteúdo descriptografado não é um JSON válido.") from exc
    ok, msg, counts = restore_backup_payload(payload)
    if not ok:
        raise ValueError(msg)
    return {"ok": True, "message": msg, "counts": counts}


def _safe_zip_relpath(base: Path, target: Path) -> str | None:
    try:
        if target.is_symlink():
            return None
        resolved = target.resolve()
        rel = resolved.relative_to(base)
    except (OSError, ValueError):
        return None
    posix = PurePosixPath(*rel.parts)
    if posix.is_absolute() or ".." in posix.parts or not posix.parts:
        return None
    return str(posix)


def export_backup_zip() -> bytes:
    buf = io.BytesIO()
    payload = export_backup_payload()
    json_bytes = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("backup.json", json_bytes)
        attach_dir = Path(config.ATTACHMENTS_DIR)
        if attach_dir.exists() and attach_dir.is_dir():
            base = attach_dir.resolve()
            for item in sorted(base.rglob("*")):
                if not item.is_file():
                    continue
                rel = _safe_zip_relpath(base, item)
                if not rel:
                    continue
                zf.write(item, arcname=f"attachments/{rel}")
    return buf.getvalue()
