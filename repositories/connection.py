from __future__ import annotations

import logging
import sqlite3
import unicodedata
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Iterator

from core import config

logger = logging.getLogger("nossas_financas.db")


def normalize_search_text(value: object) -> str:
    if value is None:
        return ""
    text = unicodedata.normalize("NFKD", str(value))
    cleaned = "".join(ch for ch in text if not unicodedata.combining(ch))
    return cleaned.lower().strip()


def get_db_path() -> Path:
    return Path(config.DB_PATH)


def get_conn() -> sqlite3.Connection:
    db_path = get_db_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    conn.execute("PRAGMA synchronous = NORMAL;")
    conn.execute("PRAGMA temp_store = MEMORY;")
    conn.execute("PRAGMA cache_size = -8000;")
    # Fora do OneDrive, WAL melhora concorrencia; dentro do OneDrive mantemos DELETE
    if not config.is_onedrive_path(db_path):
        conn.execute("PRAGMA journal_mode = WAL;")
    conn.create_function("norm_text", 1, normalize_search_text)
    return conn


@contextmanager
def db_session() -> Iterator[sqlite3.Connection]:
    conn = get_conn()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def create_backup_snapshot(label: str = "auto") -> Path | None:
    db_path = get_db_path()
    if not db_path.exists() or db_path.stat().st_size == 0:
        return None
    backup_dir = db_path.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    safe_label = "".join(ch for ch in label if ch.isalnum() or ch in ("-", "_")) or "auto"
    dest = backup_dir / f"financas-{safe_label}-{stamp}.db"
    src_conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)
    dst_conn = sqlite3.connect(dest)
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()

    snapshots = sorted(backup_dir.glob("financas-*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
    for old_file in snapshots[config.BACKUP_KEEP_COUNT :]:
        try:
            old_file.unlink()
        except OSError:
            logger.warning("Não foi possível remover backup antigo: %s", old_file)
    return dest
