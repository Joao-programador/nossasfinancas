from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from core.config import LATEST_SCHEMA_VERSION
from repositories.connection import create_backup_snapshot, db_session


BACKUP_TABLES = (
    "settings",
    "month_settings",
    "macro_categories",
    "categories",
    "entries",
    "entry_months",
    "goals",
    "goal_months",
    "notes_plan",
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
