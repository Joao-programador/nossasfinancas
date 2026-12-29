from __future__ import annotations

import sqlite3
from datetime import date
from decimal import Decimal
from typing import Any

from repositories.categories import ensure_category
from repositories.connection import db_session, normalize_search_text
from services.formatting import money_decimal


def _to_float_or_none(value: float | int | str | Decimal | None) -> float | None:
    if value is None or value == "":
        return None
    dec = money_decimal(value)
    if dec <= Decimal("0.00"):
        return None
    return float(dec)


# =====================================================================
# MERCADO & HISTORICO DE PRECOS
# =====================================================================

def list_grocery_items(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT
            g.id,
            g.name,
            g.aisle,
            g.quantity_label,
            g.estimated_price,
            g.in_cart,
            g.added_by,
            g.notes,
            g.created_at,
            h.last_price,
            h.store_name AS last_store_name,
            h.recorded_date AS last_recorded_date
        FROM grocery_items g
        LEFT JOIN grocery_price_history h
            ON h.item_name_norm = norm_text(g.name)
        ORDER BY g.in_cart ASC, g.aisle COLLATE NOCASE ASC, g.name COLLATE NOCASE ASC, g.id ASC
        """
    ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        item["in_cart"] = bool(item["in_cart"])
        item["estimated_price"] = (
            float(money_decimal(item["estimated_price"]))
            if item.get("estimated_price") is not None
            else None
        )
        item["last_price"] = (
            float(money_decimal(item["last_price"]))
            if item.get("last_price") is not None
            else None
        )
        out.append(item)
    return out


def get_grocery_item(conn: sqlite3.Connection, item_id: int) -> dict[str, Any] | None:
    row = conn.execute(
        """
        SELECT
            g.*,
            h.last_price,
            h.store_name AS last_store_name,
            h.recorded_date AS last_recorded_date
        FROM grocery_items g
        LEFT JOIN grocery_price_history h
            ON h.item_name_norm = norm_text(g.name)
        WHERE g.id = ?
        """,
        (item_id,),
    ).fetchone()
    if not row:
        return None
    item = dict(row)
    item["in_cart"] = bool(item["in_cart"])
    return item


def get_active_grocery_name_norms(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute("SELECT name FROM grocery_items").fetchall()
    return {normalize_search_text(r["name"]) for r in rows if r["name"]}


def create_grocery_item(
    *,
    name: str,
    aisle: str,
    quantity_label: str = "1 un",
    estimated_price: float | Decimal | None = None,
    added_by: str = "couple",
    notes: str = "",
) -> int:
    clean_name = name.strip()[:80]
    clean_aisle = aisle.strip()[:40] or "Outros"
    clean_qty = quantity_label.strip()[:30] or "1 un"
    clean_added_by = added_by if added_by in ("p1", "p2", "couple") else "couple"
    clean_price = _to_float_or_none(estimated_price)
    clean_notes = notes.strip()[:200]
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO grocery_items (name, aisle, quantity_label, estimated_price, in_cart, added_by, notes)
            VALUES (?, ?, ?, ?, 0, ?, ?)
            """,
            (clean_name, clean_aisle, clean_qty, clean_price, clean_added_by, clean_notes),
        )
        return int(cur.lastrowid)


def update_grocery_item(
    item_id: int,
    *,
    name: str,
    aisle: str,
    quantity_label: str = "1 un",
    estimated_price: float | Decimal | None = None,
    added_by: str = "couple",
    notes: str = "",
) -> bool:
    clean_name = name.strip()[:80]
    clean_aisle = aisle.strip()[:40] or "Outros"
    clean_qty = quantity_label.strip()[:30] or "1 un"
    clean_added_by = added_by if added_by in ("p1", "p2", "couple") else "couple"
    clean_price = _to_float_or_none(estimated_price)
    clean_notes = notes.strip()[:200]
    with db_session() as conn:
        cur = conn.execute(
            """
            UPDATE grocery_items
            SET name = ?, aisle = ?, quantity_label = ?, estimated_price = ?, added_by = ?, notes = ?
            WHERE id = ?
            """,
            (clean_name, clean_aisle, clean_qty, clean_price, clean_added_by, clean_notes, item_id),
        )
        return cur.rowcount > 0


def toggle_grocery_in_cart(item_id: int) -> bool | None:
    with db_session() as conn:
        row = conn.execute("SELECT in_cart FROM grocery_items WHERE id = ?", (item_id,)).fetchone()
        if not row:
            return None
        new_state = 0 if row["in_cart"] else 1
        conn.execute("UPDATE grocery_items SET in_cart = ? WHERE id = ?", (new_state, item_id))
        return bool(new_state)


def update_grocery_price(item_id: int, price: float | Decimal | None) -> bool:
    clean_price = _to_float_or_none(price)
    with db_session() as conn:
        cur = conn.execute(
            "UPDATE grocery_items SET estimated_price = ? WHERE id = ?",
            (clean_price, item_id),
        )
        return cur.rowcount > 0


def delete_grocery_item(item_id: int) -> bool:
    with db_session() as conn:
        cur = conn.execute("DELETE FROM grocery_items WHERE id = ?", (item_id,))
        return cur.rowcount > 0


def upsert_price_history(
    conn: sqlite3.Connection,
    display_name: str,
    price: Decimal,
    store_name: str,
    recorded_date: str,
) -> None:
    norm = normalize_search_text(display_name)
    if not norm or price <= Decimal("0.00"):
        return
    conn.execute(
        """
        INSERT INTO grocery_price_history (item_name_norm, display_name, last_price, store_name, recorded_date)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(item_name_norm) DO UPDATE SET
            display_name = excluded.display_name,
            last_price = excluded.last_price,
            store_name = CASE WHEN excluded.store_name != '' THEN excluded.store_name ELSE grocery_price_history.store_name END,
            recorded_date = excluded.recorded_date
        """,
        (norm, display_name.strip()[:80], float(money_decimal(price)), store_name.strip()[:60], recorded_date),
    )


def checkout_cart_transaction(
    *,
    store_name: str = "",
    paid_by: str | None = "couple",
    payment_method: str = "normal",
    card_name: str = "",
    purchase_date: str | None = None,
    start_month: str,
    due_day: int,
    category: str = "Mercado",
    total_override: Decimal | None = None,
    item_prices: dict[int, Decimal] | None = None,
) -> dict[str, Any]:
    clean_store = store_name.strip()[:60]
    clean_paid_by = paid_by if paid_by in ("p1", "p2", "couple") else None
    clean_payment = "card" if payment_method == "card" else "normal"
    clean_card = card_name.strip()[:40] if clean_payment == "card" else ""
    clean_purchase_date = (purchase_date or "").strip() or date.today().isoformat()
    clean_cat = category.strip()[:40] or "Mercado"
    prices_map = item_prices or {}

    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT g.id, g.name, g.estimated_price, h.last_price
            FROM grocery_items g
            LEFT JOIN grocery_price_history h
                ON h.item_name_norm = norm_text(g.name)
            WHERE g.in_cart = 1
            ORDER BY g.id ASC
            """
        ).fetchall()
        if not rows:
            raise ValueError("Nenhum item no carrinho para fechar a compra.")

        computed_sum = Decimal("0.00")
        history_updates: list[tuple[str, Decimal]] = []
        item_names: list[str] = []

        for r in rows:
            gid = int(r["id"])
            gname = str(r["name"])
            item_names.append(gname)

            eff_price = Decimal("0.00")
            if gid in prices_map and prices_map[gid] > Decimal("0.00"):
                eff_price = money_decimal(prices_map[gid])
            elif r["estimated_price"] is not None:
                eff_price = money_decimal(r["estimated_price"])
            elif r["last_price"] is not None:
                eff_price = money_decimal(r["last_price"])

            if eff_price > Decimal("0.00"):
                computed_sum += eff_price
                history_updates.append((gname, eff_price))

        if total_override is not None and total_override > Decimal("0.00"):
            final_total = money_decimal(total_override)
        else:
            final_total = money_decimal(computed_sum)

        if final_total <= Decimal("0.00"):
            raise ValueError("Informe o valor total da compra ou o preço de pelo menos um item.")

        cat_id = ensure_category(conn, clean_cat)
        title = f"Mercado - {clean_store}" if clean_store else "Mercado"
        title = title[:60]
        count = len(rows)
        preview = ", ".join(item_names[:6])
        if count > 6:
            preview += f" (+{count - 6})"
        notes = f"Checkout de {count} item(ns): {preview}"[:200]

        cur = conn.execute(
            """
            INSERT INTO entries (
                kind, title, category, category_id, owner, amount, due_day,
                is_recurring, start_month, end_month, notes,
                payment_method, card_name, installment_total, default_paid_by,
                split_override_p1_pct, purchase_date
            )
            VALUES ('expense', ?, ?, ?, 'couple', ?, ?, 0, ?, NULL, ?, ?, ?, NULL, ?, NULL, ?)
            """,
            (
                title,
                clean_cat,
                cat_id,
                float(final_total),
                max(1, min(31, int(due_day))),
                start_month,
                notes,
                clean_payment,
                clean_card,
                clean_paid_by,
                clean_purchase_date,
            ),
        )
        entry_id = int(cur.lastrowid)

        conn.execute(
            """
            INSERT INTO entry_months (entry_id, month, is_done, is_skipped, paid_by)
            VALUES (?, ?, 1, 0, ?)
            ON CONFLICT(entry_id, month) DO UPDATE
            SET is_done = 1, is_skipped = 0, paid_by = COALESCE(excluded.paid_by, entry_months.paid_by)
            """,
            (entry_id, start_month, clean_paid_by),
        )

        for gname, gprice in history_updates:
            upsert_price_history(conn, gname, gprice, clean_store, clean_purchase_date)

        conn.execute("DELETE FROM grocery_items WHERE in_cart = 1")

        return {
            "entry_id": entry_id,
            "title": title,
            "total_amount": final_total,
            "count": count,
        }


# =====================================================================
# PRECISAMOS COMPRAR (shopping_items)
# =====================================================================

def list_shopping_items(
    conn: sqlite3.Connection,
    *,
    group_kind: str = "",
    owner: str = "",
    urgency: str = "",
    include_closed: bool = False,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []

    if not include_closed:
        clauses.append("status = 'pending'")
    if group_kind.strip():
        clauses.append("LOWER(group_kind) = LOWER(?)")
        params.append(group_kind.strip())
    if owner in ("p1", "p2", "couple"):
        clauses.append("owner = ?")
        params.append(owner)
    if urgency in ("now", "soon", "whenever", "cooling"):
        clauses.append("urgency = ?")
        params.append(urgency)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = conn.execute(
        f"""
        SELECT *
        FROM shopping_items
        {where_sql}
        ORDER BY
            CASE status WHEN 'pending' THEN 0 WHEN 'bought' THEN 1 ELSE 2 END,
            CASE urgency WHEN 'now' THEN 0 WHEN 'cooling' THEN 1 WHEN 'soon' THEN 2 ELSE 3 END,
            id DESC
        """,
        params,
    ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        item["estimated_price"] = (
            float(money_decimal(item["estimated_price"]))
            if item.get("estimated_price") is not None
            else None
        )
        out.append(item)
    return out


def list_shopping_groups_in_use(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute(
        "SELECT DISTINCT group_kind FROM shopping_items WHERE group_kind != '' ORDER BY group_kind COLLATE NOCASE"
    ).fetchall()
    return [str(r["group_kind"]) for r in rows]


def count_shopping_by_urgency(conn: sqlite3.Connection) -> dict[str, int]:
    rows = conn.execute(
        "SELECT urgency, COUNT(*) AS cnt FROM shopping_items WHERE status = 'pending' GROUP BY urgency"
    ).fetchall()
    counts = {"now": 0, "soon": 0, "whenever": 0, "cooling": 0, "all": 0}
    total = 0
    for r in rows:
        u = str(r["urgency"])
        c = int(r["cnt"])
        if u in counts:
            counts[u] = c
        total += c
    counts["all"] = total
    return counts


def get_shopping_item(conn: sqlite3.Connection, item_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM shopping_items WHERE id = ?", (item_id,)).fetchone()
    return dict(row) if row else None


def create_shopping_item(
    *,
    title: str,
    group_kind: str,
    owner: str = "couple",
    urgency: str = "soon",
    estimated_price: float | Decimal | None = None,
    size_or_spec: str = "",
    store_or_ref: str = "",
    wait_until_date: str | None = None,
    notes: str = "",
) -> int:
    clean_title = title.strip()[:80]
    clean_group = group_kind.strip()[:40] or "Outros"
    clean_owner = owner if owner in ("p1", "p2", "couple") else "couple"
    clean_urgency = urgency if urgency in ("now", "soon", "whenever", "cooling") else "soon"
    clean_price = _to_float_or_none(estimated_price)
    clean_wait = (wait_until_date or "").strip() or None
    if clean_urgency != "cooling":
        clean_wait = None
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO shopping_items (
                title, group_kind, owner, urgency, estimated_price,
                size_or_spec, store_or_ref, wait_until_date, status, notes
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)
            """,
            (
                clean_title,
                clean_group,
                clean_owner,
                clean_urgency,
                clean_price,
                size_or_spec.strip()[:80],
                store_or_ref.strip()[:120],
                clean_wait,
                notes.strip()[:300],
            ),
        )
        return int(cur.lastrowid)


def update_shopping_item(
    item_id: int,
    *,
    title: str,
    group_kind: str,
    owner: str = "couple",
    urgency: str = "soon",
    estimated_price: float | Decimal | None = None,
    size_or_spec: str = "",
    store_or_ref: str = "",
    wait_until_date: str | None = None,
    notes: str = "",
) -> bool:
    clean_title = title.strip()[:80]
    clean_group = group_kind.strip()[:40] or "Outros"
    clean_owner = owner if owner in ("p1", "p2", "couple") else "couple"
    clean_urgency = urgency if urgency in ("now", "soon", "whenever", "cooling") else "soon"
    clean_price = _to_float_or_none(estimated_price)
    clean_wait = (wait_until_date or "").strip() or None
    if clean_urgency != "cooling":
        clean_wait = None
    with db_session() as conn:
        cur = conn.execute(
            """
            UPDATE shopping_items
            SET title = ?, group_kind = ?, owner = ?, urgency = ?, estimated_price = ?,
                size_or_spec = ?, store_or_ref = ?, wait_until_date = ?, notes = ?
            WHERE id = ?
            """,
            (
                clean_title,
                clean_group,
                clean_owner,
                clean_urgency,
                clean_price,
                size_or_spec.strip()[:80],
                store_or_ref.strip()[:120],
                clean_wait,
                notes.strip()[:300],
                item_id,
            ),
        )
        return cur.rowcount > 0


def set_shopping_item_status(item_id: int, status: str) -> bool:
    if status not in ("pending", "bought", "abandoned"):
        return False
    with db_session() as conn:
        if status == "bought":
            cur = conn.execute(
                "UPDATE shopping_items SET status = 'bought', bought_at = CURRENT_TIMESTAMP WHERE id = ?",
                (item_id,),
            )
        else:
            cur = conn.execute(
                "UPDATE shopping_items SET status = ?, bought_at = NULL WHERE id = ?",
                (status, item_id),
            )
        return cur.rowcount > 0


def delete_shopping_item(item_id: int) -> bool:
    with db_session() as conn:
        cur = conn.execute("DELETE FROM shopping_items WHERE id = ?", (item_id,))
        return cur.rowcount > 0


# =====================================================================
# DESPENSA (pantry_items)
# =====================================================================

def list_pantry_items(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT *
        FROM pantry_items
        ORDER BY
            CASE stock_level WHEN 'out' THEN 0 WHEN 'low' THEN 1 ELSE 2 END,
            aisle COLLATE NOCASE ASC,
            name COLLATE NOCASE ASC
        """
    ).fetchall()
    return [dict(r) for r in rows]


def create_pantry_item(
    *,
    name: str,
    aisle: str,
    stock_level: str = "ok",
    min_note: str = "",
) -> int:
    clean_name = name.strip()[:80]
    clean_aisle = aisle.strip()[:40] or "Mercearia"
    clean_level = stock_level if stock_level in ("ok", "low", "out") else "ok"
    clean_note = min_note.strip()[:120]
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO pantry_items (name, aisle, stock_level, min_note, updated_at)
            VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
            """,
            (clean_name, clean_aisle, clean_level, clean_note),
        )
        return int(cur.lastrowid)


def update_pantry_item(
    item_id: int,
    *,
    name: str,
    aisle: str,
    stock_level: str = "ok",
    min_note: str = "",
) -> bool:
    clean_name = name.strip()[:80]
    clean_aisle = aisle.strip()[:40] or "Mercearia"
    clean_level = stock_level if stock_level in ("ok", "low", "out") else "ok"
    clean_note = min_note.strip()[:120]
    with db_session() as conn:
        cur = conn.execute(
            """
            UPDATE pantry_items
            SET name = ?, aisle = ?, stock_level = ?, min_note = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (clean_name, clean_aisle, clean_level, clean_note, item_id),
        )
        return cur.rowcount > 0


def set_pantry_stock_level(item_id: int, stock_level: str) -> bool:
    if stock_level not in ("ok", "low", "out"):
        return False
    with db_session() as conn:
        cur = conn.execute(
            "UPDATE pantry_items SET stock_level = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (stock_level, item_id),
        )
        return cur.rowcount > 0


def delete_pantry_item(item_id: int) -> bool:
    with db_session() as conn:
        cur = conn.execute("DELETE FROM pantry_items WHERE id = ?", (item_id,))
        return cur.rowcount > 0


def send_pantry_to_grocery(item_id: int) -> tuple[str, str]:
    """Retorna (status_code, nome) onde status_code in ('added', 'duplicate', 'missing')."""
    with db_session() as conn:
        p = conn.execute(
            "SELECT name, aisle, min_note FROM pantry_items WHERE id = ?",
            (item_id,),
        ).fetchone()
        if not p:
            return "missing", ""
        name = str(p["name"]).strip()
        target_norm = normalize_search_text(name)
        existing = conn.execute("SELECT name FROM grocery_items").fetchall()
        for row in existing:
            if normalize_search_text(row["name"]) == target_norm:
                return "duplicate", name
        note = f"Da despensa ({p['min_note']})" if p["min_note"] else "Reposição da despensa"
        conn.execute(
            """
            INSERT INTO grocery_items (name, aisle, quantity_label, estimated_price, in_cart, added_by, notes)
            VALUES (?, ?, '1 un', NULL, 0, 'couple', ?)
            """,
            (name[:80], str(p["aisle"] or "Mercearia")[:40], note[:200]),
        )
        return "added", name


# =====================================================================
# MEDIDAS (home_measurements)
# =====================================================================

def list_measurements(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT *
        FROM home_measurements
        ORDER BY
            CASE scope WHEN 'home' THEN 0 WHEN 'p1' THEN 1 ELSE 2 END,
            sort_order ASC,
            label COLLATE NOCASE ASC,
            id ASC
        """
    ).fetchall()
    return [dict(r) for r in rows]


def create_measurement(
    *,
    scope: str,
    label: str,
    value_text: str,
    notes: str = "",
) -> int:
    clean_scope = scope if scope in ("home", "p1", "p2") else "home"
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO home_measurements (scope, label, value_text, notes, sort_order)
            VALUES (?, ?, ?, ?, 0)
            """,
            (clean_scope, label.strip()[:60], value_text.strip()[:80], notes.strip()[:200]),
        )
        return int(cur.lastrowid)


def update_measurement(
    item_id: int,
    *,
    scope: str,
    label: str,
    value_text: str,
    notes: str = "",
) -> bool:
    clean_scope = scope if scope in ("home", "p1", "p2") else "home"
    with db_session() as conn:
        cur = conn.execute(
            """
            UPDATE home_measurements
            SET scope = ?, label = ?, value_text = ?, notes = ?
            WHERE id = ?
            """,
            (clean_scope, label.strip()[:60], value_text.strip()[:80], notes.strip()[:200], item_id),
        )
        return cur.rowcount > 0


def delete_measurement(item_id: int) -> bool:
    with db_session() as conn:
        cur = conn.execute("DELETE FROM home_measurements WHERE id = ?", (item_id,))
        return cur.rowcount > 0


# =====================================================================
# CONTAGENS PARA SUB-ABAS
# =====================================================================

def get_compras_tab_counts(conn: sqlite3.Connection) -> dict[str, int]:
    g_cnt = int(conn.execute("SELECT COUNT(*) FROM grocery_items").fetchone()[0])
    s_cnt = int(conn.execute("SELECT COUNT(*) FROM shopping_items WHERE status = 'pending'").fetchone()[0])
    p_cnt = int(conn.execute("SELECT COUNT(*) FROM pantry_items WHERE stock_level IN ('low', 'out')").fetchone()[0])
    return {"mercado": g_cnt, "precisamos": s_cnt, "despensa": p_cnt}
