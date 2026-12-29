from __future__ import annotations

import sqlite3
from decimal import Decimal
from typing import Any

from repositories.connection import db_session
from services.formatting import money_decimal

VALID_ACCOUNT_TYPES = ("checking", "joint", "savings", "cash", "broker")
VALID_OWNERS = ("p1", "p2", "couple")
VALID_DEBT_SYSTEMS = ("price", "sac", "fixed")
VALID_AMORTIZATION_MODES = ("term", "installment")
VALID_ASSET_CLASSES = ("liquidity", "fixed_income", "stocks", "fiis", "pension", "other")


class WealthValidationError(ValueError):
    """Erro de validação de domínio para Patrimônio."""


def _to_float_money(val: float | int | str | Decimal | None) -> float:
    return float(money_decimal(val))


def _bool_int(val: bool | int | None) -> int:
    return 1 if val else 0


# ---------------------------------------------------------------------------
# Contas (accounts)
# ---------------------------------------------------------------------------


def fetch_accounts(conn: sqlite3.Connection, *, include_archived: bool = False) -> list[dict[str, Any]]:
    where_sql = "" if include_archived else "WHERE is_archived = 0"
    rows = conn.execute(
        f"""
        SELECT
            id, name, account_type, owner, initial_balance, initial_date,
            reconciled_balance, reconciled_date, is_liquid,
            include_in_net_worth, is_archived
        FROM accounts
        {where_sql}
        ORDER BY is_archived ASC, LOWER(name) ASC, id ASC
        """
    ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        item["is_liquid"] = bool(item["is_liquid"])
        item["include_in_net_worth"] = bool(item["include_in_net_worth"])
        item["is_archived"] = bool(item["is_archived"])
        out.append(item)
    return out


def fetch_account(conn: sqlite3.Connection, account_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM accounts WHERE id = ?", (int(account_id),)).fetchone()
    if not row:
        return None
    item = dict(row)
    item["is_liquid"] = bool(item["is_liquid"])
    item["include_in_net_worth"] = bool(item["include_in_net_worth"])
    item["is_archived"] = bool(item["is_archived"])
    return item


def create_account(
    *,
    name: str,
    account_type: str,
    owner: str,
    initial_balance: float | Decimal,
    initial_date: str,
    is_liquid: bool = True,
    include_in_net_worth: bool = True,
) -> int:
    clean_name = (name or "").strip()
    if not clean_name:
        raise WealthValidationError("Informe o nome da conta.")
    if account_type not in VALID_ACCOUNT_TYPES:
        raise WealthValidationError("Tipo de conta inválido.")
    if owner not in VALID_OWNERS:
        raise WealthValidationError("Responsável inválido.")
    clean_date = (initial_date or "").strip()[:10]
    if len(clean_date) != 10:
        raise WealthValidationError("Informe uma data inicial válida (AAAA-MM-DD).")

    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO accounts (
                name, account_type, owner, initial_balance, initial_date,
                is_liquid, include_in_net_worth, is_archived
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, 0)
            """,
            (
                clean_name[:60],
                account_type,
                owner,
                _to_float_money(initial_balance),
                clean_date,
                _bool_int(is_liquid),
                _bool_int(include_in_net_worth),
            ),
        )
        return int(cur.lastrowid)


def update_account(
    account_id: int,
    *,
    name: str,
    account_type: str,
    owner: str,
    initial_balance: float | Decimal,
    initial_date: str,
    is_liquid: bool = True,
    include_in_net_worth: bool = True,
    is_archived: bool = False,
) -> bool:
    clean_name = (name or "").strip()
    if not clean_name:
        raise WealthValidationError("Informe o nome da conta.")
    if account_type not in VALID_ACCOUNT_TYPES:
        raise WealthValidationError("Tipo de conta inválido.")
    if owner not in VALID_OWNERS:
        raise WealthValidationError("Responsável inválido.")
    clean_date = (initial_date or "").strip()[:10]
    if len(clean_date) != 10:
        raise WealthValidationError("Informe uma data inicial válida (AAAA-MM-DD).")

    with db_session() as conn:
        cur = conn.execute(
            """
            UPDATE accounts
            SET name = ?,
                account_type = ?,
                owner = ?,
                initial_balance = ?,
                initial_date = ?,
                is_liquid = ?,
                include_in_net_worth = ?,
                is_archived = ?
            WHERE id = ?
            """,
            (
                clean_name[:60],
                account_type,
                owner,
                _to_float_money(initial_balance),
                clean_date,
                _bool_int(is_liquid),
                _bool_int(include_in_net_worth),
                _bool_int(is_archived),
                int(account_id),
            ),
        )
        return cur.rowcount > 0


def reconcile_account(
    account_id: int,
    *,
    reconciled_balance: float | Decimal,
    reconciled_date: str,
) -> bool:
    clean_date = (reconciled_date or "").strip()[:10]
    if len(clean_date) != 10:
        raise WealthValidationError("Informe uma data de conciliação válida.")
    with db_session() as conn:
        cur = conn.execute(
            """
            UPDATE accounts
            SET reconciled_balance = ?,
                reconciled_date = ?
            WHERE id = ?
            """,
            (_to_float_money(reconciled_balance), clean_date, int(account_id)),
        )
        return cur.rowcount > 0


def delete_account(account_id: int) -> bool:
    with db_session() as conn:
        cur = conn.execute("DELETE FROM accounts WHERE id = ?", (int(account_id),))
        return cur.rowcount > 0


# ---------------------------------------------------------------------------
# Transferências (transfers)
# ---------------------------------------------------------------------------


def fetch_transfers(
    conn: sqlite3.Connection,
    *,
    month: str | None = None,
    limit: int = 80,
) -> list[dict[str, Any]]:
    params: list[Any] = []
    where_sql = ""
    if month:
        where_sql = "WHERE t.month = ?"
        params.append(month)
    params.append(int(limit))
    rows = conn.execute(
        f"""
        SELECT
            t.id,
            t.from_account_id,
            t.to_account_id,
            t.amount,
            t.transfer_date,
            t.month,
            t.note,
            t.related_settlement_id,
            t.related_goal_id,
            af.name AS from_account_name,
            at.name AS to_account_name
        FROM transfers t
        JOIN accounts af ON af.id = t.from_account_id
        JOIN accounts at ON at.id = t.to_account_id
        {where_sql}
        ORDER BY t.transfer_date DESC, t.id DESC
        LIMIT ?
        """,
        params,
    ).fetchall()
    return [dict(r) for r in rows]


def fetch_transfer(conn: sqlite3.Connection, transfer_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM transfers WHERE id = ?", (int(transfer_id),)).fetchone()
    return dict(row) if row else None


def fetch_transfers_totals_by_account(
    conn: sqlite3.Connection,
    *,
    as_of_month: str | None = None,
) -> tuple[dict[int, Decimal], dict[int, Decimal]]:
    params: list[Any] = []
    where_sql = ""
    if as_of_month:
        where_sql = "WHERE month <= ?"
        params.append(as_of_month)
    rows = conn.execute(
        f"""
        SELECT from_account_id, to_account_id, amount
        FROM transfers
        {where_sql}
        """,
        params,
    ).fetchall()
    sent: dict[int, Decimal] = {}
    received: dict[int, Decimal] = {}
    for r in rows:
        amt = money_decimal(r["amount"])
        fid = int(r["from_account_id"])
        tid = int(r["to_account_id"])
        sent[fid] = sent.get(fid, Decimal("0.00")) + amt
        received[tid] = received.get(tid, Decimal("0.00")) + amt
    return received, sent


def create_transfer(
    *,
    from_account_id: int,
    to_account_id: int,
    amount: float | Decimal,
    transfer_date: str,
    note: str = "",
    related_settlement_id: int | None = None,
    related_goal_id: int | None = None,
) -> int:
    fid = int(from_account_id)
    tid = int(to_account_id)
    if fid == tid:
        raise WealthValidationError("A conta de origem e a conta de destino devem ser diferentes.")
    amt_dec = money_decimal(amount)
    if amt_dec <= Decimal("0.00"):
        raise WealthValidationError("O valor da transferência deve ser maior que zero.")
    clean_date = (transfer_date or "").strip()[:10]
    if len(clean_date) != 10:
        raise WealthValidationError("Informe uma data válida (AAAA-MM-DD).")
    month = clean_date[:7]

    with db_session() as conn:
        from_ok = conn.execute("SELECT 1 FROM accounts WHERE id = ?", (fid,)).fetchone()
        to_ok = conn.execute("SELECT 1 FROM accounts WHERE id = ?", (tid,)).fetchone()
        if not from_ok or not to_ok:
            raise WealthValidationError("Conta de origem ou destino não encontrada.")
        cur = conn.execute(
            """
            INSERT INTO transfers (
                from_account_id, to_account_id, amount, transfer_date,
                month, note, related_settlement_id, related_goal_id
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                fid,
                tid,
                float(amt_dec),
                clean_date,
                month,
                (note or "").strip()[:140],
                related_settlement_id,
                related_goal_id,
            ),
        )
        return int(cur.lastrowid)


def delete_transfer(transfer_id: int) -> bool:
    with db_session() as conn:
        cur = conn.execute("DELETE FROM transfers WHERE id = ?", (int(transfer_id),))
        return cur.rowcount > 0


# ---------------------------------------------------------------------------
# Dívidas e amortizações (debts + debt_amortizations)
# ---------------------------------------------------------------------------


def fetch_debts(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT
            d.id, d.title, d.owner, d.system, d.principal_initial,
            d.current_balance, d.annual_rate_pct, d.remaining_months,
            d.linked_entry_id, d.notes,
            e.title AS linked_entry_title
        FROM debts d
        LEFT JOIN entries e ON e.id = d.linked_entry_id
        ORDER BY CASE WHEN d.current_balance > 0 THEN 0 ELSE 1 END ASC, LOWER(d.title) ASC, d.id ASC
        """
    ).fetchall()
    return [dict(r) for r in rows]


def fetch_debt(conn: sqlite3.Connection, debt_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM debts WHERE id = ?", (int(debt_id),)).fetchone()
    return dict(row) if row else None


def create_debt(
    *,
    title: str,
    owner: str,
    system: str,
    principal_initial: float | Decimal,
    current_balance: float | Decimal | None,
    annual_rate_pct: float | Decimal,
    remaining_months: int,
    linked_entry_id: int | None = None,
    notes: str = "",
) -> int:
    clean_title = (title or "").strip()
    if not clean_title:
        raise WealthValidationError("Informe o nome da dívida.")
    if owner not in VALID_OWNERS:
        raise WealthValidationError("Responsável inválido.")
    if system not in VALID_DEBT_SYSTEMS:
        raise WealthValidationError("Sistema de amortização inválido.")
    p_init = money_decimal(principal_initial)
    if p_init <= Decimal("0.00"):
        raise WealthValidationError("O valor inicial deve ser maior que zero.")
    c_bal = p_init if current_balance is None else money_decimal(current_balance)
    if c_bal < Decimal("0.00"):
        raise WealthValidationError("O saldo atual não pode ser negativo.")
    rate = Decimal(str(annual_rate_pct))
    if rate < Decimal("0"):
        raise WealthValidationError("A taxa anual não pode ser negativa.")
    months = max(0, int(remaining_months))

    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO debts (
                title, owner, system, principal_initial, current_balance,
                annual_rate_pct, remaining_months, linked_entry_id, notes
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                clean_title[:80],
                owner,
                system,
                float(p_init),
                float(c_bal),
                float(rate.quantize(Decimal("0.0001"))),
                months,
                linked_entry_id,
                (notes or "").strip()[:240],
            ),
        )
        return int(cur.lastrowid)


def update_debt(
    debt_id: int,
    *,
    title: str,
    owner: str,
    system: str,
    principal_initial: float | Decimal,
    current_balance: float | Decimal,
    annual_rate_pct: float | Decimal,
    remaining_months: int,
    linked_entry_id: int | None = None,
    notes: str = "",
) -> bool:
    clean_title = (title or "").strip()
    if not clean_title:
        raise WealthValidationError("Informe o nome da dívida.")
    if owner not in VALID_OWNERS:
        raise WealthValidationError("Responsável inválido.")
    if system not in VALID_DEBT_SYSTEMS:
        raise WealthValidationError("Sistema de amortização inválido.")
    p_init = money_decimal(principal_initial)
    if p_init <= Decimal("0.00"):
        raise WealthValidationError("O valor inicial deve ser maior que zero.")
    c_bal = money_decimal(current_balance)
    if c_bal < Decimal("0.00"):
        raise WealthValidationError("O saldo atual não pode ser negativo.")
    rate = Decimal(str(annual_rate_pct))
    if rate < Decimal("0"):
        raise WealthValidationError("A taxa anual não pode ser negativa.")
    months = max(0, int(remaining_months))

    with db_session() as conn:
        cur = conn.execute(
            """
            UPDATE debts
            SET title = ?,
                owner = ?,
                system = ?,
                principal_initial = ?,
                current_balance = ?,
                annual_rate_pct = ?,
                remaining_months = ?,
                linked_entry_id = ?,
                notes = ?
            WHERE id = ?
            """,
            (
                clean_title[:80],
                owner,
                system,
                float(p_init),
                float(c_bal),
                float(rate.quantize(Decimal("0.0001"))),
                months,
                linked_entry_id,
                (notes or "").strip()[:240],
                int(debt_id),
            ),
        )
        return cur.rowcount > 0


def delete_debt(debt_id: int) -> bool:
    with db_session() as conn:
        cur = conn.execute("DELETE FROM debts WHERE id = ?", (int(debt_id),))
        return cur.rowcount > 0


def fetch_debt_amortizations(
    conn: sqlite3.Connection,
    *,
    debt_id: int | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    params: list[Any] = []
    where_sql = ""
    if debt_id is not None:
        where_sql = "WHERE debt_id = ?"
        params.append(int(debt_id))
    params.append(int(limit))
    rows = conn.execute(
        f"""
        SELECT id, debt_id, month, extra_amount, mode, interest_saved, created_at
        FROM debt_amortizations
        {where_sql}
        ORDER BY month DESC, id DESC
        LIMIT ?
        """,
        params,
    ).fetchall()
    return [dict(r) for r in rows]


def record_debt_amortization(
    *,
    debt_id: int,
    month: str,
    extra_amount: float | Decimal,
    mode: str,
    interest_saved: float | Decimal,
    new_balance: float | Decimal,
    new_remaining_months: int,
) -> int:
    if mode not in VALID_AMORTIZATION_MODES:
        raise WealthValidationError("Modo de amortização inválido.")
    extra_dec = money_decimal(extra_amount)
    if extra_dec <= Decimal("0.00"):
        raise WealthValidationError("O valor extra deve ser maior que zero.")
    bal_dec = max(Decimal("0.00"), money_decimal(new_balance))
    saved_dec = max(Decimal("0.00"), money_decimal(interest_saved))
    rem_months = max(0, int(new_remaining_months))

    with db_session() as conn:
        exists = conn.execute("SELECT 1 FROM debts WHERE id = ?", (int(debt_id),)).fetchone()
        if not exists:
            raise WealthValidationError("Dívida não encontrada.")
        cur = conn.execute(
            """
            INSERT INTO debt_amortizations (debt_id, month, extra_amount, mode, interest_saved)
            VALUES (?, ?, ?, ?, ?)
            """,
            (int(debt_id), month, float(extra_dec), mode, float(saved_dec)),
        )
        conn.execute(
            """
            UPDATE debts
            SET current_balance = ?,
                remaining_months = ?
            WHERE id = ?
            """,
            (float(bal_dec), rem_months, int(debt_id)),
        )
        return int(cur.lastrowid)


# ---------------------------------------------------------------------------
# Investimentos e snapshots (investments + investment_snapshots)
# ---------------------------------------------------------------------------


def fetch_investments(conn: sqlite3.Connection, *, include_archived: bool = False) -> list[dict[str, Any]]:
    where_sql = "" if include_archived else "WHERE i.is_archived = 0"
    rows = conn.execute(
        f"""
        SELECT
            i.id, i.name, i.asset_class, i.owner, i.target_alloc_pct,
            i.linked_goal_id, i.rate_label, i.notes, i.is_archived,
            g.title AS linked_goal_title
        FROM investments i
        LEFT JOIN goals g ON g.id = i.linked_goal_id
        {where_sql}
        ORDER BY i.is_archived ASC, i.asset_class ASC, LOWER(i.name) ASC, i.id ASC
        """
    ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        item["is_archived"] = bool(item["is_archived"])
        out.append(item)
    return out


def fetch_investment(conn: sqlite3.Connection, inv_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM investments WHERE id = ?", (int(inv_id),)).fetchone()
    if not row:
        return None
    item = dict(row)
    item["is_archived"] = bool(item["is_archived"])
    return item


def create_investment(
    *,
    name: str,
    asset_class: str,
    owner: str,
    target_alloc_pct: float | Decimal = 0,
    linked_goal_id: int | None = None,
    rate_label: str = "",
    notes: str = "",
) -> int:
    clean_name = (name or "").strip()
    if not clean_name:
        raise WealthValidationError("Informe o nome do investimento.")
    if asset_class not in VALID_ASSET_CLASSES:
        raise WealthValidationError("Classe de ativo inválida.")
    if owner not in VALID_OWNERS:
        raise WealthValidationError("Responsável inválido.")
    target_dec = Decimal(str(target_alloc_pct))
    if target_dec < Decimal("0") or target_dec > Decimal("100"):
        raise WealthValidationError("A meta de alocação deve estar entre 0% e 100%.")

    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO investments (
                name, asset_class, owner, target_alloc_pct,
                linked_goal_id, rate_label, notes, is_archived
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, 0)
            """,
            (
                clean_name[:80],
                asset_class,
                owner,
                float(target_dec.quantize(Decimal("0.1"))),
                linked_goal_id,
                (rate_label or "").strip()[:60],
                (notes or "").strip()[:240],
            ),
        )
        return int(cur.lastrowid)


def update_investment(
    inv_id: int,
    *,
    name: str,
    asset_class: str,
    owner: str,
    target_alloc_pct: float | Decimal = 0,
    linked_goal_id: int | None = None,
    rate_label: str = "",
    notes: str = "",
    is_archived: bool = False,
) -> bool:
    clean_name = (name or "").strip()
    if not clean_name:
        raise WealthValidationError("Informe o nome do investimento.")
    if asset_class not in VALID_ASSET_CLASSES:
        raise WealthValidationError("Classe de ativo inválida.")
    if owner not in VALID_OWNERS:
        raise WealthValidationError("Responsável inválido.")
    target_dec = Decimal(str(target_alloc_pct))
    if target_dec < Decimal("0") or target_dec > Decimal("100"):
        raise WealthValidationError("A meta de alocação deve estar entre 0% e 100%.")

    with db_session() as conn:
        cur = conn.execute(
            """
            UPDATE investments
            SET name = ?,
                asset_class = ?,
                owner = ?,
                target_alloc_pct = ?,
                linked_goal_id = ?,
                rate_label = ?,
                notes = ?,
                is_archived = ?
            WHERE id = ?
            """,
            (
                clean_name[:80],
                asset_class,
                owner,
                float(target_dec.quantize(Decimal("0.1"))),
                linked_goal_id,
                (rate_label or "").strip()[:60],
                (notes or "").strip()[:240],
                _bool_int(is_archived),
                int(inv_id),
            ),
        )
        return cur.rowcount > 0


def delete_investment(inv_id: int) -> bool:
    with db_session() as conn:
        cur = conn.execute("DELETE FROM investments WHERE id = ?", (int(inv_id),))
        return cur.rowcount > 0


def upsert_investment_snapshot(
    *,
    investment_id: int,
    month: str,
    balance: float | Decimal,
    net_contribution: float | Decimal = 0,
) -> None:
    bal_dec = money_decimal(balance)
    if bal_dec < Decimal("0.00"):
        raise WealthValidationError("O saldo não pode ser negativo.")
    contrib_dec = money_decimal(net_contribution)

    with db_session() as conn:
        exists = conn.execute("SELECT 1 FROM investments WHERE id = ?", (int(investment_id),)).fetchone()
        if not exists:
            raise WealthValidationError("Investimento não encontrado.")
        conn.execute(
            """
            INSERT INTO investment_snapshots (investment_id, month, balance, net_contribution)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(investment_id, month) DO UPDATE
            SET balance = excluded.balance,
                net_contribution = excluded.net_contribution
            """,
            (int(investment_id), month, float(bal_dec), float(contrib_dec)),
        )


def fetch_investment_snapshots_up_to(
    conn: sqlite3.Connection,
    as_of_month: str,
) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT investment_id, month, balance, net_contribution
        FROM investment_snapshots
        WHERE month <= ?
        ORDER BY investment_id ASC, month ASC
        """,
        (as_of_month,),
    ).fetchall()
    return [dict(r) for r in rows]


def delete_investment_snapshot(investment_id: int, month: str) -> bool:
    with db_session() as conn:
        cur = conn.execute(
            "DELETE FROM investment_snapshots WHERE investment_id = ? AND month = ?",
            (int(investment_id), month),
        )
        return cur.rowcount > 0


# ---------------------------------------------------------------------------
# Auxiliares de vínculo
# ---------------------------------------------------------------------------


def fetch_done_linked_entries_totals(
    conn: sqlite3.Connection,
    *,
    as_of_month: str | None = None,
) -> tuple[dict[int, Decimal], dict[int, Decimal]]:
    params: list[Any] = []
    month_clause = ""
    if as_of_month:
        month_clause = "AND em.month <= ?"
        params.append(as_of_month)
    rows = conn.execute(
        f"""
        SELECT
            e.account_id,
            e.kind,
            COALESCE(em.actual_amount, e.amount) AS effective_amount
        FROM entries e
        JOIN entry_months em ON em.entry_id = e.id
        WHERE e.account_id IS NOT NULL
          AND COALESCE(em.is_done, 0) = 1
          AND COALESCE(em.is_skipped, 0) = 0
          {month_clause}
        """,
        params,
    ).fetchall()
    incomes: dict[int, Decimal] = {}
    expenses: dict[int, Decimal] = {}
    for r in rows:
        aid = int(r["account_id"])
        amt = money_decimal(r["effective_amount"])
        if r["kind"] == "income":
            incomes[aid] = incomes.get(aid, Decimal("0.00")) + amt
        else:
            expenses[aid] = expenses.get(aid, Decimal("0.00")) + amt
    return incomes, expenses


def fetch_goals_options(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT id, title FROM goals ORDER BY LOWER(title) ASC, id ASC").fetchall()
    return [dict(r) for r in rows]


def fetch_expense_entries_options(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT id, title, amount FROM entries WHERE kind = 'expense' ORDER BY LOWER(title) ASC, id ASC"
    ).fetchall()
    return [dict(r) for r in rows]
