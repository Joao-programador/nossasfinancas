from __future__ import annotations

import sqlite3
from decimal import Decimal
from typing import Any

from repositories.connection import db_session
from services.formatting import money_decimal

VALID_TAG_COLORS = ("green", "rose", "red", "amber")
VALID_KINDS = ("income", "expense")
VALID_OWNERS = ("p1", "p2", "couple")


def _clean_tag_name(raw: str) -> str:
    text = (raw or "").strip().lstrip("#").strip()
    return text[:32]


def list_tags(conn: sqlite3.Connection | None = None) -> list[dict[str, Any]]:
    def _run(c: sqlite3.Connection) -> list[dict[str, Any]]:
        rows = c.execute("SELECT * FROM tags ORDER BY name COLLATE NOCASE ASC").fetchall()
        return [dict(r) for r in rows]

    if conn is not None:
        return _run(conn)
    with db_session() as c:
        return _run(c)


def get_tag(conn: sqlite3.Connection, tag_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM tags WHERE id = ?", (int(tag_id),)).fetchone()
    return dict(row) if row else None


def create_tag(name: str, color_key: str = "rose") -> int:
    clean_name = _clean_tag_name(name)
    if not clean_name:
        raise ValueError("Nome da tag é obrigatório.")
    clean_color = color_key if color_key in VALID_TAG_COLORS else "rose"
    with db_session() as conn:
        existing = conn.execute(
            "SELECT id FROM tags WHERE LOWER(name) = LOWER(?)",
            (clean_name,),
        ).fetchone()
        if existing:
            conn.execute(
                "UPDATE tags SET color_key = ? WHERE id = ?",
                (clean_color, int(existing["id"])),
            )
            return int(existing["id"])
        cur = conn.execute(
            "INSERT INTO tags (name, color_key) VALUES (?, ?)",
            (clean_name, clean_color),
        )
        return int(cur.lastrowid)


def update_tag(tag_id: int, name: str, color_key: str = "rose") -> bool:
    clean_name = _clean_tag_name(name)
    if not clean_name:
        return False
    clean_color = color_key if color_key in VALID_TAG_COLORS else "rose"
    with db_session() as conn:
        cur = conn.execute(
            "UPDATE tags SET name = ?, color_key = ? WHERE id = ?",
            (clean_name, clean_color, int(tag_id)),
        )
        return cur.rowcount > 0


def delete_tag(tag_id: int) -> bool:
    with db_session() as conn:
        cur = conn.execute("DELETE FROM tags WHERE id = ?", (int(tag_id),))
        return cur.rowcount > 0


def _normalize_tag_names(tag_names: list[str] | tuple[str, ...] | str) -> list[str]:
    if isinstance(tag_names, str):
        raw_parts = tag_names.replace(";", ",").split(",")
    else:
        raw_parts = list(tag_names)
    seen: set[str] = set()
    cleaned: list[str] = []
    for part in raw_parts:
        name = _clean_tag_name(str(part))
        if not name:
            continue
        key = name.lower()
        if key not in seen:
            seen.add(key)
            cleaned.append(name)
    return cleaned


def set_entry_tags(entry_id: int, tag_names: list[str] | tuple[str, ...] | str) -> list[dict[str, Any]]:
    names = _normalize_tag_names(tag_names)
    with db_session() as conn:
        exists = conn.execute("SELECT 1 FROM entries WHERE id = ?", (int(entry_id),)).fetchone()
        if not exists:
            return []
        conn.execute("DELETE FROM entry_tags WHERE entry_id = ?", (int(entry_id),))
        out: list[dict[str, Any]] = []
        for name in names:
            row = conn.execute(
                "SELECT id, name, color_key FROM tags WHERE LOWER(name) = LOWER(?)",
                (name,),
            ).fetchone()
            if row:
                tag_id = int(row["id"])
                out.append(dict(row))
            else:
                cur = conn.execute(
                    "INSERT INTO tags (name, color_key) VALUES (?, 'rose')",
                    (name,),
                )
                tag_id = int(cur.lastrowid)
                out.append({"id": tag_id, "name": name, "color_key": "rose"})
            conn.execute(
                "INSERT OR IGNORE INTO entry_tags (entry_id, tag_id) VALUES (?, ?)",
                (int(entry_id), tag_id),
            )
        return out


def fetch_tags_for_entry(entry_id: int, conn: sqlite3.Connection | None = None) -> list[dict[str, Any]]:
    def _run(c: sqlite3.Connection) -> list[dict[str, Any]]:
        rows = c.execute(
            """
            SELECT t.id, t.name, t.color_key
            FROM tags t
            INNER JOIN entry_tags et ON et.tag_id = t.id
            WHERE et.entry_id = ?
            ORDER BY t.name COLLATE NOCASE ASC
            """,
            (int(entry_id),),
        ).fetchall()
        return [dict(r) for r in rows]

    if conn is not None:
        return _run(conn)
    with db_session() as c:
        return _run(c)


def fetch_tag_totals(conn: sqlite3.Connection | None = None) -> list[dict[str, Any]]:
    def _run(c: sqlite3.Connection) -> list[dict[str, Any]]:
        tags = c.execute("SELECT id, name, color_key FROM tags ORDER BY name COLLATE NOCASE ASC").fetchall()
        rows = c.execute(
            """
            SELECT et.tag_id, e.kind, e.amount
            FROM entry_tags et
            INNER JOIN entries e ON e.id = et.entry_id
            """
        ).fetchall()
        agg: dict[int, dict[str, Any]] = {
            int(t["id"]): {
                "id": int(t["id"]),
                "name": str(t["name"]),
                "color_key": str(t["color_key"]),
                "entry_count": 0,
                "income_total": Decimal("0.00"),
                "expense_total": Decimal("0.00"),
            }
            for t in tags
        }
        for r in rows:
            tid = int(r["tag_id"])
            if tid not in agg:
                continue
            agg[tid]["entry_count"] += 1
            amt = money_decimal(r["amount"])
            if r["kind"] == "income":
                agg[tid]["income_total"] += amt
            else:
                agg[tid]["expense_total"] += amt

        out: list[dict[str, Any]] = []
        for item in agg.values():
            inc = item["income_total"]
            exp = item["expense_total"]
            out.append(
                {
                    "id": item["id"],
                    "name": item["name"],
                    "color_key": item["color_key"],
                    "entry_count": item["entry_count"],
                    "income_total": float(inc),
                    "expense_total": float(exp),
                    "total_amount": float(exp if exp > Decimal("0.00") else inc),
                }
            )
        return out

    if conn is not None:
        return _run(conn)
    with db_session() as c:
        return _run(c)


# ---------------------------------------------------------------------------
# Entry Templates (modelos rapidos)
# ---------------------------------------------------------------------------


def list_entry_templates(conn: sqlite3.Connection | None = None) -> list[dict[str, Any]]:
    def _run(c: sqlite3.Connection) -> list[dict[str, Any]]:
        rows = c.execute(
            "SELECT * FROM entry_templates ORDER BY sort_order ASC, label COLLATE NOCASE ASC"
        ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            if item.get("default_amount") is not None:
                item["default_amount"] = float(money_decimal(item["default_amount"]))
            out.append(item)
        return out

    if conn is not None:
        return _run(conn)
    with db_session() as c:
        return _run(c)


def get_entry_template(template_id: int, conn: sqlite3.Connection | None = None) -> dict[str, Any] | None:
    def _run(c: sqlite3.Connection) -> dict[str, Any] | None:
        row = c.execute("SELECT * FROM entry_templates WHERE id = ?", (int(template_id),)).fetchone()
        if not row:
            return None
        item = dict(row)
        if item.get("default_amount") is not None:
            item["default_amount"] = float(money_decimal(item["default_amount"]))
        return item

    if conn is not None:
        return _run(conn)
    with db_session() as c:
        return _run(c)


def create_entry_template(
    *,
    label: str,
    kind: str = "expense",
    title: str,
    category: str = "Outros",
    owner: str = "couple",
    default_amount: float | Decimal | None = None,
    payment_method: str = "normal",
    card_name: str = "",
    default_paid_by: str | None = None,
    sort_order: int = 0,
) -> int:
    clean_label = (label or "").strip()[:48]
    if not clean_label:
        raise ValueError("Rótulo do modelo é obrigatório.")
    clean_kind = kind if kind in VALID_KINDS else "expense"
    clean_title = (title or clean_label).strip()[:60]
    clean_category = (category or ("Extra" if clean_kind == "income" else "Outros")).strip()[:40]
    clean_owner = owner if owner in VALID_OWNERS else "couple"
    clean_amount = float(money_decimal(default_amount)) if default_amount is not None else None
    clean_payment = "card" if (payment_method == "card" and clean_kind == "expense") else "normal"
    clean_card = (card_name or "").strip()[:40] if clean_payment == "card" else ""
    clean_paid_by = default_paid_by if default_paid_by in VALID_OWNERS else None
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO entry_templates (
                label, kind, title, category, owner, default_amount,
                payment_method, card_name, default_paid_by, sort_order
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                clean_label,
                clean_kind,
                clean_title,
                clean_category,
                clean_owner,
                clean_amount,
                clean_payment,
                clean_card,
                clean_paid_by,
                int(sort_order),
            ),
        )
        return int(cur.lastrowid)


def delete_entry_template(template_id: int) -> bool:
    with db_session() as conn:
        cur = conn.execute("DELETE FROM entry_templates WHERE id = ?", (int(template_id),))
        return cur.rowcount > 0
