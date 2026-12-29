from __future__ import annotations

import pathlib
import tempfile
import unittest
from datetime import date, timedelta

from fastapi.testclient import TestClient

import app as myapp
from core import config
from repositories import connection as conn_repo
from repositories import entries as entry_repo
from repositories import migrations
from repositories import notes as notes_repo
from repositories import settings as settings_repo
from services import alerts, finance, quick_add


class CoupleFinanceV3TestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self._orig_db_path = config.DB_PATH
        config.DB_PATH = pathlib.Path(self._tmpdir.name) / "v3_test.db"
        migrations.init_db()
        self.client = TestClient(myapp.app)

    def tearDown(self) -> None:
        config.DB_PATH = self._orig_db_path
        self._tmpdir.cleanup()

    def test_01_split_override_per_entry_and_couple_income_policy(self) -> None:
        self.client.post("/entries", data={"kind": "income", "title": "Sal A", "category": "Salário", "owner": "p1", "amount": "6000", "due_day": "5", "is_recurring": "1", "start_month": "2026-12", "view_month": "2026-12"})
        self.client.post("/entries", data={"kind": "income", "title": "Sal B", "category": "Salário", "owner": "p2", "amount": "4000", "due_day": "5", "is_recurring": "1", "start_month": "2026-12", "view_month": "2026-12"})
        self.client.post("/entries", data={"kind": "income", "title": "Renda Conj", "category": "Extra", "owner": "couple", "amount": "1000", "due_day": "10", "is_recurring": "1", "start_month": "2026-12", "view_month": "2026-12"})
        # Shared expense 1000 with override 50/50 (instead of proportional 60/40)
        self.client.post("/entries", data={"kind": "expense", "title": "Viagem", "category": "Lazer e encontros", "owner": "couple", "amount": "1000", "due_day": "12", "is_recurring": "0", "start_month": "2026-12", "split_override_p1_pct": "50", "default_paid_by": "p1", "mark_done": "1", "view_month": "2026-12"})

        ctx = finance.build_workspace_context("2026-12")
        self.assertEqual(ctx["p1_shared_share"], 500.0)
        self.assertEqual(ctx["p2_shared_share"], 500.0)
        self.assertEqual(ctx["settlement_amount"], 500.0)

        # Register Pix of 300 -> remaining 200
        r_pix = self.client.post("/settlements", data={"month": "2026-12", "from_partner": "p2", "to_partner": "p1", "amount": "300,00", "note": "Pix parcial"})
        self.assertEqual(r_pix.status_code, 200)
        ctx2 = finance.build_workspace_context("2026-12")
        self.assertEqual(ctx2["settlement_amount"], 200.0)

        # Policy offset_shared cancels shared expense with couple income of 1000
        settings_repo.update_extended_settings(couple_income_policy="offset_shared", fun_money_pct=10.0)
        ctx3 = finance.build_workspace_context("2026-12")
        self.assertEqual(ctx3["p1_shared_share"], 0.0)
        self.assertEqual(ctx3["p2_shared_share"], 0.0)
        self.assertGreater(ctx3["fun_money_each"], 0.0)

    def test_02_undo_entry_delete_and_toggle(self) -> None:
        eid = entry_repo.create_entry(
            kind="expense", title="Academia", category="Saúde", owner="p1",
            amount=120, due_day=5, is_recurring=False, start_month="2026-12",
        )
        r_tog = self.client.post(f"/entries/{eid}/toggle-done", data={"month": "2026-12"})
        self.assertEqual(r_tog.status_code, 200)
        self.assertIn("showToast", r_tog.headers.get("hx-trigger", ""))
        self.assertTrue(finance.build_workspace_context("2026-12")["entries"][0]["is_done"])

        r_undo_tog = self.client.post("/undo/latest", data={"month": "2026-12"})
        self.assertEqual(r_undo_tog.status_code, 200)
        self.assertFalse(finance.build_workspace_context("2026-12")["entries"][0]["is_done"])

        r_del = self.client.delete(f"/entries/{eid}?month=2026-12&scope=all")
        self.assertEqual(r_del.status_code, 200)
        self.assertEqual(len(finance.build_workspace_context("2026-12")["entries"]), 0)

        r_undo_del = self.client.post("/undo/latest", data={"month": "2026-12"})
        self.assertEqual(r_undo_del.status_code, 200)
        self.assertEqual(len(finance.build_workspace_context("2026-12")["entries"]), 1)

    def test_03_wish_geladeira_and_decision(self) -> None:
        r = self.client.post("/notes", data={"text": "Airfryer", "kind": "wish", "estimated_saving": "450", "owner": "couple", "wait_days": "30", "month": "2026-12"})
        self.assertEqual(r.status_code, 200)
        with conn_repo.db_session() as conn:
            nid = conn.execute("SELECT id FROM notes_plan WHERE kind='wish'").fetchone()["id"]
            conn.execute("UPDATE notes_plan SET wait_until_date = ? WHERE id = ?", ((date.today() - timedelta(days=1)).isoformat(), nid))
        ctx_notes = finance.build_notes_context(month="2026-12")
        wish = [n for n in ctx_notes["notes_items"] if n["id"] == nid][0]
        self.assertEqual(wish["wish_status"], "ready")

        r_dec = self.client.post(f"/notes/{nid}/wish-decision", data={"decision": "abandoned", "month": "2026-12"})
        self.assertEqual(r_dec.status_code, 200)
        ctx_after = finance.build_notes_context(month="2026-12")
        self.assertEqual(ctx_after["notes_avoided_saving"], 450.0)

    def test_04_month_closure_and_encontro(self) -> None:
        r_modal = self.client.get("/modal/close-month?month=2026-12")
        self.assertEqual(r_modal.status_code, 200)
        r_close = self.client.post(
            "/months/2026-12/close",
            data={"mood_p1": "light", "mood_p2": "balanced", "focus_next_month": "Guardar mais", "reflection_note": "Ótimo mês", "approved_treat": "Jantar japonês"},
        )
        self.assertEqual(r_close.status_code, 200)
        self.assertIn("selado", r_close.text)
        r_enc = self.client.get("/financas/encontro?month=2026-12")
        self.assertEqual(r_enc.status_code, 200)
        self.assertIn("Jantar japonês", r_enc.text)
        r_reopen = self.client.post("/months/2026-12/reopen", data={"filter_mode": "all"})
        self.assertEqual(r_reopen.status_code, 200)

    def test_05_quick_add_and_alerts_drawer(self) -> None:
        r_qa = self.client.get("/modal/quick-add?month=2026-12")
        self.assertEqual(r_qa.status_code, 200)
        r_prev = self.client.post("/quick-add/preview", data={"raw_text": "mercado 245,80 casal dia 12", "month": "2026-12"})
        self.assertEqual(r_prev.status_code, 200)
        self.assertIn("245,80", r_prev.text)
        r_commit = self.client.post("/quick-add/commit", data={"raw_text": "mercado 245,80 casal dia 12", "month": "2026-12"})
        self.assertEqual(r_commit.status_code, 200)
        self.assertEqual(len(finance.build_workspace_context("2026-12")["entries"]), 1)

        r_alerts = self.client.get("/drawer/alerts?month=2026-12")
        self.assertEqual(r_alerts.status_code, 200)
        data = alerts.build_local_alerts("2026-12")
        self.assertIsInstance(data["total_count"], int)

    def test_06_extended_settings_modal_and_save(self) -> None:
        r_get = self.client.get("/modal/settings?month=2026-12")
        self.assertEqual(r_get.status_code, 200)
        r_post = self.client.post(
            "/settings",
            data={
                "partner1_name": "Ana", "partner2_name": "Beto",
                "split_mode": "proportional", "custom_p1_pct": "50",
                "apply_scope": "global", "view_month": "2026-12",
                "couple_income_policy": "split_pockets",
                "default_home_tab": "today",
                "p1_weekly_hours": "40", "p2_weekly_hours": "35",
                "emergency_target_months": "8", "fun_money_pct": "5",
                "mod_compras": "1", "mod_casa": "1", "mod_planos": "1",
                "mod_agenda": "1", "mod_cozinha": "1", "mod_patrimonio": "1",
            },
        )
        self.assertEqual(r_post.status_code, 200)
        with conn_repo.db_session() as conn:
            st = settings_repo.get_settings(conn)
        self.assertEqual(st["couple_income_policy"], "split_pockets")
        self.assertEqual(st["emergency_target_months"], 8)
        self.assertEqual(settings_repo.parse_enabled_modules(st["enabled_modules_json"])["pets"], False)


if __name__ == "__main__":
    unittest.main()
