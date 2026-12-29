from __future__ import annotations

import json
import sqlite3
from typing import Any

from services.formatting import escape_like, normalize_search_text


def _row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


# ---------------------------------------------------------------------------
# Tarefas & Rotina (house_tasks, house_task_logs, house_checklists)
# ---------------------------------------------------------------------------


def list_house_tasks(conn: sqlite3.Connection, *, active_only: bool = True) -> list[dict[str, Any]]:
    sql = """
        SELECT id, title, room, frequency, assign_mode, current_assignee,
               effort_minutes, next_due_date, last_done_date, last_done_by,
               is_active, notes, created_at
        FROM house_tasks
    """
    if active_only:
        sql += " WHERE is_active = 1"
    else:
        sql += " WHERE is_active = 0"
    sql += """
        ORDER BY
            CASE WHEN next_due_date IS NULL OR next_due_date = '' THEN 1 ELSE 0 END ASC,
            next_due_date ASC,
            title COLLATE NOCASE ASC
    """
    return [dict(r) for r in conn.execute(sql).fetchall()]


def get_house_task(conn: sqlite3.Connection, task_id: int) -> dict[str, Any] | None:
    row = conn.execute(
        """
        SELECT id, title, room, frequency, assign_mode, current_assignee,
               effort_minutes, next_due_date, last_done_date, last_done_by,
               is_active, notes, created_at
        FROM house_tasks
        WHERE id = ?
        """,
        (int(task_id),),
    ).fetchone()
    return _row_to_dict(row)


def create_house_task(
    conn: sqlite3.Connection,
    *,
    title: str,
    room: str,
    frequency: str,
    assign_mode: str,
    current_assignee: str,
    effort_minutes: int,
    next_due_date: str | None,
    notes: str,
) -> int:
    cur = conn.execute(
        """
        INSERT INTO house_tasks
            (title, room, frequency, assign_mode, current_assignee, effort_minutes, next_due_date, notes)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            title,
            room,
            frequency,
            assign_mode,
            current_assignee,
            int(effort_minutes),
            next_due_date or None,
            notes,
        ),
    )
    return int(cur.lastrowid)


def update_house_task(
    conn: sqlite3.Connection,
    task_id: int,
    *,
    title: str,
    room: str,
    frequency: str,
    assign_mode: str,
    current_assignee: str,
    effort_minutes: int,
    next_due_date: str | None,
    notes: str,
) -> None:
    conn.execute(
        """
        UPDATE house_tasks
        SET title = ?, room = ?, frequency = ?, assign_mode = ?,
            current_assignee = ?, effort_minutes = ?, next_due_date = ?, notes = ?
        WHERE id = ?
        """,
        (
            title,
            room,
            frequency,
            assign_mode,
            current_assignee,
            int(effort_minutes),
            next_due_date or None,
            notes,
            int(task_id),
        ),
    )


def mark_house_task_done(
    conn: sqlite3.Connection,
    task_id: int,
    *,
    done_by: str,
    done_date: str,
    effort_minutes: int,
    next_due_date: str | None,
    new_assignee: str,
    new_is_active: int,
) -> None:
    conn.execute(
        """
        INSERT INTO house_task_logs (task_id, done_by, done_date, effort_minutes)
        VALUES (?, ?, ?, ?)
        """,
        (int(task_id), done_by, done_date, int(effort_minutes)),
    )
    conn.execute(
        """
        UPDATE house_tasks
        SET last_done_date = ?, last_done_by = ?, next_due_date = ?,
            current_assignee = ?, is_active = ?
        WHERE id = ?
        """,
        (
            done_date,
            done_by,
            next_due_date or None,
            new_assignee,
            int(new_is_active),
            int(task_id),
        ),
    )


def reactivate_house_task(conn: sqlite3.Connection, task_id: int, next_due_date: str | None = None) -> None:
    conn.execute(
        "UPDATE house_tasks SET is_active = 1, next_due_date = COALESCE(?, next_due_date) WHERE id = ?",
        (next_due_date or None, int(task_id)),
    )


def delete_house_task(conn: sqlite3.Connection, task_id: int) -> None:
    conn.execute("DELETE FROM house_tasks WHERE id = ?", (int(task_id),))


def list_task_logs_since(conn: sqlite3.Connection, since_date: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT l.id, l.task_id, l.done_by, l.done_date, l.effort_minutes, t.title AS task_title
        FROM house_task_logs l
        LEFT JOIN house_tasks t ON t.id = l.task_id
        WHERE l.done_date >= ?
        ORDER BY l.done_date DESC, l.id DESC
        """,
        (since_date,),
    ).fetchall()
    return [dict(r) for r in rows]


def list_house_checklists(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT id, title, description, items_json, updated_at
        FROM house_checklists
        ORDER BY title COLLATE NOCASE ASC
        """
    ).fetchall()
    return [dict(r) for r in rows]


def get_house_checklist(conn: sqlite3.Connection, checklist_id: int) -> dict[str, Any] | None:
    row = conn.execute(
        """
        SELECT id, title, description, items_json, updated_at
        FROM house_checklists
        WHERE id = ?
        """,
        (int(checklist_id),),
    ).fetchone()
    return _row_to_dict(row)


def create_house_checklist(
    conn: sqlite3.Connection,
    *,
    title: str,
    description: str,
    items: list[dict[str, Any]] | None = None,
) -> int:
    payload = json.dumps(items or [], ensure_ascii=False)
    cur = conn.execute(
        """
        INSERT INTO house_checklists (title, description, items_json)
        VALUES (?, ?, ?)
        """,
        (title, description, payload),
    )
    return int(cur.lastrowid)


def update_house_checklist_items(
    conn: sqlite3.Connection,
    checklist_id: int,
    items: list[dict[str, Any]],
) -> None:
    payload = json.dumps(items, ensure_ascii=False)
    conn.execute(
        """
        UPDATE house_checklists
        SET items_json = ?, updated_at = CURRENT_TIMESTAMP
        WHERE id = ?
        """,
        (payload, int(checklist_id)),
    )


def delete_house_checklist(conn: sqlite3.Connection, checklist_id: int) -> None:
    conn.execute("DELETE FROM house_checklists WHERE id = ?", (int(checklist_id),))


# ---------------------------------------------------------------------------
# Prestadores (service_providers)
# ---------------------------------------------------------------------------


def list_service_providers(conn: sqlite3.Connection, search_q: str = "") -> list[dict[str, Any]]:
    norm_q = normalize_search_text(search_q)
    if norm_q:
        like = f"%{escape_like(norm_q)}%"
        rows = conn.execute(
            """
            SELECT id, name, specialty, phone, last_price, rating, notes, created_at
            FROM service_providers
            WHERE norm_text(name) LIKE ? ESCAPE '\\'
               OR norm_text(specialty) LIKE ? ESCAPE '\\'
               OR norm_text(notes) LIKE ? ESCAPE '\\'
               OR norm_text(phone) LIKE ? ESCAPE '\\'
            ORDER BY
                CASE rating WHEN 'favorite' THEN 0 WHEN 'recommended' THEN 1 ELSE 2 END ASC,
                name COLLATE NOCASE ASC
            """,
            (like, like, like, like),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT id, name, specialty, phone, last_price, rating, notes, created_at
            FROM service_providers
            ORDER BY
                CASE rating WHEN 'favorite' THEN 0 WHEN 'recommended' THEN 1 ELSE 2 END ASC,
                name COLLATE NOCASE ASC
            """
        ).fetchall()
    return [dict(r) for r in rows]


def get_service_provider(conn: sqlite3.Connection, provider_id: int) -> dict[str, Any] | None:
    row = conn.execute(
        """
        SELECT id, name, specialty, phone, last_price, rating, notes, created_at
        FROM service_providers
        WHERE id = ?
        """,
        (int(provider_id),),
    ).fetchone()
    return _row_to_dict(row)


def create_service_provider(
    conn: sqlite3.Connection,
    *,
    name: str,
    specialty: str,
    phone: str,
    last_price: float | None,
    rating: str,
    notes: str,
) -> int:
    cur = conn.execute(
        """
        INSERT INTO service_providers (name, specialty, phone, last_price, rating, notes)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (name, specialty, phone, last_price, rating, notes),
    )
    return int(cur.lastrowid)


def update_service_provider(
    conn: sqlite3.Connection,
    provider_id: int,
    *,
    name: str,
    specialty: str,
    phone: str,
    last_price: float | None,
    rating: str,
    notes: str,
) -> None:
    conn.execute(
        """
        UPDATE service_providers
        SET name = ?, specialty = ?, phone = ?, last_price = ?, rating = ?, notes = ?
        WHERE id = ?
        """,
        (name, specialty, phone, last_price, rating, notes, int(provider_id)),
    )


def delete_service_provider(conn: sqlite3.Connection, provider_id: int) -> None:
    conn.execute("DELETE FROM service_providers WHERE id = ?", (int(provider_id),))


# ---------------------------------------------------------------------------
# Consertos & Manutencao Preventiva (house_repairs, maintenance_plans)
# ---------------------------------------------------------------------------


def list_house_repairs(
    conn: sqlite3.Connection,
    *,
    status_filter: str = "",
    room_filter: str = "",
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if status_filter in ("open", "quoting", "scheduled", "done"):
        clauses.append("r.status = ?")
        params.append(status_filter)
    if room_filter:
        clauses.append("r.room = ?")
        params.append(room_filter)
    where_sql = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    rows = conn.execute(
        f"""
        SELECT r.id, r.title, r.room, r.urgency, r.status,
               r.estimated_cost, r.actual_cost, r.scheduled_date,
               r.provider_id, r.linked_entry_id, r.notes,
               r.created_at, r.resolved_at,
               p.name AS provider_name, p.phone AS provider_phone
        FROM house_repairs r
        LEFT JOIN service_providers p ON p.id = r.provider_id
        {where_sql}
        ORDER BY
            CASE r.status WHEN 'done' THEN 1 ELSE 0 END ASC,
            CASE r.urgency WHEN 'urgent' THEN 0 WHEN 'month' THEN 1 ELSE 2 END ASC,
            r.created_at DESC
        """,
        tuple(params),
    ).fetchall()
    return [dict(r) for r in rows]


def get_house_repair(conn: sqlite3.Connection, repair_id: int) -> dict[str, Any] | None:
    row = conn.execute(
        """
        SELECT r.id, r.title, r.room, r.urgency, r.status,
               r.estimated_cost, r.actual_cost, r.scheduled_date,
               r.provider_id, r.linked_entry_id, r.notes,
               r.created_at, r.resolved_at,
               p.name AS provider_name
        FROM house_repairs r
        LEFT JOIN service_providers p ON p.id = r.provider_id
        WHERE r.id = ?
        """,
        (int(repair_id),),
    ).fetchone()
    return _row_to_dict(row)


def create_house_repair(
    conn: sqlite3.Connection,
    *,
    title: str,
    room: str,
    urgency: str,
    status: str,
    estimated_cost: float | None,
    actual_cost: float | None,
    scheduled_date: str | None,
    provider_id: int | None,
    notes: str,
    resolved_at: str | None = None,
) -> int:
    cur = conn.execute(
        """
        INSERT INTO house_repairs
            (title, room, urgency, status, estimated_cost, actual_cost,
             scheduled_date, provider_id, notes, resolved_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            title,
            room,
            urgency,
            status,
            estimated_cost,
            actual_cost,
            scheduled_date or None,
            provider_id,
            notes,
            resolved_at,
        ),
    )
    return int(cur.lastrowid)


def update_house_repair(
    conn: sqlite3.Connection,
    repair_id: int,
    *,
    title: str,
    room: str,
    urgency: str,
    status: str,
    estimated_cost: float | None,
    actual_cost: float | None,
    scheduled_date: str | None,
    provider_id: int | None,
    notes: str,
    resolved_at: str | None,
) -> None:
    conn.execute(
        """
        UPDATE house_repairs
        SET title = ?, room = ?, urgency = ?, status = ?,
            estimated_cost = ?, actual_cost = ?, scheduled_date = ?,
            provider_id = ?, notes = ?, resolved_at = ?
        WHERE id = ?
        """,
        (
            title,
            room,
            urgency,
            status,
            estimated_cost,
            actual_cost,
            scheduled_date or None,
            provider_id,
            notes,
            resolved_at,
            int(repair_id),
        ),
    )


def update_house_repair_status(
    conn: sqlite3.Connection,
    repair_id: int,
    status: str,
    resolved_at: str | None,
) -> None:
    conn.execute(
        "UPDATE house_repairs SET status = ?, resolved_at = ? WHERE id = ?",
        (status, resolved_at, int(repair_id)),
    )


def delete_house_repair(conn: sqlite3.Connection, repair_id: int) -> None:
    conn.execute("DELETE FROM house_repairs WHERE id = ?", (int(repair_id),))


def list_maintenance_plans(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT m.id, m.title, m.room, m.interval_months, m.last_done_date,
               m.next_due_date, m.estimated_cost, m.provider_id, m.notes, m.is_active,
               p.name AS provider_name
        FROM maintenance_plans m
        LEFT JOIN service_providers p ON p.id = m.provider_id
        WHERE m.is_active = 1
        ORDER BY
            CASE WHEN m.next_due_date IS NULL OR m.next_due_date = '' THEN 1 ELSE 0 END ASC,
            m.next_due_date ASC,
            m.title COLLATE NOCASE ASC
        """
    ).fetchall()
    return [dict(r) for r in rows]


def get_maintenance_plan(conn: sqlite3.Connection, plan_id: int) -> dict[str, Any] | None:
    row = conn.execute(
        """
        SELECT id, title, room, interval_months, last_done_date,
               next_due_date, estimated_cost, provider_id, notes, is_active
        FROM maintenance_plans
        WHERE id = ?
        """,
        (int(plan_id),),
    ).fetchone()
    return _row_to_dict(row)


def create_maintenance_plan(
    conn: sqlite3.Connection,
    *,
    title: str,
    room: str,
    interval_months: int,
    last_done_date: str | None,
    next_due_date: str | None,
    estimated_cost: float | None,
    provider_id: int | None,
    notes: str,
) -> int:
    cur = conn.execute(
        """
        INSERT INTO maintenance_plans
            (title, room, interval_months, last_done_date, next_due_date, estimated_cost, provider_id, notes)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            title,
            room,
            int(interval_months),
            last_done_date or None,
            next_due_date or None,
            estimated_cost,
            provider_id,
            notes,
        ),
    )
    return int(cur.lastrowid)


def update_maintenance_plan(
    conn: sqlite3.Connection,
    plan_id: int,
    *,
    title: str,
    room: str,
    interval_months: int,
    last_done_date: str | None,
    next_due_date: str | None,
    estimated_cost: float | None,
    provider_id: int | None,
    notes: str,
) -> None:
    conn.execute(
        """
        UPDATE maintenance_plans
        SET title = ?, room = ?, interval_months = ?, last_done_date = ?,
            next_due_date = ?, estimated_cost = ?, provider_id = ?, notes = ?
        WHERE id = ?
        """,
        (
            title,
            room,
            int(interval_months),
            last_done_date or None,
            next_due_date or None,
            estimated_cost,
            provider_id,
            notes,
            int(plan_id),
        ),
    )


def mark_maintenance_plan_done(
    conn: sqlite3.Connection,
    plan_id: int,
    *,
    last_done_date: str,
    next_due_date: str,
) -> None:
    conn.execute(
        "UPDATE maintenance_plans SET last_done_date = ?, next_due_date = ? WHERE id = ?",
        (last_done_date, next_due_date, int(plan_id)),
    )


def delete_maintenance_plan(conn: sqlite3.Connection, plan_id: int) -> None:
    conn.execute("DELETE FROM maintenance_plans WHERE id = ?", (int(plan_id),))


# ---------------------------------------------------------------------------
# Bens da Casa (home_assets) & Cofre (home_vault)
# ---------------------------------------------------------------------------


def list_home_assets(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT id, name, room, brand_model, voltage, purchase_date,
               purchase_price, warranty_until, serial_or_notes, created_at
        FROM home_assets
        ORDER BY name COLLATE NOCASE ASC
        """
    ).fetchall()
    return [dict(r) for r in rows]


def get_home_asset(conn: sqlite3.Connection, asset_id: int) -> dict[str, Any] | None:
    row = conn.execute(
        """
        SELECT id, name, room, brand_model, voltage, purchase_date,
               purchase_price, warranty_until, serial_or_notes, created_at
        FROM home_assets
        WHERE id = ?
        """,
        (int(asset_id),),
    ).fetchone()
    return _row_to_dict(row)


def create_home_asset(
    conn: sqlite3.Connection,
    *,
    name: str,
    room: str,
    brand_model: str,
    voltage: str,
    purchase_date: str | None,
    purchase_price: float | None,
    warranty_until: str | None,
    serial_or_notes: str,
) -> int:
    cur = conn.execute(
        """
        INSERT INTO home_assets
            (name, room, brand_model, voltage, purchase_date, purchase_price, warranty_until, serial_or_notes)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            name,
            room,
            brand_model,
            voltage,
            purchase_date or None,
            purchase_price,
            warranty_until or None,
            serial_or_notes,
        ),
    )
    return int(cur.lastrowid)


def update_home_asset(
    conn: sqlite3.Connection,
    asset_id: int,
    *,
    name: str,
    room: str,
    brand_model: str,
    voltage: str,
    purchase_date: str | None,
    purchase_price: float | None,
    warranty_until: str | None,
    serial_or_notes: str,
) -> None:
    conn.execute(
        """
        UPDATE home_assets
        SET name = ?, room = ?, brand_model = ?, voltage = ?,
            purchase_date = ?, purchase_price = ?, warranty_until = ?, serial_or_notes = ?
        WHERE id = ?
        """,
        (
            name,
            room,
            brand_model,
            voltage,
            purchase_date or None,
            purchase_price,
            warranty_until or None,
            serial_or_notes,
            int(asset_id),
        ),
    )


def delete_home_asset(conn: sqlite3.Connection, asset_id: int) -> None:
    conn.execute("DELETE FROM home_assets WHERE id = ?", (int(asset_id),))


def list_home_vault(conn: sqlite3.Connection, section_filter: str = "") -> list[dict[str, Any]]:
    if section_filter in ("house", "contracts", "utilities", "health", "pets", "emergency"):
        rows = conn.execute(
            """
            SELECT id, section, title, value_text, expires_on, is_sensitive, notes, updated_at
            FROM home_vault
            WHERE section = ?
            ORDER BY title COLLATE NOCASE ASC
            """,
            (section_filter,),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT id, section, title, value_text, expires_on, is_sensitive, notes, updated_at
            FROM home_vault
            ORDER BY section ASC, title COLLATE NOCASE ASC
            """
        ).fetchall()
    return [dict(r) for r in rows]


def get_home_vault_item(conn: sqlite3.Connection, item_id: int) -> dict[str, Any] | None:
    row = conn.execute(
        """
        SELECT id, section, title, value_text, expires_on, is_sensitive, notes, updated_at
        FROM home_vault
        WHERE id = ?
        """,
        (int(item_id),),
    ).fetchone()
    return _row_to_dict(row)


def create_home_vault_item(
    conn: sqlite3.Connection,
    *,
    section: str,
    title: str,
    value_text: str,
    expires_on: str | None,
    is_sensitive: int,
    notes: str,
) -> int:
    cur = conn.execute(
        """
        INSERT INTO home_vault (section, title, value_text, expires_on, is_sensitive, notes)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            section,
            title,
            value_text,
            expires_on or None,
            int(bool(is_sensitive)),
            notes,
        ),
    )
    return int(cur.lastrowid)


def update_home_vault_item(
    conn: sqlite3.Connection,
    item_id: int,
    *,
    section: str,
    title: str,
    value_text: str,
    expires_on: str | None,
    is_sensitive: int,
    notes: str,
) -> None:
    conn.execute(
        """
        UPDATE home_vault
        SET section = ?, title = ?, value_text = ?, expires_on = ?,
            is_sensitive = ?, notes = ?, updated_at = CURRENT_TIMESTAMP
        WHERE id = ?
        """,
        (
            section,
            title,
            value_text,
            expires_on or None,
            int(bool(is_sensitive)),
            notes,
            int(item_id),
        ),
    )


def delete_home_vault_item(conn: sqlite3.Connection, item_id: int) -> None:
    conn.execute("DELETE FROM home_vault WHERE id = ?", (int(item_id),))
