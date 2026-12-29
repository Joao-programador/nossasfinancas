from __future__ import annotations

import pathlib
import sqlite3
import tempfile
import unittest
from decimal import Decimal
from unittest.mock import patch

from fastapi.testclient import TestClient

import app as myapp
import db as db_facade
from core import config
from core.security import sanitize_csv_cell
from repositories import backup as backup_repo
from repositories import categories as cat_repo
from repositories import connection as conn_repo
from repositories import entries as entry_repo
from repositories import goals as goal_repo
from repositories import migrations
from services import finance, formatting


class AuditRegressionsTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self._orig_db_path = config.DB_PATH
        config.DB_PATH = pathlib.Path(self._tmpdir.name) / "audit_test.db"
        migrations.init_db()
        self.client = TestClient(myapp.app)

    def tearDown(self) -> None:
        config.DB_PATH = self._orig_db_path
        self._tmpdir.cleanup()

    def test_01_csrf_blocks_same_host_different_port(self) -> None:
        r = self.client.post(
            "/notes/freeform",
            data={"free_notes": "cross-port"},
            headers={"Origin": "http://testserver:9999", "Sec-Fetch-Site": "same-site"},
        )
        self.assertEqual(r.status_code, 403)

    def test_02_db_facade_path_tracks_config_dynamically(self) -> None:
        self.assertEqual(db_facade.DB_PATH, config.DB_PATH)

    def test_03_parse_brl_zero_prefix_fixed(self) -> None:
        self.assertEqual(formatting.parse_brl_amount("0.500"), Decimal("0.50"))
        self.assertEqual(formatting.parse_brl_amount("0.250"), Decimal("0.25"))
        self.assertEqual(formatting.parse_brl_amount("1.500"), Decimal("1500.00"))
        self.assertEqual(formatting.parse_brl_amount("12.345"), Decimal("12345.00"))

    def test_04_csv_sanitization_leading_whitespace(self) -> None:
        self.assertEqual(sanitize_csv_cell("  =CMD()"), "'  =CMD()")
        self.assertEqual(sanitize_csv_cell("\n+SUM(A1)"), "'\n+SUM(A1)")
        self.assertEqual(sanitize_csv_cell("\t@evil"), "'\t@evil")
        self.assertEqual(sanitize_csv_cell("Normal"), "Normal")

    def test_05_split_rounding_uses_half_up(self) -> None:
        p1, p2 = finance._split_amount_decimal(Decimal("1.01"), 50.0)
        self.assertEqual(p1, Decimal("0.51"))
        self.assertEqual(p2, Decimal("0.50"))

    def test_06_goals_saved_respects_viewed_month(self) -> None:
        gid = goal_repo.create_goal(
            title="Reserva", target_amount=1000, saved_amount=100, monthly_planned=200,
            owner="couple", due_month=None, notes="",
        )
        goal_repo.toggle_goal_contributed(gid, "2026-12")
        goal_repo.toggle_goal_contributed(gid, "2027-01")
        with conn_repo.db_session() as conn:
            dec = goal_repo.fetch_goals_for_month(conn, "2026-12")[0]
            jan = goal_repo.fetch_goals_for_month(conn, "2027-01")[0]
        self.assertEqual(dec["current_saved"], 300.0)
        self.assertEqual(jan["current_saved"], 500.0)

    def test_07_installment_from_month_delete_does_not_resurrect(self) -> None:
        eid = entry_repo.create_entry(
            kind="expense", title="TV", category="Outros", owner="couple",
            amount=300, due_day=10, is_recurring=True, start_month="2026-12",
            payment_method="card", card_name="Nubank", installment_total=10,
        )
        entry_repo.delete_entry(eid, "2027-03", scope="from_month")
        with conn_repo.db_session() as conn:
            row = entry_repo.fetch_entry(conn, eid)
        self.assertEqual(row["end_month"], "2027-02")
        self.assertIsNone(row["installment_total"])
        entry_repo.update_entry(
            eid, kind="expense", title="TV Sala", category="Outros", owner="couple",
            amount=300, due_day=10, is_recurring=True, start_month="2026-12",
            end_month=row["end_month"], payment_method="card", card_name="Nubank",
            installment_total=row["installment_total"],
        )
        ctx_apr = finance.build_workspace_context("2027-04")
        self.assertFalse(any(e["id"] == eid for e in ctx_apr["entries"]))

    def test_08_skip_month_clears_is_done(self) -> None:
        eid = entry_repo.create_entry(
            kind="expense", title="Academia", category="Saúde", owner="p1",
            amount=120, due_day=5, is_recurring=True, start_month="2026-12",
        )
        entry_repo.toggle_entry_done(eid, "2026-12")
        entry_repo.delete_entry(eid, "2026-12", scope="this_month")
        with conn_repo.db_session() as conn:
            em = conn.execute("SELECT is_done, is_skipped FROM entry_months WHERE entry_id = ? AND month = '2026-12'", (eid,)).fetchone()
        self.assertEqual((em["is_done"], em["is_skipped"]), (0, 1))

    def test_09_update_entry_does_not_create_ghost_entry_months_row(self) -> None:
        eid = entry_repo.create_entry(
            kind="expense", title="Internet", category="Contas fixas", owner="couple",
            amount=120, due_day=15, is_recurring=True, start_month="2026-12",
        )
        r = self.client.post(
            f"/entries/{eid}",
            data={
                "kind": "expense", "title": "Internet Fibra", "category": "Contas fixas", "owner": "couple",
                "amount": "120,00", "due_day": "15", "is_recurring": "1", "start_month": "2026-12",
                "end_month": "", "month_actual_amount": "", "month_paid_by": "", "view_month": "2026-12",
            },
        )
        self.assertEqual(r.status_code, 200)
        with conn_repo.db_session() as conn:
            cnt = conn.execute("SELECT COUNT(*) FROM entry_months WHERE entry_id = ?", (eid,)).fetchone()[0]
        self.assertEqual(cnt, 0)

    def test_10_accent_insensitive_search_and_multi_entity(self) -> None:
        entry_repo.create_entry(
            kind="expense", title="Plano de Saúde", category="Saúde", owner="couple",
            amount=600, due_day=10, is_recurring=True, start_month="2026-12",
        )
        goal_repo.create_goal(
            title="Férias na Praia", target_amount=5000, saved_amount=0, monthly_planned=200,
            owner="couple", due_month=None, notes="",
        )
        r = self.client.get("/search?month=2026-12&q=saude")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Plano de Saúde", r.text)
        r_goal = self.client.get("/search?month=2026-12&q=ferias")
        self.assertIn("Férias na Praia", r_goal.text)
        # Wildcard % escaped
        r_pct = self.client.get("/search?month=2026-12&q=%25")
        self.assertNotIn("Plano de Saúde", r_pct.text)

    def test_11_calendar_day_uses_lightweight_context(self) -> None:
        with patch.object(finance, "build_history_series", side_effect=AssertionError("Não deve chamar histórico")):
            ctx = finance.build_day_panel_context("2026-12", 10)
            self.assertEqual(ctx["selected_day"], 10)
        r = self.client.get("/calendar-day?month=2026-12&day=10")
        self.assertEqual(r.status_code, 200)

    def test_12_category_grouping_case_insensitive(self) -> None:
        cat_repo.create_category("Feira", None, 0.0)
        entry_repo.create_entry(kind="expense", title="A", category="feira", owner="couple", amount=50, due_day=2, is_recurring=False, start_month="2026-12")
        entry_repo.create_entry(kind="expense", title="B", category="FEIRA", owner="couple", amount=30, due_day=3, is_recurring=False, start_month="2026-12")
        ctx = finance.build_workspace_context("2026-12")
        feira_cats = [c for c in ctx["expense_categories"] if c["cat_key"] == "feira"]
        self.assertEqual(len(feira_cats), 1)
        self.assertEqual(feira_cats[0]["total"], 80.0)

    def test_13_delete_macro_missing_returns_404(self) -> None:
        r = self.client.delete("/macros/99999?month=2026-12")
        self.assertEqual(r.status_code, 404)
        self.assertIn("não encontrada", r.text)

    def test_14_export_csv_full_includes_other_months(self) -> None:
        entry_repo.create_entry(kind="expense", title="Passado", category="Outros", owner="couple", amount=100, due_day=5, is_recurring=False, start_month="2026-01")
        entry_repo.create_entry(kind="expense", title="Futuro", category="Outros", owner="couple", amount=200, due_day=5, is_recurring=False, start_month="2027-06")
        r = self.client.get("/export.csv?month=2026-12&scope=full")
        txt = r.content.decode("utf-8-sig")
        self.assertIn("Passado", txt)
        self.assertIn("Futuro", txt)

    def test_15_backup_special_path_and_schema_version_check(self) -> None:
        weird_dir = pathlib.Path(self._tmpdir.name) / "pasta #1%20ok"
        weird_dir.mkdir()
        weird_db = weird_dir / "financas.db"
        orig = config.DB_PATH
        config.DB_PATH = weird_db
        try:
            migrations.init_db()
            snap = conn_repo.create_backup_snapshot("teste")
            self.assertIsNotNone(snap)
            self.assertTrue(snap.exists())
        finally:
            config.DB_PATH = orig

        ok, msg, _ = backup_repo.restore_full_backup({"app": "nossas-financas", "schema_version": 99, "tables": {}})
        self.assertFalse(ok)
        self.assertTrue(msg)

    def test_16_financas_alias_and_paid_by_route_and_unassigned_warning(self) -> None:
        r_alias = self.client.get("/financas")
        self.assertEqual(r_alias.status_code, 200)
        eid = entry_repo.create_entry(
            kind="expense", title="Luz", category="Contas fixas", owner="couple",
            amount=180, due_day=10, is_recurring=True, start_month="2026-12",
        )
        self.client.post(f"/entries/{eid}/toggle-done", data={"month": "2026-12"})
        ctx = finance.build_workspace_context("2026-12")
        self.assertEqual(ctx["unassigned_paid_shared_count"], 1)
        r_paid = self.client.post(f"/entries/{eid}/paid-by", data={"paid_by": "p1", "month": "2026-12", "status": "done", "h": "12"})
        self.assertEqual(r_paid.status_code, 200)
        ctx2 = finance.build_workspace_context("2026-12")
        self.assertEqual(ctx2["unassigned_paid_shared_count"], 0)
        r_bad = self.client.post(f"/entries/{eid}/paid-by", data={"paid_by": "invalid", "month": "2026-12"})
        self.assertEqual(r_bad.status_code, 422)


if __name__ == "__main__":
    unittest.main()
