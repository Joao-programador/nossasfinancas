from __future__ import annotations

import pathlib
import tempfile
import unittest

from fastapi.testclient import TestClient

import app as myapp
from core import config
from repositories import connection as conn_repo
from repositories import migrations
from services import finance


class LifeModulesTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self._orig_db_path = config.DB_PATH
        config.DB_PATH = pathlib.Path(self._tmpdir.name) / "life_test.db"
        migrations.init_db()
        self.client = TestClient(myapp.app)

    def tearDown(self) -> None:
        config.DB_PATH = self._orig_db_path
        self._tmpdir.cleanup()

    def test_01_all_six_leaves_and_customization_render(self) -> None:
        for url in ("/", "/hoje", "/financas", "/compras", "/casa", "/planos", "/agenda", "/modal/customize"):
            r = self.client.get(url)
            self.assertEqual(r.status_code, 200, msg=f"Falha em {url}")

        # Customize title, tab label, paper style, accent palette and custom lists
        r_save = self.client.post(
            "/customize",
            data={
                "lbl_app_title": "Caderno de Ana e Beto",
                "lbl_app_subtitle": "vida boa juntos",
                "lbl_tab_compras": "Mercadinho",
                "partner1_name": "Ana",
                "partner2_name": "Beto",
                "lbl_couple_label": "Nós dois",
                "paper_style": "lined",
                "accent_palette": "matcha",
                "list_aisles": "Feira\nPadoca\nLimpeza",
                "list_rooms": "Cozinha\nVaranda Gourmet",
                "list_shopping_groups": "Roupas\nViagem",
                "list_provider_specialties": "Eletricista\nEncanador",
                "list_media_kinds": "Filme\nSérie",
            },
        )
        self.assertEqual(r_save.status_code, 200)
        r_hoje = self.client.get("/hoje")
        self.assertIn("Caderno de Ana e Beto", r_hoje.text)
        self.assertIn("Mercadinho", r_hoje.text)
        self.assertIn('data-paper="lined"', r_hoje.text)
        self.assertIn('data-accent="matcha"', r_hoje.text)

    def test_02_bridge_p1_mercado_checkout_and_shopping_to_entry(self) -> None:
        r_add = self.client.post("/compras/mercado", data={"name": "Azeite", "aisle": "Mercearia", "quantity_label": "1 un", "estimated_price": "40,00"})
        self.assertEqual(r_add.status_code, 200)
        with conn_repo.db_session() as conn:
            gid = conn.execute("SELECT id FROM grocery_items").fetchone()["id"]
        self.client.post(f"/compras/mercado/{gid}/toggle")
        r_chk = self.client.post("/compras/mercado/checkout", data={"total_override": "42,50", "start_month": "2026-12", "paid_by": "p1"})
        self.assertEqual(r_chk.status_code, 200)
        self.assertTrue(any(e["category"] == "Mercado" and e["amount"] == 42.5 for e in finance.build_workspace_context("2026-12")["entries"]))

        # Shopping item -> entry via from_shopping_id
        self.client.post("/compras/itens", data={"title": "Tênis", "group_kind": "Roupas", "owner": "p1", "urgency": "now", "estimated_price": "350,00"})
        with conn_repo.db_session() as conn:
            sid = conn.execute("SELECT id FROM shopping_items").fetchone()["id"]
        r_modal = self.client.get(f"/modal/entry/new?kind=expense&owner=p1&title=Tenis&amount=350,00&from_shopping_id={sid}")
        self.assertIn(f'value="{sid}"', r_modal.text)
        self.client.post("/entries", data={"kind": "expense", "title": "Tênis", "category": "Outros", "owner": "p1", "amount": "350,00", "due_day": "10", "start_month": "2026-12", "view_month": "2026-12", "from_shopping_id": str(sid)})
        with conn_repo.db_session() as conn:
            srow = conn.execute("SELECT status, linked_entry_id FROM shopping_items WHERE id = ?", (sid,)).fetchone()
        self.assertEqual(srow["status"], "bought")
        self.assertIsNotNone(srow["linked_entry_id"])

    def test_03_bridge_p2_repair_to_entry_and_task_rotation(self) -> None:
        self.client.post("/casa/prestadores", data={"name": "João Elétrica", "specialty": "Eletricista", "phone": "11999990000"})
        with conn_repo.db_session() as conn:
            pid = conn.execute("SELECT id FROM service_providers").fetchone()["id"]
        self.client.post("/casa/consertos", data={"title": "Trocar chuveiro", "room": "Banheiro", "urgency": "urgent", "estimated_cost": "180,00", "provider_id": str(pid)})
        with conn_repo.db_session() as conn:
            rid = conn.execute("SELECT id FROM house_repairs").fetchone()["id"]
        self.client.post("/entries", data={"kind": "expense", "title": "Trocar chuveiro", "category": "Moradia", "owner": "couple", "amount": "210,00", "due_day": "12", "start_month": "2026-12", "view_month": "2026-12", "from_repair_id": str(rid)})
        with conn_repo.db_session() as conn:
            rep = conn.execute("SELECT status, linked_entry_id FROM house_repairs WHERE id = ?", (rid,)).fetchone()
            prov = conn.execute("SELECT last_price FROM service_providers WHERE id = ?", (pid,)).fetchone()
        self.assertEqual(rep["status"], "done")
        self.assertIsNotNone(rep["linked_entry_id"])
        self.assertEqual(prov["last_price"], 210.0)

        # Task rotation
        self.client.post("/casa/tarefas", data={"title": "Banheiro", "room": "Banheiro", "frequency": "weekly", "assign_mode": "rotate", "current_assignee": "p1", "effort_minutes": "30"})
        with conn_repo.db_session() as conn:
            tid = conn.execute("SELECT id FROM house_tasks").fetchone()["id"]
        self.client.post(f"/casa/tarefas/{tid}/done")
        with conn_repo.db_session() as conn:
            t_after = conn.execute("SELECT current_assignee FROM house_tasks WHERE id = ?", (tid,)).fetchone()
        self.assertEqual(t_after["current_assignee"], "p2")

    def test_04_bridges_p3_p4_p5_and_universal_search(self) -> None:
        # P3: Important date -> gift in shopping_items
        self.client.post("/agenda/datas", data={"title": "Aniversário Mãe", "date_mmdd": "05-10", "kind": "birthday", "gift_budget": "150,00"})
        with conn_repo.db_session() as conn:
            did = conn.execute("SELECT id FROM important_dates").fetchone()["id"]
        r_p3 = self.client.post(f"/agenda/datas/{did}/to-gift")
        self.assertEqual(r_p3.status_code, 200)
        with conn_repo.db_session() as conn:
            gift = conn.execute("SELECT * FROM shopping_items WHERE linked_date_id = ?", (did,)).fetchone()
        self.assertIsNotNone(gift)

        # P4: Recipe -> grocery_items
        self.client.post("/planos/receitas", data={"title": "Macarrão ao sugo", "meal_kind": "dinner", "prep_minutes": "25", "ingredients_raw": "500g | Macarrão | Mercearia\n4 un | Tomate | Hortifrúti"})
        with conn_repo.db_session() as conn:
            rec_id = conn.execute("SELECT id FROM recipes").fetchone()["id"]
        r_p4 = self.client.post(f"/planos/receitas/{rec_id}/to-grocery", data={"selected_idx": ["0", "1"]})
        self.assertEqual(r_p4.status_code, 200)
        with conn_repo.db_session() as conn:
            cnt = conn.execute("SELECT COUNT(*) FROM grocery_items").fetchone()[0]
        self.assertEqual(cnt, 2)

        # P5: Date idea -> agenda_events
        self.client.post("/planos/passeios", data={"title": "Piquenique no parque", "cost_tier": "free", "weather": "sun", "duration": "half_day"})
        with conn_repo.db_session() as conn:
            idea_id = conn.execute("SELECT id FROM date_ideas").fetchone()["id"]
        r_p5 = self.client.post(f"/planos/passeios/{idea_id}/schedule", data={"planned_date": "2027-01-10", "event_time": "10:00"})
        self.assertEqual(r_p5.status_code, 200)
        with conn_repo.db_session() as conn:
            ev = conn.execute("SELECT * FROM agenda_events WHERE linked_date_idea_id = ?", (idea_id,)).fetchone()
        self.assertIsNotNone(ev)

        # Universal search finds across life modules
        r_search = self.client.get("/search?month=2026-12&q=piquenique")
        self.assertEqual(r_search.status_code, 200)
        self.assertIn("Piquenique no parque", r_search.text)


if __name__ == "__main__":
    unittest.main()
