from __future__ import annotations

import io
import json
import pathlib
import shutil
import sqlite3
import tempfile
import unittest
from decimal import Decimal

from fastapi.testclient import TestClient

import app as myapp
from core import config
from core.security import sanitize_csv_cell
from repositories import backup as backup_repo
from repositories import categories as cat_repo
from repositories import entries as entry_repo
from repositories import goals as goal_repo
from repositories import migrations
from repositories import settings as settings_repo
from services import finance, formatting


class NossasFinancasTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self._orig_db_path = config.DB_PATH
        config.DB_PATH = pathlib.Path(self._tmpdir.name) / "test_financas.db"
        migrations.init_db()
        self.client = TestClient(myapp.app)

    def tearDown(self) -> None:
        config.DB_PATH = self._orig_db_path
        self._tmpdir.cleanup()

    def test_01_parse_brl_amount_edge_cases(self) -> None:
        cases = [
            ("1.500", Decimal("1500.00")),
            ("12.345", Decimal("12345.00")),
            ("1.250.000", Decimal("1250000.00")),
            ("1.500,50", Decimal("1500.50")),
            ("1,500.50", Decimal("1500.50")),
            ("1500,50", Decimal("1500.50")),
            ("1500.5", Decimal("1500.50")),
            ("1,500", Decimal("1.50")),
            ("R$ 300,25", Decimal("300.25")),
            ("0,00", None),
            ("-50", None),
            ("1e3", None),
            ("1E3", None),
            ("1_000", None),
            ("12,34,56", None),
            ("", None),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(formatting.parse_brl_amount(raw, allow_zero=False), expected)
        self.assertEqual(formatting.parse_brl_amount("0,00", allow_zero=True), Decimal("0.00"))
        self.assertIsNone(formatting.parse_pct("1e2"))
        self.assertEqual(formatting.parse_pct("33,35"), 33.4)

    def test_02_slugify_ascii_no_accent_collision(self) -> None:
        self.assertEqual(formatting.slugify_ascii("Café"), "cafe")
        self.assertEqual(formatting.slugify_ascii("Saúde"), "saude")
        self.assertEqual(formatting.slugify_ascii("Alimentação"), "alimentacao")

    def test_03_health_and_initial_empty_page(self) -> None:
        r = self.client.get("/health")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["status"], "ok")
        self.assertEqual(r.json()["schema_version"], config.LATEST_SCHEMA_VERSION)

        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn("Nossas Finanças", page.text)
        # Zero external CDN links remaining
        self.assertNotIn("https://cdn.jsdelivr.net", page.text)
        self.assertNotIn("https://unpkg.com", page.text)
        self.assertNotIn("https://fonts.googleapis.com", page.text)
        # Security headers + cache busting
        self.assertEqual(page.headers.get("x-content-type-options"), "nosniff")
        self.assertEqual(page.headers.get("x-frame-options"), "DENY")
        self.assertIn("?v=", page.text)

    def test_04_budget_cap_100_enforced_everywhere(self) -> None:
        r = self.client.post(
            "/budgets",
            data={
                "cat_name": ["Moradia", "Mercado"],
                "cat_pct": ["60", "30"],
                "goals_target_pct": "10",
                "view_month": "2026-12",
            },
        )
        self.assertEqual(r.status_code, 200)

        # Single budget trying to exceed 100% -> 422 inline
        r_over = self.client.post(
            "/budgets/single",
            data={"category": "Lazer e encontros", "target_pct": "15", "month": "2026-12"},
        )
        self.assertEqual(r_over.status_code, 422)
        self.assertIn("limite 100%", r_over.text)

        # Create category trying to exceed 100% -> 422
        r_cat = self.client.post(
            "/categories",
            data={"name": "Pets", "target_pct": "5", "month": "2026-12"},
        )
        self.assertEqual(r_cat.status_code, 422)

        # Invalid text on single budget -> 422 inline (not plain-text 400)
        r_bad = self.client.post(
            "/budgets/single",
            data={"category": "Moradia", "target_pct": "abc", "month": "2026-12"},
        )
        self.assertEqual(r_bad.status_code, 422)
        self.assertIn("percentual válido", r_bad.text)

        # Save budgets modal preserves invalid goals_target_pct input on 422
        r_modal = self.client.post(
            "/budgets",
            data={
                "cat_name": ["Moradia"],
                "cat_pct": ["50"],
                "goals_target_pct": "xyz",
                "view_month": "2026-12",
            },
        )
        self.assertEqual(r_modal.status_code, 422)
        self.assertIn('data-goals="xyz"', r_modal.text)

    def test_05_macros_integrity_reorder_and_cap(self) -> None:
        r1 = self.client.post("/macros", data={"name": "Essenciais", "target_pct": "60", "color_key": "green", "month": "2026-12"})
        self.assertEqual(r1.status_code, 200)
        r2 = self.client.post("/macros", data={"name": "Futuro", "target_pct": "40", "color_key": "rose", "includes_goals": "1", "month": "2026-12"})
        self.assertEqual(r2.status_code, 200)
        # Exceed 100%
        r3 = self.client.post("/macros", data={"name": "Extras", "target_pct": "10", "color_key": "red", "month": "2026-12"})
        self.assertEqual(r3.status_code, 422)
        # Duplicate name
        r_dup = self.client.post("/macros", data={"name": "essenciais", "target_pct": "0", "color_key": "rose", "month": "2026-12"})
        self.assertEqual(r_dup.status_code, 422)
        self.assertIn("Já existe", r_dup.text)
        # Invalid FK macro_id on category must NOT say "Já existe"
        r_fk = self.client.post("/categories", data={"name": "Viagens", "macro_id": "99999", "target_pct": "0", "month": "2026-12"})
        self.assertEqual(r_fk.status_code, 422)
        self.assertIn("não existe mais", r_fk.text)

        # Reorder macros
        with config.DB_PATH.open("rb"):
            pass
        from repositories.connection import db_session
        with db_session() as conn:
            macros_before = cat_repo.fetch_macros(conn)
        self.assertEqual([m["name"] for m in macros_before], ["Essenciais", "Futuro"])
        r_move = self.client.post(f"/macros/{macros_before[1]['id']}/move", data={"direction": "up", "month": "2026-12"})
        self.assertEqual(r_move.status_code, 200)
        with db_session() as conn:
            macros_after = cat_repo.fetch_macros(conn)
        self.assertEqual([m["name"] for m in macros_after], ["Futuro", "Essenciais"])

    def test_06_entries_end_month_card_installments_actual_amount_and_settlement(self) -> None:
        # Incomes
        self.client.post("/entries", data={"kind": "income", "title": "Salário A", "category": "Salário", "owner": "p1", "amount": "6.000", "due_day": "5", "is_recurring": "1", "start_month": "2026-12", "view_month": "2026-12"})
        self.client.post("/entries", data={"kind": "income", "title": "Salário B", "category": "Salário", "owner": "p2", "amount": "4.000", "due_day": "5", "is_recurring": "1", "start_month": "2026-12", "view_month": "2026-12"})

        # Shared variable expense paid by p1
        self.client.post("/entries", data={"kind": "expense", "title": "Aluguel", "category": "Moradia", "owner": "couple", "amount": "2.000", "due_day": "10", "is_recurring": "1", "start_month": "2026-12", "default_paid_by": "p1", "view_month": "2026-12"})
        # Card installment 3x starting 2026-12
        self.client.post("/entries", data={"kind": "expense", "title": "Geladeira", "category": "Moradia", "owner": "couple", "amount": "500,00", "due_day": "15", "is_recurring": "1", "start_month": "2026-12", "payment_method": "card", "card_name": "Nubank", "installment_total": "3", "view_month": "2026-12"})

        ctx_dec = finance.build_workspace_context("2026-12")
        self.assertEqual(ctx_dec["total_income"], 10000.0)
        self.assertEqual(ctx_dec["split_p1_pct"], 60.0)
        self.assertEqual(ctx_dec["cards_total"], 500.0)
        self.assertEqual(ctx_dec["card_summaries"][0]["name"], "Nubank")

        geladeira_dec = [e for e in ctx_dec["entries"] if e["title"] == "Geladeira"][0]
        self.assertEqual(geladeira_dec["installment_label"], "1/3")
        ctx_feb = finance.build_workspace_context("2027-02")
        self.assertEqual([e for e in ctx_feb["entries"] if e["title"] == "Geladeira"][0]["installment_label"], "3/3")
        ctx_mar = finance.build_workspace_context("2027-03")
        self.assertFalse(any(e["title"] == "Geladeira" for e in ctx_mar["entries"]))

        # Mark Aluguel done (paid by p1) -> p2 owes 40% of 2000 = 800 to p1
        aluguel = [e for e in ctx_dec["entries"] if e["title"] == "Aluguel"][0]
        self.client.post(f"/entries/{aluguel['id']}/toggle-done", data={"month": "2026-12"})
        ctx_after = finance.build_workspace_context("2026-12")
        self.assertEqual(ctx_after["settlement_amount"], 800.0)
        self.assertEqual(ctx_after["settlement_from"], "Namorada")
        self.assertEqual(ctx_after["settlement_to"], "Você")

        # Per-month actual_amount does not change future months
        self.client.post(
            f"/entries/{aluguel['id']}",
            data={
                "kind": "expense", "title": "Aluguel", "category": "Moradia", "owner": "couple",
                "amount": "2000,00", "due_day": "10", "is_recurring": "1", "start_month": "2026-12",
                "end_month": "", "default_paid_by": "p1", "month_actual_amount": "2350,00",
                "month_paid_by": "p1", "view_month": "2026-12",
            },
        )
        self.assertEqual([e for e in finance.build_workspace_context("2026-12")["entries"] if e["title"] == "Aluguel"][0]["amount"], 2350.0)
        self.assertEqual([e for e in finance.build_workspace_context("2027-01")["entries"] if e["title"] == "Aluguel"][0]["amount"], 2000.0)

        # Validation: end_month < start_month rejected with 422
        r_bad_end = self.client.post(
            f"/entries/{aluguel['id']}",
            data={
                "kind": "expense", "title": "Aluguel", "category": "Moradia", "owner": "couple",
                "amount": "2000,00", "due_day": "10", "is_recurring": "1",
                "start_month": "2026-12", "end_month": "2026-05", "view_month": "2026-12",
            },
        )
        self.assertEqual(r_bad_end.status_code, 422)
        self.assertIn("anterior ao mês inicial", r_bad_end.text)

        # Per-month split override
        self.client.post("/settings/split", data={"split_mode": "equal", "apply_scope": "month", "month": "2027-01"})
        self.assertEqual(finance.build_workspace_context("2026-12")["split_p1_pct"], 60.0)
        self.assertEqual(finance.build_workspace_context("2027-01")["split_p1_pct"], 50.0)

        # Direct update_entry safety clears inverted end_month
        entry_repo.update_entry(
            aluguel["id"], kind="expense", title="Aluguel", category="Moradia", owner="couple",
            amount=2000, due_day=10, is_recurring=True, start_month="2026-12", end_month="2026-01",
        )
        from repositories.connection import db_session
        with db_session() as conn:
            self.assertIsNone(entry_repo.fetch_entry(conn, aluguel["id"])["end_month"])

    def test_07_goal_lock_reset_and_deadline_pace(self) -> None:
        gid = goal_repo.create_goal(
            title="Viagem", target_amount=1200, saved_amount=0, monthly_planned=100,
            owner="couple", due_month="2027-03", notes="",
        )
        ctx = finance.build_workspace_context("2026-12")
        g = ctx["goals"][0]
        # 4 months inclusive (Dec, Jan, Feb, Mar) -> needs 300/mo -> behind
        self.assertEqual(g["pace_status"], "behind")
        self.assertEqual(g["required_monthly"], 300.0)

        # Override Dec to 200, then reset back to default 100
        self.assertEqual(self.client.post(f"/goals/{gid}/month-amount", data={"amount": "200", "month": "2026-12"}).status_code, 200)
        self.assertEqual(finance.build_workspace_context("2026-12")["goals"][0]["monthly_this_month"], 200.0)
        self.assertEqual(self.client.delete(f"/goals/{gid}/month-amount?month=2026-12").status_code, 200)
        self.assertEqual(finance.build_workspace_context("2026-12")["goals"][0]["monthly_this_month"], 100.0)

        # Mark contributed -> editing amount directly must fail 422
        self.client.post(f"/goals/{gid}/toggle-contributed", data={"month": "2026-12"})
        r_locked = self.client.post(f"/goals/{gid}/month-amount", data={"amount": "500", "month": "2026-12"})
        self.assertEqual(r_locked.status_code, 422)
        self.assertIn("Desmarque", r_locked.text)
        self.assertEqual(finance.build_workspace_context("2026-12")["goals"][0]["current_saved"], 100.0)

    def test_08_notes_split_targets_edit_and_preserve_errors(self) -> None:
        r_err = self.client.post(
            "/notes",
            data={"text": "Cancelar app", "kind": "cut", "estimated_saving": "abc", "owner": "p1"},
        )
        self.assertEqual(r_err.status_code, 422)
        self.assertIn("Cancelar app", r_err.text)
        self.assertNotIn("notes-pad-card", r_err.text)

        r_ok = self.client.post(
            "/notes",
            data={"text": "Cancelar streaming", "kind": "cut", "estimated_saving": "55,90", "owner": "couple"},
        )
        self.assertEqual(r_ok.status_code, 200)
        self.assertIn('id="notes-list-card"', r_ok.text)
        self.assertNotIn('id="notes-pad-card"', r_ok.text)

        from repositories.connection import db_session
        with db_session() as conn:
            note_id = conn.execute("SELECT id FROM notes_plan").fetchone()["id"]

        r_edit = self.client.post(
            f"/notes/{note_id}",
            data={"text": "Cancelar 2 streamings", "kind": "adjust", "estimated_saving": "80,00", "owner": "p2"},
        )
        self.assertEqual(r_edit.status_code, 200)
        self.assertIn("Cancelar 2 streamings", r_edit.text)

        r_pad = self.client.post("/notes/freeform", data={"free_notes": "Combinado do mês"})
        self.assertEqual(r_pad.status_code, 200)
        self.assertIn('id="notes-pad-card"', r_pad.text)
        self.assertIn("Rascunho salvo!", r_pad.text)

    def test_09_csrf_csv_sanitization_push_url_and_backup_roundtrip(self) -> None:
        # Cross-origin blocked
        r_csrf = self.client.post(
            "/notes/freeform",
            data={"free_notes": "evil"},
            headers={"Origin": "https://evil.example"},
        )
        self.assertEqual(r_csrf.status_code, 403)
        r_sec = self.client.post(
            "/notes/freeform",
            data={"free_notes": "evil"},
            headers={"Sec-Fetch-Site": "cross-site"},
        )
        self.assertEqual(r_sec.status_code, 403)

        # HX-Push-Url maps /workspace -> /?month=...
        r_nav = self.client.get(
            "/workspace?month=2027-01&filter=expense",
            headers={"HX-Request": "true", "HX-Target": "workspace"},
        )
        self.assertEqual(r_nav.status_code, 200)
        self.assertEqual(r_nav.headers.get("hx-push-url"), "/?month=2027-01&filter=expense")

        # CSV formula injection neutralized
        self.assertEqual(sanitize_csv_cell("=CMD|' /C calc'!A0"), "'=CMD|' /C calc'!A0")
        entry_repo.create_entry(
            kind="expense", title="=1+1", category="Outros", owner="couple",
            amount=10, due_day=5, is_recurring=False, start_month="2026-12", notes="+SUM(A1)",
        )
        csv_resp = self.client.get("/export.csv?month=2026-12&scope=full")
        self.assertEqual(csv_resp.status_code, 200)
        csv_text = csv_resp.content.decode("utf-8-sig")
        self.assertIn("'=1+1", csv_text)
        self.assertIn("'+SUM(A1)", csv_text)

        # Full backup JSON export + restore
        b_resp = self.client.get("/backup.json")
        self.assertEqual(b_resp.status_code, 200)
        payload = b_resp.json()
        self.assertEqual(payload["app"], "nossas-financas")

        # Reject invalid backup
        r_bad = self.client.post(
            "/backup/restore?month=2026-12",
            files={"backup_file": ("bad.json", b'{"app":"wrong"}', "application/json")},
        )
        self.assertEqual(r_bad.status_code, 422)

        # Restore valid backup
        r_good = self.client.post(
            "/backup/restore?month=2026-12",
            files={"backup_file": ("ok.json", json.dumps(payload).encode("utf-8"), "application/json")},
        )
        self.assertEqual(r_good.status_code, 200)
        self.assertEqual(r_good.headers.get("hx-trigger"), "closeModal")

    def test_10_legacy_v0_db_migration(self) -> None:
        # Simula banco legado com category_budgets e sem colunas v2
        legacy_path = pathlib.Path(self._tmpdir.name) / "legacy.db"
        con = sqlite3.connect(legacy_path)
        con.executescript(
            """
            CREATE TABLE settings (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                partner1_name TEXT NOT NULL DEFAULT 'A',
                partner2_name TEXT NOT NULL DEFAULT 'B',
                split_mode TEXT NOT NULL DEFAULT 'proportional',
                custom_p1_pct REAL NOT NULL DEFAULT 50.0,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            INSERT INTO settings (id, partner1_name, partner2_name) VALUES (1, 'Ana', 'Beto');
            CREATE TABLE category_budgets (
                category TEXT PRIMARY KEY,
                target_pct REAL NOT NULL,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            INSERT INTO category_budgets (category, target_pct) VALUES ('Moradia', 35.0);
            CREATE TABLE entries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL,
                title TEXT NOT NULL,
                category TEXT NOT NULL,
                owner TEXT NOT NULL,
                amount REAL NOT NULL,
                due_day INTEGER NOT NULL,
                is_recurring INTEGER NOT NULL DEFAULT 1,
                start_month TEXT NOT NULL,
                end_month TEXT,
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            INSERT INTO entries (kind, title, category, owner, amount, due_day, start_month)
                VALUES ('expense', 'Aluguel', 'Moradia', 'couple', 1500.0, 10, '2026-12');
            """
        )
        con.commit()
        con.close()

        config.DB_PATH = legacy_path
        migrations.init_db()

        con = sqlite3.connect(legacy_path)
        con.row_factory = sqlite3.Row
        ver = con.execute("PRAGMA user_version").fetchone()[0]
        self.assertEqual(ver, config.LATEST_SCHEMA_VERSION)
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        self.assertNotIn("category_budgets", tables)
        self.assertIn("month_settings", tables)
        moradia_pct = con.execute("SELECT target_pct FROM categories WHERE name = 'Moradia'").fetchone()["target_pct"]
        self.assertEqual(moradia_pct, 35.0)
        self.assertEqual(con.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        con.close()

    def test_11_search_and_history_endpoints(self) -> None:
        entry_repo.create_entry(
            kind="income", title="Salário", category="Salário", owner="p1",
            amount=5000, due_day=5, is_recurring=True, start_month="2026-11",
        )
        entry_repo.create_entry(
            kind="expense", title="Energia Solar", category="Contas fixas", owner="couple",
            amount=250, due_day=12, is_recurring=True, start_month="2026-12",
        )
        r_search = self.client.get("/search?month=2026-12&q=Solar")
        self.assertEqual(r_search.status_code, 200)
        self.assertIn("Energia Solar", r_search.text)

        r_hist = self.client.get("/history?month=2026-12&h=12")
        self.assertEqual(r_hist.status_code, 200)
        self.assertIn("12 meses", r_hist.text)
        self.assertIn("Evolução", r_hist.text)

    def test_12_no_em_or_en_dashes_in_project(self) -> None:
        root = pathlib.Path(__file__).resolve().parent.parent
        offenders = []
        for f in sorted(root.rglob("*")):
            if any(part in f.parts for part in (".git", "__pycache__", ".venv", "venv", "vendor", "backups")):
                continue
            if f.is_file() and f.suffix in (".py", ".html", ".css", ".js", ".md"):
                txt = f.read_text(encoding="utf-8", errors="ignore")
                if "\u2014" in txt or "\u2013" in txt:
                    offenders.append(str(f.relative_to(root)))
        self.assertEqual(offenders, [], f"Travessões encontrados em: {offenders}")


if __name__ == "__main__":
    unittest.main()
