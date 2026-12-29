from __future__ import annotations

import logging
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from core.config import resolve_db_path


def reset_pin(auto_yes: bool = False) -> int:
    db_path = resolve_db_path()
    secret_path = db_path.parent / ".session_secret"

    if not db_path.exists():
        print(f"Banco de dados não encontrado em: {db_path}")
        print("Se você usa um caminho customizado, defina FINANCAS_DB_PATH antes de rodar este script.")
        return 1

    print(f"Banco alvo: {db_path}")
    if not auto_yes:
        reply = input("Deseja remover o PIN de bloqueio local? [s/N]: ").strip().lower()
        if reply not in ("s", "sim", "y", "yes"):
            print("Operação cancelada.")
            return 0

    import sqlite3

    conn = sqlite3.connect(db_path, timeout=5.0)
    try:
        has_table = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='settings'"
        ).fetchone()
        if not has_table:
            print("Tabela 'settings' não encontrada neste banco.")
            return 1
        cols = {r[1] for r in conn.execute("PRAGMA table_info(settings)").fetchall()}
        sets: list[str] = []
        if "pin_hash" in cols:
            sets.append("pin_hash = ''")
        if "pin_salt" in cols:
            sets.append("pin_salt = ''")
        if "pin_timeout_min" in cols:
            sets.append("pin_timeout_min = 0")
        if not sets:
            print("Colunas de PIN não existem neste esquema de banco.")
            return 0
        if "updated_at" in cols:
            sets.append("updated_at = CURRENT_TIMESTAMP")
        conn.execute(f"UPDATE settings SET {', '.join(sets)} WHERE id = 1")
        conn.commit()
    finally:
        conn.close()

    print("PIN local removido com sucesso.")

    if secret_path.exists():
        remove_secret = auto_yes
        if not auto_yes:
            reply_sec = input(f"Remover também {secret_path.name} (invalida sessões antigas)? [s/N]: ").strip().lower()
            remove_secret = reply_sec in ("s", "sim", "y", "yes")
        if remove_secret:
            try:
                secret_path.unlink()
                print(f"Arquivo removido: {secret_path}")
            except OSError as exc:
                logging.warning("Não foi possível remover %s: %s", secret_path, exc)
    return 0


def main() -> int:
    auto_yes = "--yes" in sys.argv or "-y" in sys.argv
    return reset_pin(auto_yes=auto_yes)


if __name__ == "__main__":
    raise SystemExit(main())
