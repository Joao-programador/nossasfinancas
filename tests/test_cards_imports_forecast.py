from __future__ import annotations

import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import app as app_module
from core import config
from repositories.cards import create_card, get_statement
from repositories.connection import db_session
from repositories.entries import fetch_entry
from repositories.imports import fetch_import_batches
from repositories.migrations import init_db
from repositories.seasonal import compute_seasonal_summary, create_seasonal_event
from services.cards import (
    anticipate_installments,
    best_purchase_day,
    compute_cards_dashboard,
    pay_statement,
    route_purchase_to_invoice_month,
)
from services.forecast import build_cashflow_projection
from services.importers.csv_profiles import parse_csv
from services.importers.ofx_parser import parse_ofx
from services.importers.rule_engine import (
    calculate_installment_start_month,
    compute_import_hash,
    detect_installment,
)


class CardsImportsForecastTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self._orig_db = config.DB_PATH
        self._orig_att = config.ATTACHMENTS_DIR
        base = Path(self._tmp.name)
        config.DB_PATH = base / "test_s6_s7.db"
        config.ATTACHMENTS_DIR = base / "attachments"
        init_db()
        self.client = TestClient(app_module.app, headers={"Origin": "http://testserver"})

    def tearDown(self) -> None:
        config.DB_PATH = self._orig_db
        config.ATTACHMENTS_DIR = self._orig_att
        self._tmp.cleanup()

    def test_01_card_routing_limit_pay_and_anticipate(self) -> None:
        self.assertEqual(best_purchase_day(10), 11)
        self.assertEqual(route_purchase_to_invoice_month("2026-12-09", 10), "2026-12")
        self.assertEqual(route_purchase_to_invoice_month("2026-12-10", 10), "2027-01")
        self.assertEqual(route_purchase_to_invoice_month("2026-12-11", 10), "2027-01")

        card_id = create_card(name="Nubank Teste", closing_day=10, due_day=17, credit_limit=5000.0, owner="couple")
        with db_session() as conn:
            cur = conn.execute(
                """
                INSERT INTO entries (
                    kind, title, amount, due_day, category, owner,
                    start_month, end_month, is_recurring,
                    payment_method, card_name, card_id, installment_total
                ) VALUES ('expense', 'Notebook', 200.00, 17, 'Eletronicos', 'couple',
                          '2026-12', '2027-05', 1, 'card', 'Nubank Teste', ?, 6)
                """,
                (card_id,),
            )
            entry_id = int(cur.lastrowid)

        cards = compute_cards_dashboard("2026-12")
        self.assertEqual(len(cards), 1)
        self.assertAlmostEqual(float(cards[0]["invoice_total"]), 200.0, places=2)
        self.assertAlmostEqual(float(cards[0]["committed_total"]), 1200.0, places=2)
        self.assertAlmostEqual(float(cards[0]["available_limit"]), 3800.0, places=2)

        partial_res = pay_statement(card_id, "2026-12", paid_amount=Decimal("80.00"), partial=True)
        self.assertEqual(partial_res["status"], "partial")
        full_res = pay_statement(card_id, "2026-12", paid_amount=Decimal("200.00"), partial=False)
        self.assertEqual(full_res["status"], "paid")
        with db_session() as conn:
            stmt = get_statement(conn, card_id, "2026-12")
            self.assertIsNotNone(stmt)
            self.assertEqual(stmt["status"], "paid")

        ant = anticipate_installments(entry_id, "2027-01", discount_amount=Decimal("50.00"))
        self.assertGreater(float(ant["net_amount"]), 0.0)
        with db_session() as conn:
            entry = fetch_entry(conn, entry_id)
            self.assertEqual(entry["end_month"], "2027-01")
            self.assertIsNone(entry["installment_total"])

        r = self.client.get("/financas/fluxo?month=2026-12&days=90&scenario=real")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Nubank Teste", r.text)

    def test_02_seasonal_and_forecast_365d(self) -> None:
        create_seasonal_event(kind="expense", title="IPTU", annual_amount=Decimal("1200.00"), due_month_num=3, category="Moradia", owner="couple")
        with db_session() as conn:
            summary = compute_seasonal_summary(conn)
            self.assertAlmostEqual(float(summary["total_monthly_provision"]), 100.0, places=2)

            conn.execute(
                """
                INSERT INTO entries (kind, title, amount, due_day, category, owner, start_month, is_recurring)
                VALUES ('expense', 'Aluguel', 2000.00, 5, 'Moradia', 'couple', '2026-12', 1)
                """
            )
            conn.execute(
                """
                INSERT INTO entries (kind, title, amount, due_day, category, owner, start_month, is_recurring)
                VALUES ('income', 'Salario', 1000.00, 20, 'Salario', 'p1', '2026-12', 1)
                """
            )

        for horizon in (30, 90, 180, 365):
            proj = build_cashflow_projection(start_date=date(2026, 12, 1), days=horizon, scenario="fixed")
            self.assertEqual(len(proj["points"]), horizon)
            self.assertTrue(proj["below_zero"])

        chart = self.client.get("/fluxo/chart?month=2026-12&days=180&scenario=fixed")
        self.assertEqual(chart.status_code, 200)
        self.assertIn("<svg", chart.text)

    def test_03_importers_ofx_csv_rules_dedup_and_rollback(self) -> None:
        ofx_sample = (
            "OFXHEADER:100\nDATA:OFXSGML\n<OFX><BANKMSGSRSV1><STMTTRNRS><STMTRS><BANKTRANLIST>"
            "<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20261205120000<TRNAMT>-120.50<FITID>A1"
            "<MEMO>IFOOD*RESTAURANTE</STMTTRN>"
            "<STMTTRN><TRNTYPE>CREDIT<DTPOSTED>20261206120000<TRNAMT>500.00<FITID>A2"
            "<MEMO>PIX RECEBIDO</STMTTRN>"
            "</BANKTRANLIST></STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>"
        ).encode("cp1252")
        ofx_rows, ofx_warnings = parse_ofx(ofx_sample)
        self.assertEqual(ofx_warnings, [])
        self.assertEqual(len(ofx_rows), 2)

        csv_sample = "date,title,amount\n2026-12-08,LOJA X 03/10,150.00\n2026-12-09,FARMACIA,45.90\n".encode("utf-8")
        csv_profile, csv_rows, csv_warnings = parse_csv(csv_sample)
        self.assertEqual(len(csv_rows), 2)
        self.assertIn("nubank", csv_profile.lower())

        inst = detect_installment("LOJA X 03/10")
        self.assertEqual(inst, (3, 10))
        self.assertEqual(calculate_installment_start_month("2026-12", 3), "2026-10")
        self.assertIsNone(detect_installment("COMPRA EM 12/2026"))

        h1 = compute_import_hash("2026-12-08", Decimal("150.00"), "LOJA X 03/10", "Nubank")
        h2 = compute_import_hash("2026-12-08", Decimal("150.00"), "loja x 03/10", "Nubank")
        self.assertEqual(h1, h2)

        page = self.client.get("/financas/importar?month=2026-12")
        self.assertEqual(page.status_code, 200)

        r_rule = self.client.post(
            "/import-rules",
            data={"pattern": "IFOOD", "match_type": "contains", "category": "Delivery", "owner": "couple", "priority": "10", "month": "2026-12"},
        )
        self.assertEqual(r_rule.status_code, 200)

        r_bad_regex = self.client.post(
            "/import-rules",
            data={"pattern": "[abc", "match_type": "regex", "category": "Outros", "owner": "couple", "priority": "1", "month": "2026-12"},
        )
        self.assertEqual(r_bad_regex.status_code, 422)

        r_parse = self.client.post(
            "/imports/parse",
            data={"month": "2026-12", "default_owner": "couple"},
            files={"file": ("fatura.csv", csv_sample, "text/csv")},
        )
        self.assertEqual(r_parse.status_code, 200)
        self.assertIn("LOJA X 03/10", r_parse.text)

        r_commit = self.client.post(
            "/imports/commit",
            data={
                "target_month": "2026-12",
                "row_count": "1",
                "filename": "fatura.csv",
                "source_type": "csv",
                "target_label": csv_profile,
                "selected_0": "1",
                "kind_0": "expense",
                "title_0": "LOJA X 03/10",
                "amount_0": "150,00",
                "due_day_0": "8",
                "category_0": "Compras",
                "owner_0": "couple",
                "start_month_0": "2026-10",
                "installment_total_0": "10",
                "payment_method_0": "card",
                "import_hash_0": h1,
                "tx_date_0": "2026-12-08",
            },
        )
        self.assertEqual(r_commit.status_code, 200)
        with db_session() as conn:
            batches = fetch_import_batches(conn)
            self.assertEqual(len(batches), 1)
            batch_id = int(batches[0]["id"])

        r_del = self.client.delete(f"/imports/{batch_id}?month=2026-12")
        self.assertEqual(r_del.status_code, 200)
        with db_session() as conn:
            self.assertEqual(len(fetch_import_batches(conn)), 0)

    def test_04_batch_entry_actions(self) -> None:
        with db_session() as conn:
            c1 = int(
                conn.execute(
                    "INSERT INTO entries (kind, title, amount, due_day, category, owner, start_month, is_recurring) "
                    "VALUES ('expense', 'Luz', 100.00, 10, 'Moradia', 'couple', '2026-12', 1)"
                ).lastrowid
            )
            c2 = int(
                conn.execute(
                    "INSERT INTO entries (kind, title, amount, due_day, category, owner, start_month, is_recurring) "
                    "VALUES ('expense', 'Agua', 80.00, 12, 'Moradia', 'couple', '2026-12', 1)"
                ).lastrowid
            )

        r = self.client.post(
            "/entries/batch",
            data={"month": "2026-12", "action": "mark_done", "entry_ids": [str(c1), str(c2)]},
        )
        self.assertEqual(r.status_code, 200, r.text)

        r2 = self.client.post(
            "/entries/batch",
            data={"month": "2026-12", "action": "readjust_pct", "pct": "10", "entry_ids": [str(c1)]},
        )
        self.assertEqual(r2.status_code, 200)
        with db_session() as conn:
            e1 = fetch_entry(conn, c1)
            self.assertAlmostEqual(float(e1["amount"]), 110.0, places=2)


if __name__ == "__main__":
    unittest.main()
