from __future__ import annotations

import sqlite3
from decimal import Decimal
from typing import Any

from repositories.categories import ensure_category
from repositories.connection import db_session
from services.formatting import money_decimal, shift_month

_CHUNK_SIZE = 450


def fetch_import_batches(conn: sqlite3.Connection, limit: int = 50) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT
            b.id,
            b.source_type,
            b.filename,
            b.target_label,
            b.item_count,
            b.created_at,
            COUNT(e.id) AS active_entries_count
        FROM import_batches b
        LEFT JOIN entries e ON e.import_batch_id = b.id
        GROUP BY b.id
        ORDER BY b.id DESC
        LIMIT ?
        """,
        (int(limit),),
    ).fetchall()
    return [dict(r) for r in rows]


def fetch_import_rules(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT
            r.id,
            r.pattern,
            r.match_type,
            r.category,
            r.owner,
            r.payment_method,
            r.card_id,
            r.default_paid_by,
            r.priority,
            r.hits_count,
            r.created_at,
            cc.name AS card_name
        FROM import_rules r
        LEFT JOIN credit_cards cc ON cc.id = r.card_id
        ORDER BY r.priority DESC, r.hits_count DESC, r.id DESC
        """
    ).fetchall()
    return [dict(r) for r in rows]


def fetch_import_rule(conn: sqlite3.Connection, rule_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM import_rules WHERE id = ?", (int(rule_id),)).fetchone()
    return dict(row) if row else None


def create_import_rule(
    *,
    pattern: str,
    match_type: str,
    category: str,
    owner: str,
    payment_method: str = "normal",
    card_id: int | None = None,
    default_paid_by: str | None = None,
    priority: int = 10,
) -> int:
    clean_pat = pattern.strip()[:100]
    clean_match = match_type if match_type in ("contains", "startswith", "regex") else "contains"
    clean_cat = category.strip()[:60] or "Outros"
    clean_owner = owner if owner in ("p1", "p2", "couple") else "couple"
    clean_pm = payment_method if payment_method in ("normal", "card") else "normal"
    clean_paid = default_paid_by if default_paid_by in ("p1", "p2", "couple") else None
    clean_prio = max(0, min(999, int(priority)))

    with db_session() as conn:
        if card_id is not None:
            card_row = conn.execute("SELECT id FROM credit_cards WHERE id = ?", (int(card_id),)).fetchone()
            if not card_row:
                card_id = None
        cur = conn.execute(
            """
            INSERT INTO import_rules (
                pattern, match_type, category, owner, payment_method,
                card_id, default_paid_by, priority, hits_count
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)
            """,
            (clean_pat, clean_match, clean_cat, clean_owner, clean_pm, card_id, clean_paid, clean_prio),
        )
        return int(cur.lastrowid)


def update_import_rule(
    rule_id: int,
    *,
    pattern: str,
    match_type: str,
    category: str,
    owner: str,
    payment_method: str = "normal",
    card_id: int | None = None,
    default_paid_by: str | None = None,
    priority: int = 10,
) -> bool:
    clean_pat = pattern.strip()[:100]
    clean_match = match_type if match_type in ("contains", "startswith", "regex") else "contains"
    clean_cat = category.strip()[:60] or "Outros"
    clean_owner = owner if owner in ("p1", "p2", "couple") else "couple"
    clean_pm = payment_method if payment_method in ("normal", "card") else "normal"
    clean_paid = default_paid_by if default_paid_by in ("p1", "p2", "couple") else None
    clean_prio = max(0, min(999, int(priority)))

    with db_session() as conn:
        if card_id is not None:
            card_row = conn.execute("SELECT id FROM credit_cards WHERE id = ?", (int(card_id),)).fetchone()
            if not card_row:
                card_id = None
        cur = conn.execute(
            """
            UPDATE import_rules
            SET pattern = ?, match_type = ?, category = ?, owner = ?,
                payment_method = ?, card_id = ?, default_paid_by = ?, priority = ?
            WHERE id = ?
            """,
            (clean_pat, clean_match, clean_cat, clean_owner, clean_pm, card_id, clean_paid, clean_prio, int(rule_id)),
        )
        return cur.rowcount > 0


def delete_import_rule(rule_id: int) -> bool:
    with db_session() as conn:
        cur = conn.execute("DELETE FROM import_rules WHERE id = ?", (int(rule_id),))
        return cur.rowcount > 0


def fetch_credit_cards_simple(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT id, name, owner, closing_day, due_day
        FROM credit_cards
        WHERE is_active = 1
        ORDER BY name COLLATE NOCASE
        """
    ).fetchall()
    return [dict(r) for r in rows]


def fetch_accounts_simple(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT id, name, account_type, owner
        FROM accounts
        WHERE is_archived = 0
        ORDER BY name COLLATE NOCASE
        """
    ).fetchall()
    return [dict(r) for r in rows]


def fetch_past_entries_for_matching(conn: sqlite3.Connection, limit: int = 400) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT title, category, owner, payment_method, card_id, default_paid_by
        FROM entries
        ORDER BY id DESC
        LIMIT ?
        """,
        (int(limit),),
    ).fetchall()
    return [dict(r) for r in rows]


def check_existing_hashes(conn: sqlite3.Connection, hashes: list[str]) -> set[str]:
    clean = [h.strip() for h in hashes if h and h.strip()]
    if not clean:
        return set()
    found: set[str] = set()
    for start in range(0, len(clean), _CHUNK_SIZE):
        chunk = clean[start : start + _CHUNK_SIZE]
        placeholders = ", ".join(["?"] * len(chunk))
        rows = conn.execute(
            f"SELECT import_hash FROM entries WHERE import_hash IN ({placeholders})",
            chunk,
        ).fetchall()
        for r in rows:
            if r["import_hash"]:
                found.add(str(r["import_hash"]))
    return found


def commit_import_batch(
    batch_meta: dict[str, Any],
    items: list[dict[str, Any]],
    new_rules: list[dict[str, Any]] | None = None,
) -> dict[str, int]:
    source_type = str(batch_meta.get("source_type") or "csv").lower()
    if source_type not in ("ofx", "csv", "pdf"):
        source_type = "csv"
    filename = str(batch_meta.get("filename") or "arquivo").strip()[:160]
    target_label = str(batch_meta.get("target_label") or "").strip()[:120]

    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO import_batches (source_type, filename, target_label, item_count)
            VALUES (?, ?, ?, 0)
            """,
            (source_type, filename, target_label),
        )
        batch_id = int(cur.lastrowid)

        candidate_hashes = [str(it.get("import_hash") or "").strip() for it in items if it.get("import_hash")]
        existing_hashes = check_existing_hashes(conn, candidate_hashes)
        seen_in_batch: set[str] = set()

        card_map = {
            int(r["id"]): str(r["name"])
            for r in conn.execute("SELECT id, name FROM credit_cards").fetchall()
        }
        valid_accounts = {
            int(r["id"])
            for r in conn.execute("SELECT id FROM accounts").fetchall()
        }

        inserted_count = 0
        skipped_count = 0
        rule_hits: dict[int, int] = {}

        for it in items:
            imp_hash = str(it.get("import_hash") or "").strip() or None
            if imp_hash and (imp_hash in existing_hashes or imp_hash in seen_in_batch):
                skipped_count += 1
                continue

            amt = money_decimal(it.get("amount"))
            if amt <= Decimal("0.00"):
                skipped_count += 1
                continue

            kind = str(it.get("kind") or "expense")
            if kind not in ("income", "expense"):
                kind = "expense"
            title = str(it.get("title") or "").strip()[:160] or "Lançamento importado"
            category = str(it.get("category") or "Outros").strip()[:60] or "Outros"
            owner = str(it.get("owner") or "couple")
            if owner not in ("p1", "p2", "couple"):
                owner = "couple"
            due_day = max(1, min(31, int(it.get("due_day") or 1)))
            start_month = str(it.get("start_month") or "").strip()
            if not start_month:
                tx_date = str(it.get("tx_date") or "").strip()
                start_month = tx_date[:7] if len(tx_date) >= 7 else ""

            inst_raw = it.get("installment_total")
            inst_total = int(inst_raw) if (inst_raw and int(inst_raw) >= 2) else None
            if inst_total and inst_total > 48:
                inst_total = 48
            is_recurring = 1 if inst_total else 0
            end_month = shift_month(start_month, inst_total - 1) if (inst_total and start_month) else None

            payment_method = str(it.get("payment_method") or "normal")
            if payment_method not in ("normal", "card"):
                payment_method = "normal"

            card_id_raw = it.get("card_id")
            card_id = int(card_id_raw) if (card_id_raw not in (None, "", 0, "0")) else None
            if card_id is not None and card_id not in card_map:
                card_id = None
            card_name = card_map.get(card_id, "") if card_id is not None else str(it.get("card_name") or "").strip()
            if card_id is not None:
                payment_method = "card"

            account_id_raw = it.get("account_id")
            account_id = int(account_id_raw) if (account_id_raw not in (None, "", 0, "0")) else None
            if account_id is not None and account_id not in valid_accounts:
                account_id = None

            default_paid_by = it.get("default_paid_by")
            if default_paid_by not in ("p1", "p2", "couple"):
                default_paid_by = None

            purchase_date = str(it.get("purchase_date") or it.get("tx_date") or "").strip() or None
            notes = str(it.get("notes") or "").strip()[:300]

            cat_id = ensure_category(conn, category) if kind == "expense" else None

            try:
                conn.execute(
                    """
                    INSERT INTO entries (
                        kind, title, category, category_id, owner, amount, due_day,
                        is_recurring, start_month, end_month, notes,
                        payment_method, card_name, installment_total, default_paid_by,
                        purchase_date, card_id, account_id, import_hash, import_batch_id
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        kind,
                        title,
                        category,
                        cat_id,
                        owner,
                        float(amt),
                        due_day,
                        is_recurring,
                        start_month,
                        end_month,
                        notes,
                        payment_method,
                        card_name,
                        inst_total,
                        default_paid_by,
                        purchase_date,
                        card_id,
                        account_id,
                        imp_hash,
                        batch_id,
                    ),
                )
            except sqlite3.IntegrityError:
                skipped_count += 1
                continue

            inserted_count += 1
            if imp_hash:
                seen_in_batch.add(imp_hash)
                existing_hashes.add(imp_hash)

            matched_rule_id = it.get("matched_rule_id")
            if matched_rule_id not in (None, "", 0, "0"):
                rid = int(matched_rule_id)
                rule_hits[rid] = rule_hits.get(rid, 0) + 1

        for rid, hits in rule_hits.items():
            conn.execute(
                "UPDATE import_rules SET hits_count = hits_count + ? WHERE id = ?",
                (hits, rid),
            )

        rules_saved = 0
        if new_rules:
            existing_rule_keys = {
                (str(r["pattern"]).strip().lower(), str(r["match_type"]).strip().lower())
                for r in conn.execute("SELECT pattern, match_type FROM import_rules").fetchall()
            }
            for rule in new_rules:
                pat = str(rule.get("pattern") or "").strip()[:100]
                if not pat:
                    continue
                mtype = str(rule.get("match_type") or "contains").lower()
                if mtype not in ("contains", "startswith", "regex"):
                    mtype = "contains"
                key = (pat.lower(), mtype)
                if key in existing_rule_keys:
                    continue
                rcat = str(rule.get("category") or "Outros").strip()[:60] or "Outros"
                rowner = str(rule.get("owner") or "couple")
                if rowner not in ("p1", "p2", "couple"):
                    rowner = "couple"
                rpm = str(rule.get("payment_method") or "normal")
                if rpm not in ("normal", "card"):
                    rpm = "normal"
                rcard_raw = rule.get("card_id")
                rcard = int(rcard_raw) if (rcard_raw not in (None, "", 0, "0")) else None
                if rcard is not None and rcard not in card_map:
                    rcard = None
                rpaid = rule.get("default_paid_by")
                if rpaid not in ("p1", "p2", "couple"):
                    rpaid = None
                rprio = max(0, min(999, int(rule.get("priority") or 10)))

                conn.execute(
                    """
                    INSERT INTO import_rules (
                        pattern, match_type, category, owner, payment_method,
                        card_id, default_paid_by, priority, hits_count
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)
                    """,
                    (pat, mtype, rcat, rowner, rpm, rcard, rpaid, rprio),
                )
                existing_rule_keys.add(key)
                rules_saved += 1

        conn.execute(
            "UPDATE import_batches SET item_count = ? WHERE id = ?",
            (inserted_count, batch_id),
        )

        return {
            "batch_id": batch_id,
            "inserted_count": inserted_count,
            "skipped_count": skipped_count,
            "rules_saved": rules_saved,
        }


def rollback_import_batch(batch_id: int) -> dict[str, Any] | None:
    with db_session() as conn:
        batch = conn.execute(
            "SELECT id, filename, source_type, item_count FROM import_batches WHERE id = ?",
            (int(batch_id),),
        ).fetchone()
        if not batch:
            return None
        cur_entries = conn.execute(
            "DELETE FROM entries WHERE import_batch_id = ?",
            (int(batch_id),),
        )
        deleted_entries = int(cur_entries.rowcount)
        conn.execute("DELETE FROM import_batches WHERE id = ?", (int(batch_id),))
        return {
            "batch_id": int(batch_id),
            "deleted_entries": deleted_entries,
            "filename": str(batch["filename"]),
        }
