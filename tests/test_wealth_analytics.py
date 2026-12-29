from __future__ import annotations

import hashlib
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient

import app as app_module
from core import config
from repositories.connection import db_session
from repositories.migrations import init_db
from repositories.wealth import (
    create_account,
    create_investment,
    create_transfer,
    reconcile_account,
    upsert_investment_snapshot,
)
from services.analytics import (
    build_heatmap_365,
    build_retrospective,
    build_sankey_svg,
    compare_two_months,
)
from services.formatting import shift_month
from services.intelligence import compute_financial_health, detect_anomalies
from services.reports import render_standalone_html
from services.simulator import run_simulation
from services.wealth import (
    compute_account_balances,
    compute_investments_dashboard,
    simulate_debt_amortization,
)


class WealthAnalyticsTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self._orig_db = config.DB_PATH
        self._orig_att = config.ATTACHMENTS_DIR
        base = Path(self._tmp.name)
        config.DB_PATH = base / "test_s8_s9.db"
        config.ATTACHMENTS_DIR = base / "attachments"
        init_db()
        self.client = TestClient(app_module.app, headers={"Origin": "http://testserver"})

    def tearDown(self) -> None:
        config.DB_PATH = self._orig_db
        config.ATTACHMENTS_DIR = self._orig_att
        self._tmp.cleanup()

    def test_01_accounts_transfers_debts_and_investments(self) -> None:
        a1 = create_account(name="Conta Corrente", account_type="checking", owner="couple", initial_balance=Decimal("2000.00"), initial_date="2026-12-01")
        a2 = create_account(name="Reserva", account_type="savings", owner="couple", initial_balance=Decimal("1000.00"), initial_date="2026-12-01")
        create_transfer(from_account_id=a1, to_account_id=a2, amount=Decimal("500.00"), transfer_date="2026-12-05", note="Guardar")
        with db_session() as conn:
            balances = {int(b["id"]): b for b in compute_account_balances(conn, as_of_month="2026-12")}
            self.assertAlmostEqual(float(balances[a1]["computed_balance"]), 1500.0, places=2)
            self.assertAlmostEqual(float(balances[a2]["computed_balance"]), 1500.0, places=2)
            self.assertAlmostEqual(float(balances[a1]["computed_balance"]) + float(balances[a2]["computed_balance"]), 3000.0, places=2)

        rec = reconcile_account(a1, reconciled_balance=Decimal("1520.00"), reconciled_date="2026-12-15")
        self.assertTrue(rec)

        inv1 = create_investment(name="Tesouro Selic", asset_class="fixed_income", target_alloc_pct=Decimal("60.0"), owner="couple")
        inv2 = create_investment(name="ETFs", asset_class="stocks", target_alloc_pct=Decimal("40.0"), owner="couple")
        upsert_investment_snapshot(investment_id=inv1, month="2026-11", balance=Decimal("1000.00"), net_contribution=Decimal("0.00"))
        upsert_investment_snapshot(investment_id=inv1, month="2026-12", balance=Decimal("1050.00"), net_contribution=Decimal("0.00"))
        upsert_investment_snapshot(investment_id=inv2, month="2026-12", balance=Decimal("500.00"), net_contribution=Decimal("0.00"))
        with db_session() as conn:
            inv_dash = compute_investments_dashboard(conn, "2026-12")
            self.assertGreater(float(inv_dash["total_balance"]), 1500.0)

        sim_price = simulate_debt_amortization(Decimal("50000"), Decimal("12"), 120, system="price", extra_amount=Decimal("5000"), mode="term")
        sim_sac = simulate_debt_amortization(Decimal("50000"), Decimal("12"), 120, system="sac", extra_amount=Decimal("5000"), mode="term")
        self.assertLess(int(sim_price["new_months"]), 120)
        self.assertGreater(float(sim_price["interest_saved"]), 0.0)
        self.assertLess(int(sim_sac["new_months"]), 120)
        self.assertGreater(float(sim_sac["interest_saved"]), 0.0)

        r = self.client.get("/financas/patrimonio?month=2026-12")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Conta Corrente", r.text)

    def test_02_attachments_security_and_roundtrip(self) -> None:
        with db_session() as conn:
            eid = int(
                conn.execute(
                    "INSERT INTO entries (kind, title, amount, due_day, category, owner, start_month) "
                    "VALUES ('expense', 'Garantia Geladeira', 2500.00, 15, 'Casa', 'couple', '2026-12')"
                ).lastrowid
            )

        bad_svg = self.client.post(
            "/attachments",
            data={"entity_type": "entry", "entity_id": str(eid), "month": "2026-12"},
            files={"file": ("xss.svg", b"<svg onload=alert(1)></svg>", "image/svg+xml")},
        )
        self.assertEqual(bad_svg.status_code, 422)

        bad_html = self.client.post(
            "/attachments",
            data={"entity_type": "entry", "entity_id": str(eid), "month": "2026-12"},
            files={"file": ("evil.html", b"<script>alert(1)</script>", "text/html")},
        )
        self.assertEqual(bad_html.status_code, 422)

        fake_pdf = self.client.post(
            "/attachments",
            data={"entity_type": "entry", "entity_id": str(eid), "month": "2026-12"},
            files={"file": ("fake.pdf", b"not a real pdf header", "application/pdf")},
        )
        self.assertEqual(fake_pdf.status_code, 422)

        too_big = self.client.post(
            "/attachments",
            data={"entity_type": "entry", "entity_id": str(eid), "month": "2026-12"},
            files={"file": ("big.pdf", b"%PDF-" + b"0" * (5 * 1024 * 1024 + 16), "application/pdf")},
        )
        self.assertEqual(too_big.status_code, 422)

        # Minimal valid 1x1 PNG
        png_bytes = bytes.fromhex(
            "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
            "0000000a49444154789c63000100000500010d0a2db40000000049454e44ae426082"
        )
        ok_png = self.client.post(
            "/attachments",
            data={"entity_type": "entry", "entity_id": str(eid), "month": "2026-12"},
            files={"file": ("../../nota_fiscal.png", png_bytes, "image/png")},
        )
        self.assertEqual(ok_png.status_code, 200)
        self.assertIn("nota_fiscal.png", ok_png.text)
        self.assertNotIn("../../", ok_png.text)

        with db_session() as conn:
            row = conn.execute("SELECT id FROM attachments LIMIT 1").fetchone()
            self.assertIsNotNone(row)
            att_id = int(row["id"])

        dl = self.client.get(f"/attachments/{att_id}")
        self.assertEqual(dl.status_code, 200)
        self.assertEqual(dl.headers.get("x-content-type-options"), "nosniff")
        self.assertIn("attachment", dl.headers.get("content-disposition", ""))

        de = self.client.delete(f"/attachments/{att_id}")
        self.assertEqual(de.status_code, 200)

    def test_03_intelligence_simulator_analytics_and_reports(self) -> None:
        with db_session() as conn:
            for offset in range(6, 0, -1):
                m = shift_month("2026-12", -offset)
                conn.execute(
                    "INSERT INTO entries (kind, title, amount, due_day, category, owner, start_month, end_month, is_recurring) "
                    "VALUES ('income', 'Salario', 8000.00, 5, 'Salario', 'p1', ?, ?, 1)",
                    (m, m),
                )
                conn.execute(
                    "INSERT INTO entries (kind, title, amount, due_day, category, owner, start_month, end_month, is_recurring) "
                    "VALUES ('expense', 'Mercado', 1000.00, 10, 'Mercado', 'couple', ?, ?, 1)",
                    (m, m),
                )
            conn.execute(
                "INSERT INTO entries (kind, title, amount, due_day, category, owner, start_month, end_month, is_recurring) "
                "VALUES ('income', 'Salario', 8000.00, 5, 'Salario', 'p1', '2026-12', '2026-12', 1)"
            )
            conn.execute(
                "INSERT INTO entries (kind, title, amount, due_day, category, owner, start_month, end_month, is_recurring) "
                "VALUES ('expense', 'Mercado', 1600.00, 10, 'Mercado', 'couple', '2026-12', '2026-12', 1)"
            )

            anomalies = detect_anomalies(conn, "2026-12")
            self.assertTrue(anomalies["has_sufficient_history"])
            self.assertGreaterEqual(len(anomalies["category_spikes"]), 1)

            health = compute_financial_health(conn, "2026-12")
            self.assertIn("score", health)
            self.assertGreaterEqual(health["score"], 0)

            sankey = build_sankey_svg(conn, "2026-12", 12)
            self.assertIn("nodes", sankey)

            hm = build_heatmap_365(conn, 2026)
            self.assertIn("cells", hm)

            cmp_res = compare_two_months(conn, "2026-11", "2026-12")
            self.assertIn("categories", cmp_res)

            retro = build_retrospective(conn, 2026)
            self.assertEqual(retro["year"], 2026)

        db_before = hashlib.sha256(config.DB_PATH.read_bytes()).hexdigest()
        sim = run_simulation("installment", {"title": "Sofa", "amount": "3000,00", "installments": "10"}, "2026-12")
        self.assertEqual(sim["scenario"], "installment")
        self.assertAlmostEqual(float(sim["monthly_parcel"]), 300.0, places=2)
        db_after = hashlib.sha256(config.DB_PATH.read_bytes()).hexdigest()
        self.assertEqual(db_before, db_after)

        html_month = render_standalone_html("2026-12", kind="month")
        self.assertIn("<svg", html_month)
        self.assertNotIn("https://", html_month)

        for url in ("/financas/analises?month=2026-12", "/financas/retrospectiva?year=2026", "/modal/simulator?month=2026-12", "/report/month.html?month=2026-12", "/report/year.html?year=2026"):
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200, f"Falhou em {url}")


if __name__ == "__main__":
    unittest.main()
