from __future__ import annotations

import math
import pathlib
import random
import re
import sqlite3
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor, as_completed
from decimal import Decimal
from typing import Any

from fastapi.testclient import TestClient

import app as myapp
from core import config
from repositories import connection as conn_repo
from repositories import entries as entry_repo
from repositories import migrations
from repositories import notes as notes_repo
from services import finance, home_today
from services.formatting import parse_brl_amount, shift_month
from services.importers.csv_profiles import parse_csv
from services.importers.ofx_parser import parse_ofx
from services.importers.rule_engine import detect_installment
from services.quick_add import parse_quick_add

HEX_COLOR_RE = re.compile(r"^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
CSS_VAR_RE = re.compile(r"(--[a-zA-Z0-9_-]+)\s*:\s*([^;]+);")


def _extract_css_block_vars(css_text: str, selector: str) -> dict[str, str]:
    pattern = re.compile(re.escape(selector) + r"\s*\{([^}]*)\}", re.MULTILINE | re.DOTALL)
    tokens: dict[str, str] = {}
    for match in pattern.finditer(css_text):
        body = re.sub(r"/\*.*?\*/", "", match.group(1), flags=re.DOTALL)
        for var_match in CSS_VAR_RE.finditer(body):
            tokens[var_match.group(1).strip()] = var_match.group(2).strip()
    return tokens


def _parse_hex_rgb(raw: str) -> tuple[int, int, int] | None:
    value = (raw or "").strip()
    match = HEX_COLOR_RE.match(value)
    if not match:
        return None
    hex_str = match.group(1)
    if len(hex_str) == 3:
        hex_str = "".join(ch * 2 for ch in hex_str)
    return int(hex_str[0:2], 16), int(hex_str[2:4], 16), int(hex_str[4:6], 16)


def _relative_luminance(rgb: tuple[int, int, int]) -> float:
    channels: list[float] = []
    for c in rgb:
        s = c / 255.0
        channels.append(s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def _contrast_ratio(fg_hex: str, bg_hex: str) -> float:
    fg = _parse_hex_rgb(fg_hex)
    bg = _parse_hex_rgb(bg_hex)
    if fg is None or bg is None:
        raise ValueError(f"Cor invalida para contraste: fg={fg_hex!r}, bg={bg_hex!r}")
    l1 = _relative_luminance(fg)
    l2 = _relative_luminance(bg)
    lighter = max(l1, l2)
    darker = min(l1, l2)
    return (lighter + 0.05) / (darker + 0.05)


def _assert_no_non_finite(obj: Any, context: str) -> None:
    if isinstance(obj, Decimal):
        if not obj.is_finite():
            raise AssertionError(f"Decimal nao finito ({obj!r}) em {context}")
    elif isinstance(obj, float):
        if not math.isfinite(obj):
            raise AssertionError(f"Float nao finito ({obj!r}) em {context}")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _assert_no_non_finite(v, f"{context}[{k!r}]")
    elif isinstance(obj, (list, tuple)):
        for idx, item in enumerate(obj):
            _assert_no_non_finite(item, f"{context}[{idx}]")


class PerfConcurrencyTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self._orig_db_path = config.DB_PATH
        self._orig_attachments_dir = config.ATTACHMENTS_DIR
        tmp_root = pathlib.Path(self._tmpdir.name)
        config.DB_PATH = tmp_root / "perf_test.db"
        config.ATTACHMENTS_DIR = tmp_root / "attachments"
        config.ATTACHMENTS_DIR.mkdir(parents=True, exist_ok=True)

    def tearDown(self) -> None:
        config.DB_PATH = self._orig_db_path
        config.ATTACHMENTS_DIR = self._orig_attachments_dir
        self._tmpdir.cleanup()

    def test_01_sqlite_wal_concurrency(self) -> None:
        migrations.init_db()
        with conn_repo.db_session() as conn:
            journal_mode = str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower()
            quick_init = str(conn.execute("PRAGMA quick_check").fetchone()[0]).lower()
        self.assertEqual(quick_init, "ok")
        if not config.is_onedrive_path(config.DB_PATH):
            self.assertEqual(journal_mode, "wal", f"Esperado WAL fora do OneDrive, obtido {journal_mode}")

        entry_writers = 2
        note_writers = 2
        entry_iters = 15
        note_iters = 15
        reader_iters = 20

        barrier = threading.Barrier(6)
        errors: list[tuple[str, BaseException]] = []
        err_lock = threading.Lock()

        def _record(worker: str, exc: BaseException) -> None:
            with err_lock:
                errors.append((worker, exc))

        def _entry_writer(wid: int) -> int:
            created = 0
            try:
                barrier.wait(timeout=10)
                for i in range(entry_iters):
                    entry_repo.create_entry(
                        kind="expense" if (i % 3 != 0) else "income",
                        title=f"Conc Entry W{wid}-{i}",
                        category="Mercado" if (i % 3 != 0) else "Extra",
                        owner="couple" if (i % 2 == 0) else "p1",
                        amount=10.50 + i,
                        due_day=(i % 28) + 1,
                        is_recurring=False,
                        start_month="2026-12",
                    )
                    created += 1
            except BaseException as exc:
                _record(f"entry_writer_{wid}", exc)
            return created

        def _note_writer(wid: int) -> int:
            created = 0
            try:
                barrier.wait(timeout=10)
                for i in range(note_iters):
                    notes_repo.create_note(
                        text=f"Conc Note W{wid}-{i}",
                        kind="idea",
                        estimated_saving=float(5 + i),
                        owner="couple",
                    )
                    created += 1
            except BaseException as exc:
                _record(f"note_writer_{wid}", exc)
            return created

        def _reader(rid: int, mode: str) -> int:
            reads = 0
            try:
                barrier.wait(timeout=10)
                for _ in range(reader_iters):
                    if mode == "financas":
                        ctx = finance.build_workspace_context("2026-12")
                        self.assertIn("entries", ctx)
                    else:
                        ctx = home_today.build_today_context()
                        self.assertIn("today_iso", ctx)
                    reads += 1
            except BaseException as exc:
                _record(f"reader_{rid}_{mode}", exc)
            return reads

        with ThreadPoolExecutor(max_workers=6) as pool:
            futures = [
                pool.submit(_entry_writer, 1),
                pool.submit(_entry_writer, 2),
                pool.submit(_note_writer, 1),
                pool.submit(_note_writer, 2),
                pool.submit(_reader, 1, "financas"),
                pool.submit(_reader, 2, "hoje"),
            ]
            results = [f.result() for f in as_completed(futures)]

        self.assertEqual(
            errors,
            [],
            f"Erros em concorrencia SQLite ({len(errors)}): "
            + "; ".join(f"{w}: {type(e).__name__}: {e}" for w, e in errors),
        )
        self.assertEqual(len(results), 6)

        with conn_repo.db_session() as conn:
            quick_final = str(conn.execute("PRAGMA quick_check").fetchone()[0]).lower()
            entry_count = int(conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0])
            note_count = int(conn.execute("SELECT COUNT(*) FROM notes_plan").fetchone()[0])

        self.assertEqual(quick_final, "ok")
        self.assertEqual(entry_count, entry_writers * entry_iters)
        self.assertEqual(note_count, note_writers * note_iters)

    def test_02_parser_fuzzing(self) -> None:
        rng = random.Random(20261229)
        settings = {"partner1_name": "Ana", "partner2_name": "Beto"}
        categories = ["Moradia", "Mercado", "Transporte", "Saude", "Lazer", "Outros"]
        card_names = ["Nubank", "Inter Gold", "C6 Carbon"]

        static_samples = [
            "",
            "   ",
            "\t\n\r",
            "0",
            "-0",
            "+0",
            "0,00",
            "-10,50",
            "++--12,34",
            "--R$ 50,00",
            "R$ 1.2.3,4,5",
            "1..234,,56",
            "1,234,567.89",
            "1.234.567,89",
            "NaN",
            "nan",
            "-NaN",
            "Inf",
            "inf",
            "-inf",
            "Infinity",
            "1e309",
            "1e-9",
            "9" * 200,
            "1." + "9" * 100,
            "R$ " + "\u00a0" * 5 + "42,10",
            "\u202e100,00\u202c",
            "\u200b\u200c\u200d99,99",
            "a\u0301\u0302\u0303 123,45",
            "compra " + "x" * 10000,
            "(a+)+$" * 20,
            "parc 1/0",
            "parc 0/0",
            "parc 99999/99999",
            "dia 99 10x 45,90 Nubank",
            "nota: " + "z" * 5000,
            "mercado: arroz 10x dia 31",
            "+ 1000000000000000",
            "foo/bar 12/12 0/12 13/12 1/1 2/48 3/49",
            "compra em 12/05 R$ 50",
            "Parcela: 02 de 10",
            "12/10",
            "10/10",
            "\x00\x01\x02\x03",
        ]

        alphabet = (
            "abcxyzABCXYZ0123456789.,;:-+*/()[]{}<>\"' \t\n"
            "R$xX/de\u00a0\u200b\u202e\u0301çãéõ"
        )
        fuzz_samples = list(static_samples)
        for _ in range(180):
            length = rng.randint(0, 80)
            fuzz_samples.append("".join(rng.choice(alphabet) for _ in range(length)))
        # Payloads longos deterministicos para checar regex backtracking / memoria
        fuzz_samples.append("parc " + "1" * 300 + "/" + "2" * 300)
        fuzz_samples.append("12" * 500 + "x " + "9" * 400)
        fuzz_samples.append("a" * 5000 + "!")

        for idx, sample in enumerate(fuzz_samples):
            res_amt = parse_brl_amount(sample, allow_zero=(idx % 2 == 0))
            _assert_no_non_finite(res_amt, f"parse_brl_amount[{idx}]")

            res_qa = parse_quick_add(
                sample,
                settings=settings,
                categories=categories,
                card_names=card_names,
                month="2026-12",
                today_iso="2026-12-15",
                force_target="auto",
            )
            _assert_no_non_finite(res_qa, f"parse_quick_add[{idx}]")

            res_inst = detect_installment(sample)
            if res_inst is not None:
                self.assertEqual(len(res_inst), 2)
                self.assertLessEqual(res_inst[0], res_inst[1])

        csv_payloads: list[bytes] = [
            b"",
            b"   \n\n",
            b"somente,uma,linha,sem,header\n1,2,3,4,5\n",
            b"2026-12-01;Cafe;12,50\n2026-12-02;Almoco;-35,00\n",
            b"data;descricao;valor\n01/12/2026;Teste;NaN\n02/12/2026;Teste2;Inf\n03/12/2026;Teste3;1e309\n",
            b"data;descricao;valor\n31/02/2026;Data ruim;10,00\n99/99/9999;Data ruim 2;--50,00\n",
            b"data,descricao,valor\n01/12/2026,\"" + b"A" * 5000 + b"\",(123.45)\n",
            b"data\tdescricao\tvalor\n01/12/2026\tTab\tR$ 1.234,56 D\n",
            "data;descricao;valor\n01/12/2026;Pão de açúcar;-18,90\n".encode("cp1252"),
            b"\xff\xfe\x00\x01;;;\n\x80\x81\x82;x;y\n",
        ]
        for _ in range(30):
            raw = bytes(rng.getrandbits(8) for _ in range(rng.randint(0, 256)))
            csv_payloads.append(raw)

        for idx, payload in enumerate(csv_payloads):
            profile, items, warnings = parse_csv(payload, fallback_month="2026-12")
            self.assertIsInstance(profile, str)
            self.assertIsInstance(items, list)
            self.assertIsInstance(warnings, list)
            _assert_no_non_finite(items, f"parse_csv[{idx}]")

        ofx_payloads: list[bytes] = [
            b"",
            b"OFXHEADER:100\nCHARSET:1252\n<OFX>",
            b"<STMTTRN><TRNAMT>NaN<DTPOSTED>20261201<MEMO>Bad</STMTTRN>",
            b"<STMTTRN><TRNAMT>Infinity<DTPOSTED>20261201<MEMO>BadInf</STMTTRN>",
            b"<STMTTRN><TRNAMT>-1e309<DTPOSTED>20261201<MEMO>Exp</STMTTRN>",
            b"<STMTTRN><TRNAMT>--++12,34<DTPOSTED>20261201<MEMO>Signs</STMTTRN>",
            b"<STMTTRN><TRNAMT>-45.90<DTPOSTED>20261299<MEMO>BadDate</STMTTRN>",
            b"<STMTTRN><TRNAMT>-45.90<DTPOSTED>20261201<MEMO>" + b"M" * 4000,
            b"<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20261201<TRNAMT>-10.00<FITID>1<MEMO>Trunc",
            b"<OFX><BANKTRANLIST><STMTTRN><TRNAMT>-20,00<DTPOSTED>20261201<NAME>Padaria<MEMO>Pao\n"
            b"<STMTTRN><TRNAMT>100.00<DTPOSTED>20261202<NAME>Pix",
            b"CHARSET:1252\n<STMTTRN><TRNAMT>-12.50<DTPOSTED>20261201<MEMO>Caf\xe9</STMTTRN>",
            b"<STMTTRN>" * 200,
        ]
        for _ in range(30):
            raw = bytes(rng.getrandbits(8) for _ in range(rng.randint(0, 256)))
            ofx_payloads.append(raw)

        for idx, payload in enumerate(ofx_payloads):
            items, warnings = parse_ofx(payload)
            self.assertIsInstance(items, list)
            self.assertIsInstance(warnings, list)
            _assert_no_non_finite(items, f"parse_ofx[{idx}]")

    def test_03_wcag_aa_contrast_matrix(self) -> None:
        app_css = (config.STATIC_DIR / "app.css").read_text(encoding="utf-8")
        vida_css = (config.STATIC_DIR / "vida.css").read_text(encoding="utf-8")

        root_vars = _extract_css_block_vars(app_css, ":root")
        root_vars.update(_extract_css_block_vars(vida_css, ":root"))
        self.assertIn("--bg-canvas", root_vars)
        self.assertIn("--surface", root_vars)

        themes: dict[str, tuple[dict[str, str], str]] = {
            "cherry": (dict(root_vars), "#ffffff"),
            "matcha": ({**root_vars, **_extract_css_block_vars(vida_css, 'html[data-accent="matcha"]')}, "#ffffff"),
            "peony": ({**root_vars, **_extract_css_block_vars(vida_css, 'html[data-accent="peony"]')}, "#ffffff"),
            "warm": ({**root_vars, **_extract_css_block_vars(vida_css, 'html[data-accent="warm"]')}, "#ffffff"),
            "lamp": ({**root_vars, **_extract_css_block_vars(vida_css, 'html[data-theme="lamp"]')}, "#1d1417"),
        }

        pairs: list[tuple[str, str]] = [
            ("--ink", "--bg-canvas"),
            ("--ink", "--surface"),
            ("--ink", "--surface-soft"),
            ("--ink", "--surface-tint"),
            ("--ink-muted", "--bg-canvas"),
            ("--ink-muted", "--surface"),
            ("--ink-muted", "--surface-soft"),
            ("--rose", "--surface"),
            ("--rose", "--rose-tint"),
            ("--rose-dark", "--surface"),
            ("--rose-dark", "--rose-tint"),
            ("--green", "--surface"),
            ("--green", "--green-tint"),
            ("--green-dark", "--surface"),
            ("--green-dark", "--green-tint"),
            ("--red", "--surface"),
            ("--red", "--red-tint"),
            ("--red-dark", "--surface"),
            ("--red-dark", "--red-tint"),
            ("--amber", "--surface"),
            ("--amber", "--amber-tint"),
            ("--amber-dark", "--surface"),
            ("--amber-dark", "--amber-tint"),
        ]

        failures: list[str] = []
        for theme_name, (tokens, btn_fg) in themes.items():
            for fg_var, bg_var in pairs:
                fg = tokens.get(fg_var, "")
                bg = tokens.get(bg_var, "")
                if not fg or not bg:
                    failures.append(f"{theme_name} | {fg_var}/{bg_var} | token ausente ({fg!r}/{bg!r})")
                    continue
                ratio = _contrast_ratio(fg, bg)
                if ratio < 4.5:
                    failures.append(f"{theme_name} | {fg_var} on {bg_var} | {fg} vs {bg} | {ratio:.2f}:1 (< 4.5:1)")

            for btn_bg_var in ("--rose", "--green", "--red"):
                bg = tokens.get(btn_bg_var, "")
                if not bg:
                    failures.append(f"{theme_name} | btn_fg/{btn_bg_var} | token ausente")
                    continue
                ratio = _contrast_ratio(btn_fg, bg)
                if ratio < 4.5:
                    failures.append(f"{theme_name} | btn_fg on {btn_bg_var} | {btn_fg} vs {bg} | {ratio:.2f}:1 (< 4.5:1)")

        if failures:
            report = "\n".join(failures)
            self.fail(f"Falhas de contraste WCAG AA ({len(failures)}):\n{report}")

    def test_04_migrations_v0_and_v2_to_v6(self) -> None:
        # Subcaso A: DB sintetico legado v0 (sem user_version, apenas entries minima)
        v0_path = pathlib.Path(self._tmpdir.name) / "legacy_v0.db"
        conn = sqlite3.connect(v0_path)
        conn.execute(
            """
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
                notes TEXT NOT NULL DEFAULT ''
            )
            """
        )
        conn.execute(
            """
            INSERT INTO entries (kind, title, category, owner, amount, due_day, is_recurring, start_month, notes)
            VALUES
                ('income', 'Salario Legado', 'Salario', 'p1', 5000.00, 5, 1, '2025-01', 'v0 income'),
                ('expense', 'Aluguel Legado', 'Moradia', 'couple', 2200.00, 10, 1, '2025-01', 'v0 expense')
            """
        )
        conn.commit()
        conn.close()

        config.DB_PATH = v0_path
        migrations.init_db()
        with conn_repo.db_session() as c:
            ver_v0 = int(c.execute("PRAGMA user_version").fetchone()[0])
            rows_v0 = c.execute("SELECT title, amount, category FROM entries ORDER BY id").fetchall()
            tables_v0 = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            quick_v0 = str(c.execute("PRAGMA quick_check").fetchone()[0]).lower()
        self.assertEqual(ver_v0, 6)
        self.assertEqual(quick_v0, "ok")
        self.assertEqual(len(rows_v0), 2)
        self.assertEqual(rows_v0[0]["title"], "Salario Legado")
        self.assertEqual(rows_v0[1]["amount"], 2200.0)
        self.assertIn("credit_cards", tables_v0)
        self.assertIn("settlements", tables_v0)
        self.assertIn("grocery_items", tables_v0)

        # Subcaso B: DB sintetico v2 com dados completos e backfill card_name -> credit_cards
        v2_path = pathlib.Path(self._tmpdir.name) / "legacy_v2.db"
        conn2 = sqlite3.connect(v2_path)
        conn2.executescript(
            """
            CREATE TABLE settings (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                partner1_name TEXT NOT NULL DEFAULT 'Voce',
                partner2_name TEXT NOT NULL DEFAULT 'Namorada',
                split_mode TEXT NOT NULL DEFAULT 'proportional',
                custom_p1_pct REAL NOT NULL DEFAULT 50.0,
                goals_target_pct REAL NOT NULL DEFAULT 0.0,
                free_notes TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE macro_categories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                target_pct REAL NOT NULL DEFAULT 0.0,
                color_key TEXT NOT NULL DEFAULT 'rose',
                includes_goals INTEGER NOT NULL DEFAULT 0,
                sort_order INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE categories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                macro_id INTEGER,
                target_pct REAL NOT NULL DEFAULT 0.0,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE notes_plan (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                text TEXT NOT NULL,
                kind TEXT NOT NULL DEFAULT 'cut',
                estimated_saving REAL,
                owner TEXT NOT NULL DEFAULT 'couple',
                is_done INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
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
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                payment_method TEXT NOT NULL DEFAULT 'normal',
                card_name TEXT NOT NULL DEFAULT '',
                installment_total INTEGER,
                default_paid_by TEXT
            );
            CREATE TABLE entry_months (
                entry_id INTEGER NOT NULL,
                month TEXT NOT NULL,
                is_done INTEGER NOT NULL DEFAULT 0,
                is_skipped INTEGER NOT NULL DEFAULT 0,
                actual_amount REAL,
                paid_by TEXT,
                PRIMARY KEY (entry_id, month)
            );
            CREATE TABLE goals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                target_amount REAL NOT NULL,
                saved_amount REAL NOT NULL DEFAULT 0.0,
                monthly_planned REAL NOT NULL DEFAULT 0.0,
                owner TEXT NOT NULL DEFAULT 'couple',
                due_month TEXT,
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE goal_months (
                goal_id INTEGER NOT NULL,
                month TEXT NOT NULL,
                planned_amount REAL,
                is_contributed INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (goal_id, month)
            );
            CREATE TABLE month_settings (
                month TEXT PRIMARY KEY,
                split_mode TEXT NOT NULL,
                custom_p1_pct REAL NOT NULL,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            INSERT INTO settings (id, partner1_name, partner2_name, split_mode, custom_p1_pct, goals_target_pct, free_notes)
            VALUES (1, 'Lia', 'Caio', 'equal', 50.0, 15.0, 'Nota v2');
            INSERT INTO categories (name, target_pct) VALUES ('Mercado', 20.0), ('Viagens', 10.0);
            INSERT INTO goals (title, target_amount, saved_amount, monthly_planned, owner, due_month)
            VALUES ('Reserva', 30000.0, 12000.0, 1000.0, 'couple', '2027-12');
            INSERT INTO notes_plan (text, kind, estimated_saving, owner, is_done)
            VALUES ('Revisar streaming', 'cut', 45.0, 'couple', 0);
            INSERT INTO entries (kind, title, category, owner, amount, due_day, is_recurring, start_month, payment_method, card_name, installment_total)
            VALUES
                ('expense', 'Supermercado', 'Mercado', 'couple', 800.0, 15, 0, '2026-10', 'card', 'Nubank Azul', NULL),
                ('expense', 'Notebook', 'Viagens', 'p1', 350.0, 20, 1, '2026-08', 'card', 'Inter Gold', 10),
                ('income', 'Freela', 'Extra', 'p2', 1800.0, 5, 0, '2026-10', 'normal', '', NULL);
            PRAGMA user_version = 2;
            """
        )
        conn2.commit()
        conn2.close()

        config.DB_PATH = v2_path
        migrations.init_db()
        with conn_repo.db_session() as c:
            ver_v2 = int(c.execute("PRAGMA user_version").fetchone()[0])
            quick_v2 = str(c.execute("PRAGMA quick_check").fetchone()[0]).lower()
            srow = c.execute("SELECT partner1_name, partner2_name, free_notes FROM settings WHERE id = 1").fetchone()
            grow = c.execute("SELECT title, saved_amount FROM goals").fetchall()
            nrow = c.execute("SELECT text, estimated_saving FROM notes_plan").fetchall()
            crows = c.execute("SELECT name FROM categories WHERE name IN ('Mercado', 'Viagens')").fetchall()
            cards = {
                r["name"]: int(r["id"])
                for r in c.execute("SELECT id, name FROM credit_cards").fetchall()
            }
            card_entries = c.execute(
                "SELECT title, card_name, card_id FROM entries WHERE payment_method = 'card' ORDER BY id"
            ).fetchall()

        self.assertEqual(ver_v2, 6)
        self.assertEqual(quick_v2, "ok")
        self.assertEqual(srow["partner1_name"], "Lia")
        self.assertEqual(srow["partner2_name"], "Caio")
        self.assertEqual(srow["free_notes"], "Nota v2")
        self.assertEqual(len(grow), 1)
        self.assertEqual(grow[0]["title"], "Reserva")
        self.assertEqual(grow[0]["saved_amount"], 12000.0)
        self.assertEqual(len(nrow), 1)
        self.assertEqual(nrow[0]["text"], "Revisar streaming")
        self.assertEqual(len(crows), 2)
        self.assertIn("Nubank Azul", cards)
        self.assertIn("Inter Gold", cards)
        self.assertEqual(len(card_entries), 2)
        for ce in card_entries:
            self.assertIsNotNone(ce["card_id"], f"card_id nulo apos backfill em {ce['title']}")
            self.assertEqual(int(ce["card_id"]), cards[ce["card_name"]])

    def test_05_benchmark_5000_entries_60_months(self) -> None:
        migrations.init_db()
        rng = random.Random(42)
        months = [shift_month("2022-01", i) for i in range(60)]
        self.assertEqual(months[0], "2022-01")
        self.assertEqual(months[-1], "2026-12")

        macro_names = [
            ("Essenciais", 50.0, "green", 0),
            ("Qualidade de vida", 20.0, "rose", 0),
            ("Projetos", 10.0, "rose", 0),
            ("Saude e bem-estar", 10.0, "green", 0),
            ("Reserva", 10.0, "green", 1),
        ]
        cat_names = [f"Categoria {i:02d}" for i in range(1, 21)]

        with conn_repo.db_session() as conn:
            macro_ids: list[int] = []
            for order_idx, (mname, pct, color, inc_goals) in enumerate(macro_names):
                cur = conn.execute(
                    "INSERT INTO macro_categories (name, target_pct, color_key, includes_goals, sort_order) VALUES (?, ?, ?, ?, ?)",
                    (mname, pct, color, inc_goals, order_idx),
                )
                macro_ids.append(int(cur.lastrowid))

            cat_ids: list[int] = []
            for i, cname in enumerate(cat_names):
                cur = conn.execute(
                    "INSERT INTO categories (name, macro_id, target_pct) VALUES (?, ?, ?)",
                    (cname, macro_ids[i % len(macro_ids)], 5.0),
                )
                cat_ids.append(int(cur.lastrowid))

            goal_ids: list[int] = []
            for g in range(1, 9):
                cur = conn.execute(
                    """
                    INSERT INTO goals (title, target_amount, saved_amount, monthly_planned, owner, due_month)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (f"Objetivo {g}", 5000.0 * g, 1200.0 * g, 350.0 + g * 20, "couple", "2027-12"),
                )
                goal_ids.append(int(cur.lastrowid))

            conn.executemany(
                "INSERT INTO goal_months (goal_id, month, planned_amount, is_contributed) VALUES (?, ?, ?, ?)",
                [(gid, "2026-12", 400.0, 1 if gid % 2 == 0 else 0) for gid in goal_ids],
            )

            entry_rows: list[tuple[Any, ...]] = []
            for i in range(5000):
                month = months[i % 60]
                is_income = (i % 10 == 0)
                kind = "income" if is_income else "expense"
                cat_idx = i % 20
                cat_name = "Salario" if is_income else cat_names[cat_idx]
                cat_id = None if is_income else cat_ids[cat_idx]
                owner = ("p1", "p2", "couple")[i % 3]
                amount = round(rng.uniform(35.0, 950.0) if not is_income else rng.uniform(1500.0, 7000.0), 2)
                due_day = (i % 28) + 1
                is_rec = 1 if (i % 12 == 0 and month >= "2026-01") else 0
                pay_method = "card" if (not is_income and i % 4 == 0) else "normal"
                card_name = "Nubank" if pay_method == "card" else ""
                entry_rows.append(
                    (
                        kind,
                        f"Lanc {i:04d}",
                        cat_name,
                        cat_id,
                        owner,
                        amount,
                        due_day,
                        is_rec,
                        month,
                        None,
                        "",
                        pay_method,
                        card_name,
                        None,
                    )
                )

            conn.executemany(
                """
                INSERT INTO entries (
                    kind, title, category, category_id, owner, amount, due_day,
                    is_recurring, start_month, end_month, notes, payment_method, card_name, installment_total
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                entry_rows,
            )

            # Marca parte dos lancamentos de 2026-12 como feitos
            dec_ids = [
                int(r[0])
                for r in conn.execute("SELECT id FROM entries WHERE start_month = '2026-12' LIMIT 40").fetchall()
            ]
            conn.executemany(
                "INSERT OR IGNORE INTO entry_months (entry_id, month, is_done, is_skipped) VALUES (?, '2026-12', 1, 0)",
                [(eid,) for eid in dec_ids],
            )

            # Popula Compras, Casa, Planos e Agenda
            conn.executemany(
                "INSERT INTO grocery_items (name, aisle, quantity_label, estimated_price, in_cart, added_by) VALUES (?, ?, ?, ?, ?, ?)",
                [(f"Item Mercado {i}", "Mercearia", "1 un", 12.5 + i, i % 2, "couple") for i in range(15)],
            )
            conn.executemany(
                "INSERT INTO shopping_items (title, group_kind, owner, urgency, estimated_price, status) VALUES (?, ?, ?, ?, ?, 'pending')",
                [(f"Compra {i}", "Casa", "couple", "soon", 90.0 + i * 10) for i in range(10)],
            )
            conn.executemany(
                "INSERT INTO pantry_items (name, aisle, stock_level) VALUES (?, 'Mercearia', ?)",
                [(f"Despensa {i}", "low" if i % 3 == 0 else "ok") for i in range(10)],
            )
            conn.executemany(
                "INSERT INTO house_tasks (title, room, frequency, assign_mode, current_assignee, effort_minutes, next_due_date, is_active) VALUES (?, ?, 'weekly', 'rotate', 'p1', 20, '2026-12-20', 1)",
                [(f"Tarefa Casa {i}", "Sala") for i in range(10)],
            )
            conn.executemany(
                "INSERT INTO house_repairs (title, room, urgency, status, estimated_cost) VALUES (?, 'Cozinha', 'month', 'open', ?)",
                [(f"Conserto {i}", 150.0 + i * 25) for i in range(5)],
            )
            conn.executemany(
                "INSERT INTO date_ideas (title, cost_tier, weather, duration, estimated_cost, status) VALUES (?, 'low', 'any', 'half_day', ?, 'idea')",
                [(f"Passeio {i}", 80.0 + i * 10) for i in range(8)],
            )
            conn.executemany(
                "INSERT INTO trips (title, kind, start_date, end_date, budget_total, status) VALUES (?, 'trip', '2027-01-10', '2027-01-15', ?, 'planning')",
                [(f"Viagem {i}", 2500.0 + i * 500) for i in range(3)],
            )
            conn.executemany(
                "INSERT INTO recipes (title, meal_kind, prep_minutes, ingredients_json, is_favorite) VALUES (?, 'dinner', 30, '[]', ?)",
                [(f"Receita {i}", i % 2) for i in range(6)],
            )
            conn.executemany(
                "INSERT INTO agenda_events (title, event_date, event_time, owner, category) VALUES (?, ?, '19:00', 'couple', 'personal')",
                [(f"Evento {i}", f"2026-12-{(i % 28) + 1:02d}") for i in range(10)],
            )
            conn.executemany(
                "INSERT INTO important_dates (title, date_mmdd, kind, owner, remind_days_before, is_annual, gift_budget) VALUES (?, ?, 'birthday', 'couple', 15, 1, 150.0)",
                [(f"Data Especial {i}", f"12-{(i % 28) + 1:02d}") for i in range(6)],
            )
            conn.executemany(
                "INSERT INTO couple_reminders (text, owner, due_date, is_pinned, is_done, priority) VALUES (?, 'couple', '2026-12-20', ?, 0, 'normal')",
                [(f"Lembrete {i}", 1 if i == 0 else 0) for i in range(8)],
            )

        client = TestClient(myapp.app)
        # Warmup
        rw_fin = client.get("/financas?month=2026-12")
        self.assertEqual(rw_fin.status_code, 200)
        rw_hoje = client.get("/hoje")
        self.assertEqual(rw_hoje.status_code, 200)

        fin_times_ms: list[float] = []
        for _ in range(5):
            t0 = time.perf_counter()
            r = client.get("/financas?month=2026-12")
            fin_times_ms.append((time.perf_counter() - t0) * 1000.0)
            self.assertEqual(r.status_code, 200)

        hoje_times_ms: list[float] = []
        for _ in range(5):
            t0 = time.perf_counter()
            r = client.get("/hoje")
            hoje_times_ms.append((time.perf_counter() - t0) * 1000.0)
            self.assertEqual(r.status_code, 200)

        fin_avg = sum(fin_times_ms) / len(fin_times_ms)
        hoje_avg = sum(hoje_times_ms) / len(hoje_times_ms)

        print(
            f"\n[BENCHMARK 5k/60m] /financas?month=2026-12 avg={fin_avg:.2f}ms "
            f"samples={[round(x, 2) for x in fin_times_ms]}"
        )
        print(
            f"[BENCHMARK 5k/60m] /hoje avg={hoje_avg:.2f}ms "
            f"samples={[round(x, 2) for x in hoje_times_ms]}"
        )
        if fin_avg > 150.0:
            print(f"[AVISO GARGALO] /financas?month=2026-12 acima de 150ms: {fin_avg:.2f}ms")
        if hoje_avg > 150.0:
            print(f"[AVISO GARGALO] /hoje acima de 150ms: {hoje_avg:.2f}ms")

        self.assertLess(fin_avg, 500.0, f"/financas?month=2026-12 excedeu guarda dura de 500ms: {fin_avg:.2f}ms")
        self.assertLess(hoje_avg, 500.0, f"/hoje excedeu guarda dura de 500ms: {hoje_avg:.2f}ms")


if __name__ == "__main__":
    unittest.main()
