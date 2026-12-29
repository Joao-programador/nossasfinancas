# ROADMAP.md

> Roadmap de milestones do projeto **Nossas Finanças** sob o fluxo `/gsd-python-workflow`.

## Concluídos

### M1: Fundação Single-Page e Canvas Visual
- **Status:** Concluído (`b9d0b82`)
- **Escopo entregue:** FastAPI + Jinja2 + HTMX + SQLite, Canvas 3 colunas com curvas SVG Bézier, divisão do casal, calendário mensal e exportação CSV.

### M2: Objetivos, Tema Cerejas, Tipografia Caderninho, GSAP e Performance
- **Status:** Concluído (`b9d0b82`)
- **Escopo entregue:** Seção `#objetivos` com snapshot mensal, tema Caderninho de Cerejas, `Kalam` + `DM Sans`, GSAP + ScrollTrigger e otimizações de performance.

### M3: Metas %, Conta Final no Bolso e Caderno de Cortes
- **Status:** Concluído (`b7f81d1`)
- **Escopo entregue:** Modal `Metas %` com soma ao vivo, cartões `#sobra-individual` e seção `#notas`.

### M4: Seção de Categorias e Macrocategorias
- **Status:** Concluído (`a1ea1fd`)
- **Escopo entregue:** Tabelas `macro_categories` e `categories`, renomeio propagado, exclusão segura e selo nos cards do Canvas.

### M5: Adequação ao GSD e Documentação Ampla
- **Status:** Concluído (`127f4b2`)
- **Escopo entregue:** Estrutura `.planning/`, `README.md`, `PRODUCT.md`, `ARCHITECTURE.md` e ampliação de `DESIGN.md`.

### M6: Correções Críticas, Segurança, Testes e Auditoria Visual
- **Status:** Concluído (29/12/2026)
- **Escopo entregue:**
  - Parser `Decimal` (`parse_brl_amount`), teto `100%` em todas as rotas, `end_month` no modal de lançamentos, erros `sqlite3.IntegrityError`, trava de objetivo guardado e proteção do rascunho livre de `#notas`.
  - Suporte a `FINANCAS_DB_PATH`, backups rotativos automáticos, middleware CSRF/Origin, CSP/headers de segurança e sanitização CSV.
  - Suíte `tests/test_app.py` (12 testes), `requirements.txt` pinado, `HX-Push-Url`, erros `422` inline, preservação de `<details>`, ARIA do calendário, contraste WCAG e auditoria visual multi-viewport (`1440px`, `1024px`, `820px`, `390px`, `320px`).

### M7: Recursos de Casal, Offline Completo e Modularização
- **Status:** Concluído (29/12/2026)
- **Escopo entregue:**
  - Migração versionada `PRAGMA user_version = 2` (unificando metas em `categories.target_pct`).
  - Valor realizado por mês (`actual_amount`), cartão de crédito e parcelas (`Nx`), `paid_by` + Pix de acerto rápido e divisão mensalizada (`month_settings`).
  - Evolução 6/12 meses em SVG (`#historico`), backup/restauração JSON, busca global (`/`), filtro por macrocategoria/status, reordenação de macros (`sort_order`), ritmo por prazo (`due_month`), edição/conversão em `#notas`, modo privacidade (`p`) e atalhos (`?`).
  - Vendorização completa em `static/vendor/` (100% offline) + `manifest.webmanifest`.
  - Modularização `core/`, `repositories/`, `services/`, `routers/`, `templates/macros/ui.html` e `app.py` enxuto.

## Próximos Milestones Planejáveis
- **M8 (Opcional):** Importação de extrato CSV/OFX de bancos e cartões com sugestão automática de categoria, além de metas sazonais/recorrentes com ajuste em lote.
