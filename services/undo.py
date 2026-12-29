from __future__ import annotations

import json
import sqlite3
from typing import Any

from repositories.connection import db_session
from repositories.undo import fetch_latest_undo, fetch_undo, push_undo


def _bool_to_int(val: Any) -> int:
    return 1 if val else 0


def _table_columns(conn: sqlite3.Connection, table_name: str) -> list[str]:
    return [str(r["name"]) for r in conn.execute(f"PRAGMA table_info({table_name})").fetchall()]


def _insert_or_replace_dict(conn: sqlite3.Connection, table_name: str, row_data: dict[str, Any]) -> None:
    cols = _table_columns(conn, table_name)
    present_cols = [c for c in cols if c in row_data]
    if not present_cols:
        return
    placeholders = ", ".join(["?"] * len(present_cols))
    col_sql = ", ".join(present_cols)
    values = [row_data[c] for c in present_cols]
    conn.execute(
        f"INSERT OR REPLACE INTO {table_name} ({col_sql}) VALUES ({placeholders})",
        values,
    )


def record_entry_delete_undo(entry_row: dict[str, Any], entry_months_rows: list[dict[str, Any]]) -> int:
    entry_copy = dict(entry_row)
    if "is_recurring" in entry_copy:
        entry_copy["is_recurring"] = _bool_to_int(entry_copy["is_recurring"])
    em_list = []
    for r in entry_months_rows:
        item = dict(r)
        if "is_done" in item:
            item["is_done"] = _bool_to_int(item["is_done"])
        if "is_skipped" in item:
            item["is_skipped"] = _bool_to_int(item["is_skipped"])
        em_list.append(item)
    title = str(entry_copy.get("title") or "lançamento").strip()
    return push_undo(
        f"Exclusão de {title}",
        "restore_entry",
        {"entry": entry_copy, "entry_months": em_list},
    )


def record_entry_toggle_undo(
    entry_id: int,
    month: str,
    prev_is_done: int,
    prev_paid_by: str | None,
) -> int:
    return push_undo(
        "Alteração de status de pagamento",
        "revert_entry_toggle",
        {
            "entry_id": int(entry_id),
            "month": str(month),
            "prev_is_done": _bool_to_int(prev_is_done),
            "prev_paid_by": prev_paid_by if prev_paid_by in ("p1", "p2", "couple") else None,
        },
    )


def record_note_delete_undo(note_row: dict[str, Any]) -> int:
    note_copy = dict(note_row)
    if "is_done" in note_copy:
        note_copy["is_done"] = _bool_to_int(note_copy["is_done"])
    return push_undo(
        "Exclusão de anotação",
        "restore_note",
        {"note": note_copy},
    )


def record_goal_delete_undo(goal_row: dict[str, Any], goal_months_rows: list[dict[str, Any]]) -> int:
    goal_copy = dict(goal_row)
    if "is_emergency_fund" in goal_copy:
        goal_copy["is_emergency_fund"] = _bool_to_int(goal_copy["is_emergency_fund"])
    gm_list = []
    for r in goal_months_rows:
        item = dict(r)
        if "is_contributed" in item:
            item["is_contributed"] = _bool_to_int(item["is_contributed"])
        gm_list.append(item)
    title = str(goal_copy.get("title") or "objetivo").strip()
    return push_undo(
        f"Exclusão de {title}",
        "restore_goal",
        {"goal": goal_copy, "goal_months": gm_list},
    )


def record_settlement_delete_undo(settlement_row: dict[str, Any]) -> int:
    return push_undo(
        "Exclusão de acerto",
        "restore_settlement",
        {"settlement": dict(settlement_row)},
    )


def execute_undo(undo_id: int | None = None) -> tuple[bool, str, str]:
    record = fetch_latest_undo() if undo_id is None else fetch_undo(undo_id)
    if not record or record.get("is_undone"):
        return False, "Não há ações para desfazer.", ""

    rec_id = int(record["id"])
    action_type = str(record.get("action_type") or "")
    payload = record.get("inverse_payload") or {}

    with db_session() as conn:
        row = conn.execute(
            "SELECT is_undone FROM undo_history WHERE id = ?",
            (rec_id,),
        ).fetchone()
        if not row or row["is_undone"]:
            return False, "Essa ação já foi desfeita.", action_type

        ok = False
        message = "Não foi possível desfazer esta ação."

        if action_type == "restore_entry":
            entry_data = payload.get("entry")
            if isinstance(entry_data, dict) and entry_data.get("id") is not None:
                safe_entry = dict(entry_data)
                cat_id = safe_entry.get("category_id")
                if cat_id is not None:
                    cat_exists = conn.execute(
                        "SELECT 1 FROM categories WHERE id = ?",
                        (int(cat_id),),
                    ).fetchone()
                    if not cat_exists:
                        safe_entry["category_id"] = None
                _insert_or_replace_dict(conn, "entries", safe_entry)
                for em in payload.get("entry_months") or []:
                    if isinstance(em, dict) and em.get("entry_id") is not None and em.get("month"):
                        _insert_or_replace_dict(conn, "entry_months", em)
                title = str(safe_entry.get("title") or "Lançamento").strip()
                ok = True
                message = f"Restaurado: {title}."
            else:
                message = "Dados do lançamento ausentes para restauração."

        elif action_type == "revert_entry_toggle":
            entry_id = payload.get("entry_id")
            month = payload.get("month")
            if entry_id is not None and month:
                exists = conn.execute(
                    "SELECT 1 FROM entries WHERE id = ?",
                    (int(entry_id),),
                ).fetchone()
                if exists:
                    prev_done = _bool_to_int(payload.get("prev_is_done"))
                    prev_pb = payload.get("prev_paid_by")
                    clean_pb = prev_pb if prev_pb in ("p1", "p2", "couple") else None
                    conn.execute(
                        """
                        INSERT INTO entry_months (entry_id, month, is_done, is_skipped, paid_by)
                        VALUES (?, ?, ?, 0, ?)
                        ON CONFLICT(entry_id, month) DO UPDATE
                        SET is_done = excluded.is_done,
                            paid_by = excluded.paid_by
                        """,
                        (int(entry_id), str(month), prev_done, clean_pb),
                    )
                    ok = True
                    message = "Status do lançamento revertido."
                else:
                    message = "Lançamento original não existe mais."
            else:
                message = "Dados insuficientes para reverter o status."

        elif action_type == "restore_note":
            note_data = payload.get("note")
            if isinstance(note_data, dict) and note_data.get("id") is not None:
                _insert_or_replace_dict(conn, "notes_plan", note_data)
                ok = True
                message = "Anotação restaurada."
            else:
                message = "Dados da anotação ausentes."

        elif action_type == "restore_goal":
            goal_data = payload.get("goal")
            if isinstance(goal_data, dict) and goal_data.get("id") is not None:
                _insert_or_replace_dict(conn, "goals", goal_data)
                for gm in payload.get("goal_months") or []:
                    if isinstance(gm, dict) and gm.get("goal_id") is not None and gm.get("month"):
                        _insert_or_replace_dict(conn, "goal_months", gm)
                title = str(goal_data.get("title") or "Objetivo").strip()
                ok = True
                message = f"Objetivo restaurado: {title}."
            else:
                message = "Dados do objetivo ausentes."

        elif action_type == "restore_settlement":
            settlement_data = payload.get("settlement")
            if isinstance(settlement_data, dict) and settlement_data.get("id") is not None:
                _insert_or_replace_dict(conn, "settlements", settlement_data)
                ok = True
                message = "Acerto restaurado."
            else:
                message = "Dados do acerto ausentes."

        else:
            message = "Tipo de ação não suportado para desfazer."

        conn.execute(
            "UPDATE undo_history SET is_undone = 1 WHERE id = ?",
            (rec_id,),
        )
        return ok, message, action_type


def make_toast_header(
    message: str,
    undo_id: int | None = None,
    level: str = "ok",
    close_modal: bool = False,
) -> str:
    clean_level = level if level in ("ok", "info", "warn", "error") else "ok"
    payload: dict[str, Any] = {
        "showToast": {
            "message": str(message or ""),
            "undo_id": int(undo_id) if undo_id is not None else None,
            "level": clean_level,
        }
    }
    if close_modal:
        payload["closeModal"] = True
    return json.dumps(payload, ensure_ascii=True)
