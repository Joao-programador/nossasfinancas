from __future__ import annotations

import json
from typing import Any

DEFAULT_LABELS: dict[str, str] = {
    "app_title": "Nosso Caderninho",
    "app_subtitle": "a gente organiza juntinho, um mês de cada vez",
    "couple_label": "Casal",
    # Abas principais (6 folhas)
    "tab_today": "Hoje",
    "tab_financas": "Finanças",
    "tab_compras": "Compras",
    "tab_casa": "Casa",
    "tab_planos": "Planos",
    "tab_agenda": "Agenda",
    # Sub-abas
    "sub_fin_mes": "Mês",
    "sub_fin_fluxo": "Cartões & Fluxo",
    "sub_fin_patrimonio": "Patrimônio",
    "sub_fin_analises": "Análises & Memórias",
    "sub_comp_mercado": "Mercado",
    "sub_comp_precisamos": "Precisamos Comprar",
    "sub_comp_despensa": "Despensa & Medidas",
    "sub_casa_tarefas": "Tarefas & Rotina",
    "sub_casa_consertos": "Consertos & Manutenção",
    "sub_casa_cofre": "Pasta da Casa & Cofre",
    "sub_plan_passeios": "Passeios & Dates",
    "sub_plan_viagens": "Viagens & Projetos",
    "sub_plan_cozinha": "Cozinha & Cultura",
    "sub_ag_calendario": "Calendário",
    "sub_ag_datas": "Datas Importantes",
    "sub_ag_lembretes": "Lembretes & Combinados",
    # Seções e cartões
    "sec_canvas": "Canvas de fluxo do mês",
    "sec_pocket": "Quanto sobra no bolso de cada um?",
    "sec_categories": "Categorias e macrocategorias",
    "sec_goals": "Objetivos do casal",
    "sec_notes": "Caderno de cortes e ideias",
    "sec_history": "Evolução mês a mês",
    "sec_calendar": "Calendário do mês",
    "sec_fridge": "Mural da Geladeira",
    "sec_week": "Próximos 7 dias",
    "sec_fun_money": "Bolso livre sem explicação",
    # Rótulos de notas
    "note_cut": "Cortar",
    "note_adjust": "Revisar",
    "note_idea": "Ideia",
    "note_wish": "Desejo",
}

DEFAULT_LISTS: dict[str, list[str]] = {
    "aisles": [
        "Hortifrúti",
        "Padaria",
        "Açougue",
        "Frios",
        "Mercearia",
        "Bebidas",
        "Limpeza",
        "Higiene",
        "Farmácia",
        "Pet",
        "Outros",
    ],
    "rooms": [
        "Geral",
        "Cozinha",
        "Sala",
        "Quarto",
        "Banheiro",
        "Área de Serviço",
        "Varanda",
        "Escritório",
        "Carro / Moto",
    ],
    "shopping_groups": [
        "Roupas",
        "Casa",
        "Eletrônicos",
        "Presentes",
        "Saúde",
        "Outros",
    ],
    "provider_specialties": [
        "Eletricista",
        "Encanador",
        "Chaveiro",
        "Técnico de eletro",
        "Marceneiro",
        "Pintor",
        "Mecânico",
        "Costureira",
        "Veterinário",
        "Outros",
    ],
    "media_kinds": [
        "Filme",
        "Série",
        "Restaurante",
        "Livro",
        "Jogo",
        "Outro",
    ],
}

VALID_PAPER_STYLES = ("dots", "lined", "plain")
VALID_ACCENT_PALETTES = ("cherry", "matcha", "peony", "warm")


def parse_custom_labels(raw_json: str | None) -> dict[str, str]:
    labels = dict(DEFAULT_LABELS)
    if not raw_json:
        return labels
    try:
        parsed = json.loads(raw_json)
        if isinstance(parsed, dict):
            for key, default_val in DEFAULT_LABELS.items():
                val = parsed.get(key)
                if isinstance(val, str) and val.strip():
                    labels[key] = val.strip()[:60]
                else:
                    labels[key] = default_val
    except (ValueError, TypeError):
        pass
    return labels


def parse_custom_lists(raw_json: str | None) -> dict[str, list[str]]:
    lists = {k: list(v) for k, v in DEFAULT_LISTS.items()}
    if not raw_json:
        return lists
    try:
        parsed = json.loads(raw_json)
        if isinstance(parsed, dict):
            for key in DEFAULT_LISTS:
                val = parsed.get(key)
                if isinstance(val, list):
                    cleaned = []
                    seen = set()
                    for item in val:
                        s = str(item).strip()[:40]
                        if s and s.lower() not in seen:
                            cleaned.append(s)
                            seen.add(s.lower())
                    if cleaned:
                        lists[key] = cleaned
    except (ValueError, TypeError):
        pass
    return lists


def parse_list_text(raw_text: str | None, fallback: list[str]) -> list[str]:
    if raw_text is None:
        return list(fallback)
    items: list[str] = []
    seen: set[str] = set()
    for part in raw_text.replace("\r", "\n").replace(";", "\n").replace(",", "\n").split("\n"):
        s = part.strip()[:40]
        if s and s.lower() not in seen:
            items.append(s)
            seen.add(s.lower())
    return items or list(fallback)


def build_customization_context(settings: dict[str, Any] | None) -> dict[str, Any]:
    st = settings or {}
    paper = str(st.get("paper_style") or "dots").strip()
    if paper not in VALID_PAPER_STYLES:
        paper = "dots"
    accent = str(st.get("accent_palette") or "cherry").strip()
    if accent not in VALID_ACCENT_PALETTES:
        accent = "cherry"
    return {
        "labels": parse_custom_labels(st.get("custom_labels_json")),
        "custom_lists": parse_custom_lists(st.get("custom_lists_json")),
        "paper_style": paper,
        "accent_palette": accent,
    }
