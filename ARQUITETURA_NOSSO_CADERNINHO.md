# ARQUITETURA_NOSSO_CADERNINHO.md: Especificação Completa para Execução por Agentes

Blueprint arquitetural, funcional, visual e de banco de dados para evoluir o **Nossas Finanças** (base: commit `ca053e6`, SQLite `v2`, 46 rotas, 12 testes) para o **Nosso Caderninho**: uma interface local, calma e integrada para governar todos os aspectos da vida de um casal que mora junto (**Hoje**, **Finanças**, **Compras**, **Casa**, **Planos** e **Agenda**).

Este documento foi desenhado como **fonte única de verdade executável** para que agentes mais econômicos consigam implementar sprint por sprint (`S0` a `S10`) com zero ambiguidade, zero regressão e total aderência estética e técnica.

> **Relação com outros documentos do repositório:**
> - [IDEIAS_EVOLUCAO.md](IDEIAS_EVOLUCAO.md): registra a auditoria linha a linha pós-`ca053e6` (28 itens) e o catálogo financeiro completo.
> - [DESIGN.md](DESIGN.md) e [.planning/CONVENTIONS.md](.planning/CONVENTIONS.md): definem o sistema visual **Caderninho de Cerejas** e o ciclo GSD.
> - Este arquivo consolida e unifica **tudo** (correções da auditoria + evolução financeira + módulos da vida em casal) em contratos concretos de arquivos, SQL, rotas, telas e sprints.

---

## 1. Regras Inegociáveis para Todo Agente Executor

Leia e respeite todas as regras abaixo antes de alterar qualquer arquivo:

1. **100% Python e 100% offline:**
   - **Proibido:** Node.js, NPM, Yarn, Bun, `package.json`, bundlers JS, React, Vue, Svelte, Angular, Next.js, Tailwind via NPM ou qualquer CDN externa (`unpkg`, `jsdelivr`, `fonts.googleapis.com`).
   - **Permitido:** FastAPI, Uvicorn, Jinja2, `python-multipart`, SQLite nativo, bibliotecas Python puras opcionais (`pillow`, `pypdf`, `cryptography`, `reportlab`) pinadas em `requirements.txt`, mais os assets vendorizados em `static/vendor/` (`htmx.min.js`, `alpine.min.js`, `gsap.min.js`, `ScrollTrigger.min.js`, `fonts.css` + `.woff2`) e CSS/SVG/Canvas puros.
2. **Privacidade absoluta de `financas.db`:**
   - Nunca leia, imprima ou exponha conteúdo real de `financas.db` em logs, respostas ou commits.
   - Todo teste automatizado deve usar `tempfile.TemporaryDirectory()` sobrescrevendo `core.config.DB_PATH` (e nunca escrever em `financas.db`).
   - `financas.db`, `backups/` e `attachments/` devem permanecer fora do Git (`.gitignore`).
3. **Zero travessões e zero emojis decorativos:**
   - É proibido usar travessão longo (`U+2014`) ou travessão médio (`U+2013`) em qualquer arquivo `.py`, `.html`, `.css`, `.js` ou `.md`. O teste `test_12_no_em_or_en_dashes_in_project` falha imediatamente se encontrar qualquer ocorrência.
   - Zero emojis decorativos na UI: use exclusivamente SVGs inline com `stroke-width` entre `1.75` e `2.5` e a macro `cherry_icon` de `templates/macros/ui.html`.
4. **Identidade Caderninho de Cerejas e acessibilidade:**
   - Fundo papel creme-rosa pontilhado (`--bg-canvas: #faf0ec`), cartões sólidos `--surface: #fffcfb` (sem glassmorphism/blur), três cores semânticas principais (`--green` matcha, `--rose` peônia, `--red` cereja) + `--amber` para atenção.
   - Fontes vendorizadas: `Kalam` (`--font-display`) apenas em títulos/marca/bloco pautado; `DM Sans` (`--font-sans`) com classe `.tabular` em todos os números, valores, rótulos, botões e formulários.
   - Contraste WCAG AA `>= 4.5:1` em texto normal; alvos de toque `>= 44px` no mobile (`< 640px`); zero `overflow-x` até `320px`; todo valor monetário visível deve levar a classe `money-mask`.
5. **Padrões de código obrigatórios:**
   - Todo cálculo monetário usa `Decimal` com `ROUND_HALF_UP` (via `services/formatting.py`).
   - Migrações em `repositories/migrations.py` são sempre idempotentes, não destrutivas, protegidas por backup automático e nunca chamam `conn.executescript()` no meio de uma transação com DML posterior.
   - Erros de validação em modais HTMX retornam HTTP `422` com headers `HX-Retarget: #dialog-content` e `HX-Reswap: innerHTML`.
   - Botões com `hx-delete` dentro de `<form>` sempre levam `hx-params="none"`.
   - Nenhum sprint pode quebrar testes existentes sem atualizar o contrato de rota explicitamente documentado no sprint.

---

## 2. Arquitetura Geral e Árvore de Arquivos Alvo

A aplicação continua seguindo **Hypermedia-Driven Architecture** (FastAPI + Jinja2 + HTMX + Alpine.js + SQLite), evoluindo de um único `workspace.html` para **6 Folhas independentes (divisórias de caderno)** compartilhando um mesmo shell leve (`templates/base.html` + `templates/partials/app_header.html` + `templates/partials/mobile_bar.html`).

### 2.1 Fluxo de Arquitetura

```mermaid
flowchart LR
    U["Navegador Desktop / Celular LAN (HTML + HTMX + Alpine + GSAP locais)"] -->|"HTTP + CSRF/Origin + PIN opcional"| MW["core/security.py"]
    MW --> R["routers/*.py (6 folhas + modais + pontes)"]
    R --> S["services/*.py (regras, Decimal, forecast, parsers, alertas, undo)"]
    S --> REPO["repositories/*.py (SQLite v3..v6 + norm_text)"]
    REPO --> DB["SQLite Local (FINANCAS_DB_PATH) + attachments/"]
    R --> T["templates/ (base + 6 folhas + parciais OOB + macros)"]
    T -->|"HTML completo ou OOB / 422 inline / HX-Push-Url / HX-Trigger"| U
```

### 2.2 Árvore de Arquivos Alvo (`[EXISTE]`, `[EDITAR]`, `[CRIAR]`)

```text
Nossas Finanças/
├── app.py                                [EDITAR] Registrar novos routers e middlewares
├── db.py                                 [EDITAR] Manter fachada + __getattr__ para DB_PATH dinâmico
├── requirements.txt                      [EDITAR] Pinagem + opcionais locais (pillow, pypdf, cryptography)
├── .gitignore                            [EDITAR] Adicionar attachments/
│
├── core/
│   ├── config.py                         [EDITAR] LATEST_SCHEMA_VERSION, ATTACHMENTS_DIR, ALLOW_LAN, hash completo de assets
│   └── security.py                       [EDITAR] Corrigir porta CSRF, suporte LAN opcional, sessão PIN, CSV sanitize rigoroso
│
├── repositories/
│   ├── connection.py                     [EDITAR] as_uri() no backup, registrar função SQLite norm_text(), auto-backup diário
│   ├── migrations.py                     [EDITAR] Migrações v3, v4, v5 e v6 sem executescript misturado
│   ├── backup.py                         [EDITAR] BACKUP_TABLES completo v3..v6, schema_version check, restore compatível v2->v6, zip/cripto
│   ├── settings.py                       [EDITAR] enabled_modules, couple_income_policy, pin_hash, default_home_tab, horas/semana
│   ├── entries.py                        [EDITAR] category_id, split_override_p1_pct, card_id, purchase_date, account_id, import_hash, norm_text
│   ├── categories.py                     [EDITAR] is_essential, allow_rollover, category_rollovers
│   ├── goals.py                          [EDITAR] filtro temporal gm2.month <= ?, is_emergency_fund, priority
│   ├── notes.py                          [EDITAR] kind='wish', wait_until_date, wish_status, decided_at
│   ├── undo.py                           [CRIAR]  Pilha undo_history (últimas 30 ações reversíveis)
│   ├── settlements.py                    [CRIAR]  Livro-razão de Pix de acerto acumulado entre meses
│   ├── closures.py                       [CRIAR]  month_closures (selo mensal, snapshot, humor emocional)
│   ├── cards.py                          [CRIAR]  credit_cards, card_statements, antecipação de parcelas
│   ├── seasonal.py                       [CRIAR]  seasonal_events (IPVA/IPTU/13o/provisões)
│   ├── tags.py                           [CRIAR]  tags, entry_tags, entry_templates
│   ├── imports.py                        [CRIAR]  import_batches, import_rules
│   ├── wealth.py                         [CRIAR]  accounts, transfers, debts, debt_amortizations, investments, investment_snapshots
│   ├── attachments.py                    [CRIAR]  entry_attachments (e anexos de casa/viagem/cofre)
│   ├── shopping.py                       [CRIAR]  grocery_items, grocery_price_history, shopping_items, pantry_items, home_measurements
│   ├── house.py                          [CRIAR]  house_tasks, house_task_logs, house_checklists, house_repairs, maintenance_plans, home_assets, service_providers, home_vault
│   ├── plans.py                          [CRIAR]  date_ideas, trips, trip_days, trip_packing, weekly_menu, recipes, media_shelf
│   └── agenda.py                         [CRIAR]  agenda_events, important_dates, couple_reminders, couple_agreements, couple_milestones
│
├── services/
│   ├── formatting.py                     [EDITAR] Corrigir 0.500, norm_text(), format_hours_of_life(), datas pt-BR
│   ├── finance.py                        [EDITAR] ROUND_HALF_UP, couple_income_policy, paid_by/acerto acumulado, history agregado, day_panel leve
│   ├── undo.py                           [CRIAR]  Registro e reversão atômica de ações + geração de payload HX-Trigger toast
│   ├── quick_add.py                      [CRIAR]  Parser determinístico local de linguagem natural (gasto/compra/conserto/tarefa/lembrete)
│   ├── alerts.py                         [CRIAR]  Agregador de alertas locais (vencimentos, faturas, metas, anomalias, datas, garantias, manutenção)
│   ├── intelligence.py                   [CRIAR]  Anomalias (mediana/MAD), assinaturas zumbi, saúde 0-100, reserva, inflação pessoal, efeito cafezinho
│   ├── forecast.py                       [CRIAR]  Projeção de fluxo de caixa diário 30/90/180/365 dias
│   ├── simulator.py                      [CRIAR]  Laboratório "E se?" (5 cenários + pacotes de mudança de fase em memória)
│   ├── cards.py                          [CRIAR]  Roteamento purchase_date -> fatura, limite comprometido, antecipação
│   ├── importers/                        [CRIAR]  ofx_parser.py, csv_profiles.py, pdf_parser.py, rule_engine.py
│   ├── wealth.py                         [CRIAR]  Conciliação de saldo real, Price/SAC, amortização, patrimônio líquido, alocação
│   ├── analytics.py                      [CRIAR]  Sankey anual SVG, Heatmap 365d, comparador 2 meses, retrospectiva anual
│   ├── reports.py                        [CRIAR]  Geração de relatório mensal/anual HTML standalone e print
│   ├── home_today.py                     [CRIAR]  Agregador da Folha 1 (Hoje): próximos 7 dias, geladeira, tarefas da semana, pulso financeiro
│   ├── shopping.py                       [CRIAR]  Regras de carrinho -> lançamento financeiro, despensa -> mercado, geladeira 30d
│   ├── house.py                          [CRIAR]  Rodízio automático P1<->P2, equilíbrio em minutos, cronômetro de preventivas, conserto -> gasto
│   ├── plans.py                          [CRIAR]  Sorteador de passeios, receita -> ingredientes no mercado, orçamento/acerto de viagem
│   └── agenda.py                         [CRIAR]  Calendário multi-camada, contagem regressiva de datas importantes, ponte data -> presente
│
├── routers/
│   ├── web.py                            [EDITAR] build_push_url completo, helpers OOB, active_tab, enabled_modules, alerts_count
│   ├── pages.py                          [EDITAR] /health, /sw.js, /hoje (e /), /financas, /calendar-day leve, busca universal, backup/pin
│   ├── entries.py                        [EDITAR] preservar filtros, transação única no update, batch, templates, OOB em toggle-done e paid-by
│   ├── settings.py                       [EDITAR] módulos habilitados, política de renda conjunta, PIN, horas/semana
│   ├── goals.py                          [EDITAR] preservar filtros, OOB, is_emergency_fund
│   ├── budgets.py                        [EDITAR] preservar filtros, agrupamento real por macro no modal
│   ├── notes.py                          [EDITAR] preservar month, suporte a Geladeira 30d (wish)
│   ├── categories.py                     [EDITAR] checar retorno delete_macro, is_essential, allow_rollover
│   ├── quick_add.py                      [CRIAR]  GET /modal/quick-add, POST /quick-add/preview, POST /quick-add/commit
│   ├── undo.py                           [CRIAR]  POST /undo/{undo_id}, POST /undo/latest
│   ├── settlements.py                    [CRIAR]  POST /settlements, DELETE /settlements/{id}
│   ├── closures.py                       [CRIAR]  GET /modal/close-month, POST /months/{month}/close, POST /months/{month}/reopen, GET /encontro
│   ├── cards.py                          [CRIAR]  GET /financas/fluxo, CRUD credit_cards, pay-statement, anticipate, CRUD seasonal_events
│   ├── imports.py                        [CRIAR]  GET /financas/importar, POST /imports/parse, POST /imports/commit, DELETE /imports/{batch_id}, CRUD import_rules
│   ├── wealth.py                         [CRIAR]  GET /financas/patrimonio, CRUD accounts, transfers, debts, investments, snapshots
│   ├── analytics.py                      [CRIAR]  GET /financas/analises, /modal/simulator, /simulator/run, /report/month.html, /financas/retrospectiva
│   ├── attachments.py                    [CRIAR]  Upload/view/delete seguro de anexos locais
│   ├── shopping.py                       [CRIAR]  GET /compras + abas Mercado, Precisamos Comprar, Despensa & Medidas + pontes
│   ├── house.py                          [CRIAR]  GET /casa + abas Tarefas, Consertos & Manutenção, Pasta da Casa & Cofre + pontes
│   ├── plans.py                          [CRIAR]  GET /planos + abas Passeios/Dates, Viagens/Projetos, Cozinha & Cultura + sorteador
│   └── agenda.py                         [CRIAR]  GET /agenda + Calendário multi-camada, Datas Importantes, Lembretes & Combinados
│
├── templates/
│   ├── base.html                         [EDITAR] ?v= no manifest, tema/densidade anti-flash, toast undo, gaveta slide-over
│   ├── index.html                        [EDITAR] Renderiza folha ativa dentro do shell compartilhado
│   ├── macros/ui.html                    [EDITAR] cherry_icon, entry_row (com paid_by rápido), pocket_card, category_row, empty_state, status_pill, tab_bar
│   ├── partials/
│   │   ├── app_header.html               [CRIAR]  Topbar com 6 divisórias, busca universal, alertas, privacidade, + Capturar
│   │   ├── mobile_bar.html               [CRIAR]  Barra inferior mobile + gaveta "Mais folhas"
│   │   ├── quick_add_modal.html          [CRIAR]  Captura rápida universal com preview de chips
│   │   ├── alerts_drawer.html            [CRIAR]  Central de alertas locais com ações 1-clique
│   │   ├── lock_screen.html              [CRIAR]  Tela de bloqueio PIN "Caderninho fechado com fita"
│   │   ├── workspace.html                [EDITAR] Fica focado na folha Finanças > Mês (usando parciais OOB)
│   │   ├── day_panel.html                [EDITAR] Reusar macro entry_row + exibir camadas de Agenda
│   │   └── ... (modais existentes + novos modais de fechamento, simulador, encontro do café, importador)
│   ├── today/                            [CRIAR]  page.html + partials (week_feed, fridge_notes, tasks_mini, finance_pulse, sunday_checkin_modal)
│   ├── financas/                         [CRIAR]  subnav.html, fluxo.html, patrimonio.html, analises.html, importar.html, encontro.html, report_standalone.html
│   ├── shopping/                         [CRIAR]  page.html, tab_mercado.html, tab_precisamos.html, tab_despensa_medidas.html, modals/
│   ├── house/                            [CRIAR]  page.html, tab_tarefas.html, tab_consertos.html, tab_cofre.html, modals/
│   ├── plans/                            [CRIAR]  page.html, tab_passeios.html, tab_viagens.html, trip_detail.html, tab_cozinha_cultura.html, modals/
│   └── agenda/                           [CRIAR]  page.html, tab_calendario.html, tab_datas.html, tab_lembretes.html, modals/
│
├── static/
│   ├── app.css                           [EDITAR] Limpar duplicata .notes-row, adicionar tema noturno, densidade, @media print, divisórias, gavetas
│   ├── vida.css                          [CRIAR]  Estilos dedicados às novas folhas (Hoje, Compras, Casa, Planos, Agenda, Patrimônio, Fluxo)
│   ├── app.js                            [EDITAR] Preservar rascunho/filtros, limpar ScrollTrigger, toast undo + Ctrl+Z, setas calendário, atalho q/t, gaveta
│   ├── sw.js                             [CRIAR]  Service Worker seguro (cache só /static/*?v=*, fallback offline amigável)
│   ├── manifest.webmanifest              [EDITAR] Ícones PNG 192/512 + SVG
│   └── icons/                            [CRIAR]  icon-192.png, icon-512.png, icon-maskable-512.png (gerados via Python Pillow)
│
└── tests/
    ├── test_app.py                       [EDITAR] Manter/ampliar testes centrais + test_12_no_em_or_en_dashes
    ├── test_audit_regressions.py         [CRIAR]  Regressões dos 28 itens da auditoria pós-ca053e6
    ├── test_couple_finance_v3.py         [CRIAR]  Acerto acumulado, divisão por item, fechamento, undo, quick_add
    ├── test_cards_imports_forecast.py    [CRIAR]  Cartões, sazonais, projeção 365d, importador OFX/CSV + regras
    ├── test_wealth_analytics.py          [CRIAR]  Contas, transferências, Price/SAC, investimentos, anomalias, simulador
    ├── test_life_modules.py              [CRIAR]  Hoje, Compras, Casa, Planos, Agenda e todas as 6 pontes
    └── test_perf_concurrency.py          [CRIAR]  Concorrência SQLite e benchmark 5.000 lançamentos / 60 meses
```

---

## 3. Esquema SQLite Completo (`PRAGMA user_version = 3` a `6`)

Todas as migrações vivem em `repositories/migrations.py`, rodam sequencialmente (`v2 -> v3 -> v4 -> v5 -> v6`), criam snapshot automático em `backups/` antes de começar e **não usam `conn.executescript()`** (usar chamadas `conn.execute(...)` individuais dentro de `with db_session() as conn:` para garantir transação atômica real!).

### 3.1 Função SQLite `norm_text` (em `repositories/connection.py`)
Em `get_conn()`, registrar sempre:
```python
conn.create_function("norm_text", 1, normalize_search_text)
```
Onde `normalize_search_text(text)` faz NFKD -> remove diacríticos -> `lower().strip()`. Isso torna todas as buscas em SQLite 100% insensíveis a acento e maiúsculas (`WHERE norm_text(title) LIKE ? ESCAPE '\\'`), resolvendo `"saude"` -> `"Saúde"` em todos os módulos.

### 3.2 Migração `v3`: Fundação Estrutural, Casal 2.0, Fechamento, Geladeira e Desfazer

```sql
-- 1. Evolução de settings (verificar colunas com PRAGMA table_info antes de ALTER TABLE)
ALTER TABLE settings ADD COLUMN couple_income_policy TEXT NOT NULL DEFAULT 'separate'
    CHECK (couple_income_policy IN ('separate', 'offset_shared', 'split_pockets'));
ALTER TABLE settings ADD COLUMN default_home_tab TEXT NOT NULL DEFAULT 'today'
    CHECK (default_home_tab IN ('today', 'financas'));
ALTER TABLE settings ADD COLUMN enabled_modules_json TEXT NOT NULL DEFAULT '{"today":true,"financas":true,"compras":true,"casa":true,"planos":true,"agenda":true,"cozinha":true,"pets":false,"patrimonio":true}';
ALTER TABLE settings ADD COLUMN p1_weekly_hours REAL NOT NULL DEFAULT 40.0;
ALTER TABLE settings ADD COLUMN p2_weekly_hours REAL NOT NULL DEFAULT 40.0;
ALTER TABLE settings ADD COLUMN emergency_target_months INTEGER NOT NULL DEFAULT 6;
ALTER TABLE settings ADD COLUMN cash_safety_floor REAL NOT NULL DEFAULT 0.0;
ALTER TABLE settings ADD COLUMN fun_money_pct REAL NOT NULL DEFAULT 0.0;
ALTER TABLE settings ADD COLUMN pin_hash TEXT NOT NULL DEFAULT '';
ALTER TABLE settings ADD COLUMN pin_salt TEXT NOT NULL DEFAULT '';
ALTER TABLE settings ADD COLUMN pin_timeout_min INTEGER NOT NULL DEFAULT 0;
ALTER TABLE settings ADD COLUMN last_auto_backup_date TEXT NOT NULL DEFAULT '';

-- 2. Evolução de macro_categories, categories, entries, goals e notes_plan
ALTER TABLE macro_categories ADD COLUMN is_essential INTEGER NOT NULL DEFAULT 0 CHECK (is_essential IN (0, 1));
ALTER TABLE categories ADD COLUMN allow_rollover INTEGER NOT NULL DEFAULT 0 CHECK (allow_rollover IN (0, 1));

ALTER TABLE entries ADD COLUMN category_id INTEGER REFERENCES categories(id) ON DELETE SET NULL;
ALTER TABLE entries ADD COLUMN split_override_p1_pct REAL
    CHECK (split_override_p1_pct IS NULL OR (split_override_p1_pct >= 0.0 AND split_override_p1_pct <= 100.0));
ALTER TABLE entries ADD COLUMN purchase_date TEXT;

ALTER TABLE goals ADD COLUMN is_emergency_fund INTEGER NOT NULL DEFAULT 0 CHECK (is_emergency_fund IN (0, 1));
ALTER TABLE goals ADD COLUMN priority INTEGER NOT NULL DEFAULT 0;

-- Para estender CHECK de notes_plan.kind ('cut','adjust','idea','wish'), recriar tabela notes_plan preservando dados:
CREATE TABLE IF NOT EXISTS notes_plan_v3 (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'cut' CHECK (kind IN ('cut', 'adjust', 'idea', 'wish')),
    estimated_saving REAL,
    owner TEXT NOT NULL DEFAULT 'couple' CHECK (owner IN ('p1', 'p2', 'couple')),
    is_done INTEGER NOT NULL DEFAULT 0 CHECK (is_done IN (0, 1)),
    wait_until_date TEXT,
    wish_status TEXT CHECK (wish_status IS NULL OR wish_status IN ('cooling', 'ready', 'bought', 'abandoned')),
    decided_at TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
-- Copiar linhas de notes_plan -> notes_plan_v3, DROP notes_plan, ALTER TABLE notes_plan_v3 RENAME TO notes_plan.

-- 3. Acerto acumulado entre meses
CREATE TABLE IF NOT EXISTS settlements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    month TEXT NOT NULL,
    from_partner TEXT NOT NULL CHECK (from_partner IN ('p1', 'p2')),
    to_partner TEXT NOT NULL CHECK (to_partner IN ('p1', 'p2')),
    amount REAL NOT NULL CHECK (amount > 0),
    settled_date TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (from_partner != to_partner)
);

-- 4. Ritual de fechamento do mês e check-in emocional
CREATE TABLE IF NOT EXISTS month_closures (
    month TEXT PRIMARY KEY,
    closed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    mood_p1 TEXT CHECK (mood_p1 IS NULL OR mood_p1 IN ('light', 'balanced', 'tight', 'stressed')),
    mood_p2 TEXT CHECK (mood_p2 IS NULL OR mood_p2 IN ('light', 'balanced', 'tight', 'stressed')),
    focus_next_month TEXT NOT NULL DEFAULT '',
    reflection_note TEXT NOT NULL DEFAULT '',
    approved_treat TEXT NOT NULL DEFAULT '',
    total_income REAL NOT NULL DEFAULT 0.0,
    total_expenses REAL NOT NULL DEFAULT 0.0,
    total_goals REAL NOT NULL DEFAULT 0.0,
    free_balance REAL NOT NULL DEFAULT 0.0,
    snapshot_json TEXT NOT NULL DEFAULT '{}',
    is_locked INTEGER NOT NULL DEFAULT 1 CHECK (is_locked IN (0, 1))
);

-- 5. Pilha de Desfazer (Ctrl+Z) e alertas silenciados
CREATE TABLE IF NOT EXISTS undo_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    action_label TEXT NOT NULL,
    action_type TEXT NOT NULL,
    inverse_payload_json TEXT NOT NULL,
    is_undone INTEGER NOT NULL DEFAULT 0 CHECK (is_undone IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS dismissed_alerts (
    alert_key TEXT PRIMARY KEY,
    snooze_until_month TEXT,
    dismissed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- 6. Modelos rápidos de lançamento e tags transversais
CREATE TABLE IF NOT EXISTS entry_templates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    label TEXT NOT NULL UNIQUE COLLATE NOCASE,
    kind TEXT NOT NULL DEFAULT 'expense' CHECK (kind IN ('income', 'expense')),
    title TEXT NOT NULL,
    category TEXT NOT NULL,
    owner TEXT NOT NULL DEFAULT 'couple' CHECK (owner IN ('p1', 'p2', 'couple')),
    default_amount REAL,
    payment_method TEXT NOT NULL DEFAULT 'normal' CHECK (payment_method IN ('normal', 'card')),
    card_name TEXT NOT NULL DEFAULT '',
    default_paid_by TEXT CHECK (default_paid_by IS NULL OR default_paid_by IN ('p1', 'p2', 'couple')),
    sort_order INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS tags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    color_key TEXT NOT NULL DEFAULT 'rose' CHECK (color_key IN ('green', 'rose', 'red', 'amber'))
);

CREATE TABLE IF NOT EXISTS entry_tags (
    entry_id INTEGER NOT NULL REFERENCES entries(id) ON DELETE CASCADE,
    tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    PRIMARY KEY (entry_id, tag_id)
);

CREATE INDEX IF NOT EXISTS idx_entries_recurring_range ON entries (is_recurring, start_month, end_month);
CREATE INDEX IF NOT EXISTS idx_entries_category_id ON entries (category_id);
CREATE INDEX IF NOT EXISTS idx_settlements_month ON settlements (month);
```
*Backfill obrigatório na `v3`:* preencher `entries.category_id` vinculando cada `entries` (`kind='expense'`) ao `categories.id` correspondente por `LOWER(name)` (chamando `ensure_category` se faltar).

### 3.3 Migração `v4`: Compras, Mercado, Despensa, Medidas e Casa (Tarefas, Consertos, Manutenção e Cofre)

```sql
-- ==========================================
-- FOLHA 3: COMPRAS, MERCADO, DESPENSA E MEDIDAS
-- ==========================================
CREATE TABLE IF NOT EXISTS grocery_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    aisle TEXT NOT NULL DEFAULT 'Mercearia'
        CHECK (aisle IN ('Hortifruti', 'Padaria', 'Acougue', 'Frios', 'Mercearia', 'Bebidas', 'Limpeza', 'Higiene', 'Farmacia', 'Pet', 'Outros')),
    quantity_label TEXT NOT NULL DEFAULT '1 un',
    estimated_price REAL,
    in_cart INTEGER NOT NULL DEFAULT 0 CHECK (in_cart IN (0, 1)),
    added_by TEXT NOT NULL DEFAULT 'couple' CHECK (added_by IN ('p1', 'p2', 'couple')),
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS grocery_price_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_name_norm TEXT NOT NULL,
    display_name TEXT NOT NULL,
    last_price REAL NOT NULL CHECK (last_price > 0),
    store_name TEXT NOT NULL DEFAULT '',
    recorded_date TEXT NOT NULL,
    UNIQUE (item_name_norm)
);

CREATE TABLE IF NOT EXISTS shopping_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    group_kind TEXT NOT NULL DEFAULT 'home'
        CHECK (group_kind IN ('clothing', 'home', 'electronics', 'gift', 'other')),
    owner TEXT NOT NULL DEFAULT 'couple' CHECK (owner IN ('p1', 'p2', 'couple')),
    urgency TEXT NOT NULL DEFAULT 'soon'
        CHECK (urgency IN ('now', 'soon', 'whenever', 'cooling')),
    estimated_price REAL,
    size_or_spec TEXT NOT NULL DEFAULT '',
    store_or_ref TEXT NOT NULL DEFAULT '',
    wait_until_date TEXT,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'bought', 'abandoned')),
    linked_entry_id INTEGER REFERENCES entries(id) ON DELETE SET NULL,
    linked_goal_id INTEGER REFERENCES goals(id) ON DELETE SET NULL,
    linked_date_id INTEGER,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    bought_at TEXT
);

CREATE TABLE IF NOT EXISTS pantry_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    aisle TEXT NOT NULL DEFAULT 'Mercearia',
    stock_level TEXT NOT NULL DEFAULT 'ok' CHECK (stock_level IN ('ok', 'low', 'out')),
    min_note TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS home_measurements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scope TEXT NOT NULL DEFAULT 'home' CHECK (scope IN ('home', 'p1', 'p2')),
    label TEXT NOT NULL,
    value_text TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL DEFAULT 0
);

-- ==========================================
-- FOLHA 4: CASA (TAREFAS, CONSERTOS, PREVENTIVAS E COFRE)
-- ==========================================
CREATE TABLE IF NOT EXISTS house_tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    room TEXT NOT NULL DEFAULT 'Geral',
    frequency TEXT NOT NULL DEFAULT 'weekly'
        CHECK (frequency IN ('once', 'daily', 'twice_week', 'weekly', 'biweekly', 'monthly')),
    assign_mode TEXT NOT NULL DEFAULT 'rotate'
        CHECK (assign_mode IN ('p1', 'p2', 'rotate', 'anyone', 'together')),
    current_assignee TEXT NOT NULL DEFAULT 'p1' CHECK (current_assignee IN ('p1', 'p2', 'couple')),
    effort_minutes INTEGER NOT NULL DEFAULT 15 CHECK (effort_minutes BETWEEN 1 AND 480),
    next_due_date TEXT,
    last_done_date TEXT,
    last_done_by TEXT CHECK (last_done_by IS NULL OR last_done_by IN ('p1', 'p2', 'couple')),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS house_task_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL REFERENCES house_tasks(id) ON DELETE CASCADE,
    done_by TEXT NOT NULL CHECK (done_by IN ('p1', 'p2', 'couple')),
    done_date TEXT NOT NULL,
    effort_minutes INTEGER NOT NULL DEFAULT 15,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS house_checklists (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL UNIQUE COLLATE NOCASE,
    description TEXT NOT NULL DEFAULT '',
    items_json TEXT NOT NULL DEFAULT '[]',
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS service_providers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    specialty TEXT NOT NULL,
    phone TEXT NOT NULL DEFAULT '',
    last_price REAL,
    rating TEXT NOT NULL DEFAULT 'recommended' CHECK (rating IN ('favorite', 'recommended', 'avoid')),
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS house_repairs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    room TEXT NOT NULL DEFAULT 'Geral',
    urgency TEXT NOT NULL DEFAULT 'month' CHECK (urgency IN ('urgent', 'month', 'later')),
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'quoting', 'scheduled', 'done')),
    estimated_cost REAL,
    actual_cost REAL,
    scheduled_date TEXT,
    provider_id INTEGER REFERENCES service_providers(id) ON DELETE SET NULL,
    linked_entry_id INTEGER REFERENCES entries(id) ON DELETE SET NULL,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    resolved_at TEXT
);

CREATE TABLE IF NOT EXISTS maintenance_plans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    room TEXT NOT NULL DEFAULT 'Geral',
    interval_months INTEGER NOT NULL DEFAULT 6 CHECK (interval_months BETWEEN 1 AND 60),
    last_done_date TEXT,
    next_due_date TEXT,
    estimated_cost REAL,
    provider_id INTEGER REFERENCES service_providers(id) ON DELETE SET NULL,
    notes TEXT NOT NULL DEFAULT '',
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1))
);

CREATE TABLE IF NOT EXISTS home_assets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    room TEXT NOT NULL DEFAULT 'Geral',
    brand_model TEXT NOT NULL DEFAULT '',
    voltage TEXT NOT NULL DEFAULT '',
    purchase_date TEXT,
    purchase_price REAL,
    warranty_until TEXT,
    serial_or_notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS home_vault (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    section TEXT NOT NULL DEFAULT 'house'
        CHECK (section IN ('house', 'contracts', 'utilities', 'health', 'pets', 'emergency')),
    title TEXT NOT NULL,
    value_text TEXT NOT NULL DEFAULT '',
    expires_on TEXT,
    is_sensitive INTEGER NOT NULL DEFAULT 0 CHECK (is_sensitive IN (0, 1)),
    notes TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_grocery_cart ON grocery_items (in_cart, aisle);
CREATE INDEX IF NOT EXISTS idx_shopping_status ON shopping_items (status, urgency);
CREATE INDEX IF NOT EXISTS idx_tasks_due ON house_tasks (is_active, next_due_date);
CREATE INDEX IF NOT EXISTS idx_task_logs_date ON house_task_logs (done_date);
CREATE INDEX IF NOT EXISTS idx_repairs_status ON house_repairs (status, urgency);
```

### 3.4 Migração `v5`: Planos (Passeios, Viagens, Cozinha, Cultura) e Agenda Unificada (Datas, Lembretes, Combinados, Marcos)

```sql
-- ==========================================
-- FOLHA 5: PLANOS, PASSEIOS, VIAGENS, COZINHA E CULTURA
-- ==========================================
CREATE TABLE IF NOT EXISTS date_ideas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    cost_tier TEXT NOT NULL DEFAULT 'low' CHECK (cost_tier IN ('free', 'low', 'medium', 'special')),
    weather TEXT NOT NULL DEFAULT 'any' CHECK (weather IN ('any', 'sun', 'rain', 'home')),
    duration TEXT NOT NULL DEFAULT 'half_day' CHECK (duration IN ('quick', 'half_day', 'full_day', 'weekend')),
    neighborhood TEXT NOT NULL DEFAULT '',
    estimated_cost REAL,
    status TEXT NOT NULL DEFAULT 'idea' CHECK (status IN ('idea', 'planned', 'done')),
    planned_date TEXT,
    done_date TEXT,
    actual_cost REAL,
    would_repeat INTEGER CHECK (would_repeat IS NULL OR would_repeat IN (0, 1)),
    memory_note TEXT NOT NULL DEFAULT '',
    linked_entry_id INTEGER REFERENCES entries(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS trips (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'trip' CHECK (kind IN ('trip', 'project')),
    start_date TEXT,
    end_date TEXT,
    budget_total REAL,
    currency_code TEXT NOT NULL DEFAULT 'BRL',
    fx_rate_to_brl REAL NOT NULL DEFAULT 1.0 CHECK (fx_rate_to_brl > 0),
    split_mode TEXT NOT NULL DEFAULT 'equal' CHECK (split_mode IN ('proportional', 'equal', 'custom')),
    custom_p1_pct REAL NOT NULL DEFAULT 50.0,
    tag_name TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'planning' CHECK (status IN ('planning', 'active', 'done')),
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS trip_days (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trip_id INTEGER NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    day_order INTEGER NOT NULL DEFAULT 1,
    day_date TEXT,
    title TEXT NOT NULL,
    details TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS trip_packing (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trip_id INTEGER NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
    item_text TEXT NOT NULL,
    owner TEXT NOT NULL DEFAULT 'couple' CHECK (owner IN ('p1', 'p2', 'couple')),
    is_packed INTEGER NOT NULL DEFAULT 0 CHECK (is_packed IN (0, 1))
);

CREATE TABLE IF NOT EXISTS recipes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL UNIQUE COLLATE NOCASE,
    meal_kind TEXT NOT NULL DEFAULT 'dinner' CHECK (meal_kind IN ('breakfast', 'lunch', 'dinner', 'snack', 'dessert')),
    prep_minutes INTEGER NOT NULL DEFAULT 30,
    ingredients_json TEXT NOT NULL DEFAULT '[]',
    instructions TEXT NOT NULL DEFAULT '',
    is_favorite INTEGER NOT NULL DEFAULT 0 CHECK (is_favorite IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS weekly_menu (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    week_start_date TEXT NOT NULL,
    weekday_num INTEGER NOT NULL CHECK (weekday_num BETWEEN 0 AND 6),
    meal_slot TEXT NOT NULL CHECK (meal_slot IN ('lunch', 'dinner')),
    recipe_id INTEGER REFERENCES recipes(id) ON DELETE SET NULL,
    custom_meal TEXT NOT NULL DEFAULT '',
    UNIQUE (week_start_date, weekday_num, meal_slot)
);

CREATE TABLE IF NOT EXISTS media_shelf (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL DEFAULT 'movie' CHECK (kind IN ('movie', 'series', 'restaurant', 'book', 'other')),
    title TEXT NOT NULL,
    suggested_by TEXT NOT NULL DEFAULT 'couple' CHECK (suggested_by IN ('p1', 'p2', 'couple')),
    status TEXT NOT NULL DEFAULT 'want' CHECK (status IN ('want', 'doing', 'done')),
    rating_note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- ==========================================
-- FOLHA 6: AGENDA UNIFICADA, DATAS IMPORTANTES, LEMBRETES E MARCOS
-- ==========================================
CREATE TABLE IF NOT EXISTS agenda_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    event_date TEXT NOT NULL,
    event_time TEXT NOT NULL DEFAULT '',
    owner TEXT NOT NULL DEFAULT 'couple' CHECK (owner IN ('p1', 'p2', 'couple')),
    category TEXT NOT NULL DEFAULT 'personal'
        CHECK (category IN ('personal', 'health', 'social', 'house', 'trip', 'work')),
    location TEXT NOT NULL DEFAULT '',
    linked_trip_id INTEGER REFERENCES trips(id) ON DELETE SET NULL,
    linked_date_idea_id INTEGER REFERENCES date_ideas(id) ON DELETE SET NULL,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS important_dates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    date_mmdd TEXT NOT NULL,
    origin_year INTEGER,
    kind TEXT NOT NULL DEFAULT 'birthday'
        CHECK (kind IN ('anniversary', 'birthday', 'document', 'contract', 'health', 'other')),
    owner TEXT NOT NULL DEFAULT 'couple' CHECK (owner IN ('p1', 'p2', 'couple')),
    remind_days_before INTEGER NOT NULL DEFAULT 15 CHECK (remind_days_before BETWEEN 0 AND 180),
    is_annual INTEGER NOT NULL DEFAULT 1 CHECK (is_annual IN (0, 1)),
    exact_year INTEGER,
    gift_budget REAL,
    notes TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS couple_reminders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL,
    owner TEXT NOT NULL DEFAULT 'couple' CHECK (owner IN ('p1', 'p2', 'couple')),
    due_date TEXT,
    is_pinned INTEGER NOT NULL DEFAULT 0 CHECK (is_pinned IN (0, 1)),
    is_done INTEGER NOT NULL DEFAULT 0 CHECK (is_done IN (0, 1)),
    priority TEXT NOT NULL DEFAULT 'normal' CHECK (priority IN ('normal', 'high')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    done_at TEXT
);

CREATE TABLE IF NOT EXISTS couple_agreements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL DEFAULT 'agreement' CHECK (kind IN ('agreement', 'year_dream', 'bucket_list')),
    title TEXT NOT NULL,
    details TEXT NOT NULL DEFAULT '',
    target_year INTEGER,
    is_done INTEGER NOT NULL DEFAULT 0 CHECK (is_done IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS couple_milestones (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    month TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT 'manual'
        CHECK (kind IN ('manual', 'auto', 'goal_reached', 'debt_paid', 'life_event')),
    metric_value REAL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_agenda_events_date ON agenda_events (event_date);
CREATE INDEX IF NOT EXISTS idx_reminders_active ON couple_reminders (is_done, is_pinned, due_date);
CREATE INDEX IF NOT EXISTS idx_date_ideas_status ON date_ideas (status, cost_tier, weather);
```

### 3.5 Migração `v6`: Cartões Reais, Sazonais, Importador, Patrimônio e Anexos Locais

```sql
-- 1. Cartões de crédito reais e faturas
CREATE TABLE IF NOT EXISTS credit_cards (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    owner TEXT NOT NULL DEFAULT 'couple' CHECK (owner IN ('p1', 'p2', 'couple')),
    closing_day INTEGER NOT NULL DEFAULT 15 CHECK (closing_day BETWEEN 1 AND 31),
    due_day INTEGER NOT NULL DEFAULT 22 CHECK (due_day BETWEEN 1 AND 31),
    credit_limit REAL NOT NULL DEFAULT 0.0 CHECK (credit_limit >= 0),
    color_key TEXT NOT NULL DEFAULT 'rose' CHECK (color_key IN ('green', 'rose', 'red')),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS card_statements (
    card_id INTEGER NOT NULL REFERENCES credit_cards(id) ON DELETE CASCADE,
    month TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'closed', 'paid', 'partial')),
    paid_amount REAL NOT NULL DEFAULT 0.0,
    paid_at TEXT,
    PRIMARY KEY (card_id, month)
);

-- 2. Eventos sazonais e provisões anuais
CREATE TABLE IF NOT EXISTS seasonal_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL DEFAULT 'expense' CHECK (kind IN ('income', 'expense')),
    title TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'Outros',
    owner TEXT NOT NULL DEFAULT 'couple' CHECK (owner IN ('p1', 'p2', 'couple')),
    annual_amount REAL NOT NULL CHECK (annual_amount > 0),
    due_month_num INTEGER NOT NULL CHECK (due_month_num BETWEEN 1 AND 12),
    auto_provision INTEGER NOT NULL DEFAULT 1 CHECK (auto_provision IN (0, 1)),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    notes TEXT NOT NULL DEFAULT ''
);

-- 3. Importador e motor de regras locais
CREATE TABLE IF NOT EXISTS import_batches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_type TEXT NOT NULL CHECK (source_type IN ('ofx', 'csv', 'pdf')),
    filename TEXT NOT NULL,
    target_label TEXT NOT NULL DEFAULT '',
    item_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS import_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    pattern TEXT NOT NULL,
    match_type TEXT NOT NULL DEFAULT 'contains' CHECK (match_type IN ('contains', 'startswith', 'regex')),
    category TEXT NOT NULL,
    owner TEXT NOT NULL DEFAULT 'couple' CHECK (owner IN ('p1', 'p2', 'couple')),
    payment_method TEXT NOT NULL DEFAULT 'normal' CHECK (payment_method IN ('normal', 'card')),
    card_id INTEGER REFERENCES credit_cards(id) ON DELETE SET NULL,
    default_paid_by TEXT CHECK (default_paid_by IS NULL OR default_paid_by IN ('p1', 'p2', 'couple')),
    priority INTEGER NOT NULL DEFAULT 10,
    hits_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- 4. Contas, transferências internas, dívidas (Price/SAC), investimentos e rollovers
CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    account_type TEXT NOT NULL DEFAULT 'checking'
        CHECK (account_type IN ('checking', 'joint', 'savings', 'cash', 'broker')),
    owner TEXT NOT NULL DEFAULT 'couple' CHECK (owner IN ('p1', 'p2', 'couple')),
    initial_balance REAL NOT NULL DEFAULT 0.0,
    initial_date TEXT NOT NULL,
    reconciled_balance REAL,
    reconciled_date TEXT,
    is_liquid INTEGER NOT NULL DEFAULT 1 CHECK (is_liquid IN (0, 1)),
    include_in_net_worth INTEGER NOT NULL DEFAULT 1 CHECK (include_in_net_worth IN (0, 1)),
    is_archived INTEGER NOT NULL DEFAULT 0 CHECK (is_archived IN (0, 1))
);

CREATE TABLE IF NOT EXISTS transfers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    from_account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE RESTRICT,
    to_account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE RESTRICT,
    amount REAL NOT NULL CHECK (amount > 0),
    transfer_date TEXT NOT NULL,
    month TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    related_settlement_id INTEGER REFERENCES settlements(id) ON DELETE SET NULL,
    related_goal_id INTEGER REFERENCES goals(id) ON DELETE SET NULL,
    CHECK (from_account_id != to_account_id)
);

CREATE TABLE IF NOT EXISTS debts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    owner TEXT NOT NULL DEFAULT 'couple' CHECK (owner IN ('p1', 'p2', 'couple')),
    system TEXT NOT NULL DEFAULT 'price' CHECK (system IN ('price', 'sac', 'fixed')),
    principal_initial REAL NOT NULL CHECK (principal_initial > 0),
    current_balance REAL NOT NULL CHECK (current_balance >= 0),
    annual_rate_pct REAL NOT NULL DEFAULT 0.0 CHECK (annual_rate_pct >= 0),
    remaining_months INTEGER NOT NULL DEFAULT 12 CHECK (remaining_months >= 0),
    linked_entry_id INTEGER REFERENCES entries(id) ON DELETE SET NULL,
    notes TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS debt_amortizations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    debt_id INTEGER NOT NULL REFERENCES debts(id) ON DELETE CASCADE,
    month TEXT NOT NULL,
    extra_amount REAL NOT NULL CHECK (extra_amount > 0),
    mode TEXT NOT NULL DEFAULT 'term' CHECK (mode IN ('term', 'installment')),
    interest_saved REAL NOT NULL DEFAULT 0.0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS investments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    asset_class TEXT NOT NULL DEFAULT 'fixed_income'
        CHECK (asset_class IN ('liquidity', 'fixed_income', 'stocks', 'fiis', 'pension', 'other')),
    owner TEXT NOT NULL DEFAULT 'couple' CHECK (owner IN ('p1', 'p2', 'couple')),
    target_alloc_pct REAL NOT NULL DEFAULT 0.0 CHECK (target_alloc_pct >= 0 AND target_alloc_pct <= 100),
    linked_goal_id INTEGER REFERENCES goals(id) ON DELETE SET NULL,
    rate_label TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    is_archived INTEGER NOT NULL DEFAULT 0 CHECK (is_archived IN (0, 1))
);

CREATE TABLE IF NOT EXISTS investment_snapshots (
    investment_id INTEGER NOT NULL REFERENCES investments(id) ON DELETE CASCADE,
    month TEXT NOT NULL,
    balance REAL NOT NULL CHECK (balance >= 0),
    net_contribution REAL NOT NULL DEFAULT 0.0,
    PRIMARY KEY (investment_id, month)
);

CREATE TABLE IF NOT EXISTS category_rollovers (
    category_id INTEGER NOT NULL REFERENCES categories(id) ON DELETE CASCADE,
    month TEXT NOT NULL,
    carried_amount REAL NOT NULL DEFAULT 0.0,
    PRIMARY KEY (category_id, month)
);

-- 5. Anexos locais universais (lançamentos, consertos, bens/garantias, viagens, cofre)
CREATE TABLE IF NOT EXISTS attachments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_type TEXT NOT NULL CHECK (entity_type IN ('entry', 'repair', 'asset', 'trip', 'vault', 'date_idea')),
    entity_id INTEGER NOT NULL,
    month TEXT,
    original_name TEXT NOT NULL,
    stored_name TEXT NOT NULL UNIQUE,
    mime_type TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    warranty_until TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- 6. Colunas extras em entries (checar via PRAGMA table_info)
ALTER TABLE entries ADD COLUMN card_id INTEGER REFERENCES credit_cards(id) ON DELETE SET NULL;
ALTER TABLE entries ADD COLUMN account_id INTEGER REFERENCES accounts(id) ON DELETE SET NULL;
ALTER TABLE entries ADD COLUMN import_hash TEXT;
ALTER TABLE entries ADD COLUMN import_batch_id INTEGER REFERENCES import_batches(id) ON DELETE SET NULL;

CREATE UNIQUE INDEX IF NOT EXISTS idx_entries_import_hash ON entries (import_hash) WHERE import_hash IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_entries_card_id ON entries (card_id);
CREATE INDEX IF NOT EXISTS idx_attachments_entity ON attachments (entity_type, entity_id);
```
*Backfill obrigatório na `v6`:* criar registros em `credit_cards` para cada `DISTINCT card_name` não vazio em `entries` e preencher `entries.card_id`.

---

## 4. Shell Global, Navegação em Divisórias, Captura Rápida e Modo LAN

### 4.1 Topbar Unificada (`templates/partials/app_header.html`)
A barra superior mantém uma única linha limpa no desktop (`<= 64px` de altura) sem blur (`background: rgba(250, 240, 236, 0.96)`):

```text
+---------------------------------------------------------------------------------------------------+
| [Cereja] Nosso Caderninho  (P1 e P2) |  [Hoje] [Finanças] [Compras] [Casa] [Planos] [Agenda]      |
|                                      |  [Buscar /] [Alertas (2)] [Olho p] [Tema] [+ Capturar (q)] |
+---------------------------------------------------------------------------------------------------+
```

- **Divisórias (`.notebook-tabs`):** estilo abas suaves de caderno; a folha ativa destaca com fundo `--surface`, borda superior `--rose` (2px) e texto `--rose-dark`. Apenas as folhas habilitadas em `settings.enabled_modules_json` aparecem.
- **Mobile (`< 640px`):**
  - Topbar compacta exibe: `[Cereja] Nosso Caderninho`, pill `(P1 e P2)` e 3 ícones `>= 44px`: **Buscar**, **Alertas** e **Privacidade** (resolvendo o bug atual de sumirem no celular!).
  - Barra inferior fixa (`.mobile-bar`): `Hoje`, `Finanças`, `Compras`, `Casa`, `Mais` (abre gaveta leve com `Planos`, `Agenda`, `Configurações`, `Tema`, `Backup`) e botão circular `--rose` **`+`** (Captura Rápida).
- **Seletor de mês:** aparece apenas nas folhas temporais (`Finanças` e `Agenda`), mantendo `Hoje`, `Compras`, `Casa` e `Planos` mais leves e sem controles desnecessários!

### 4.2 Captura Rápida Universal (`GET /modal/quick-add`, atalho `q` ou botão `+ Capturar`)
Resolve o maior atrito de uso real: abrir um campo único e registrar qualquer coisa em 3 segundos.

```text
+----------------------------------------------------------------------+
| Captura rápida                                                   [X] |
+----------------------------------------------------------------------+
| [Gasto] [Entrada] [Comprar] [Conserto] [Tarefa] [Passeio] [Lembrete] |
|                                                                      |
| > mercado 185,40 nubank casal dia 12                                 |
|                                                                      |
| Interpretado: [Gasto] [Mercado] [R$ 185,40] [Nubank] [Casal] [Dia 12]|
|                                                                      |
| [Abrir formulário completo]                         [Salvar (Enter)] |
+----------------------------------------------------------------------+
```

- **Parser determinístico 100% Python (`services/quick_add.py`):**
  - Se o usuário escolher um chip de destino (ou começar o texto com palavra-chave como `"comprar "`, `"mercado "`, `"consertar "`, `"lembrar "`, `"tarefa "`, `"passeio "`), classifica o destino automaticamente.
  - Em modo financeiro, extrai: sinal (`+` -> `income`), valor BRL via `parse_brl_amount`, parcelas (`\b(\d{1,2})x\b`), dia (`dia \d{1,2}` ou `hoje`), responsável (`casal`, `p1`, `p2` ou nomes reais de `settings`), cartão (comparando com `credit_cards` do banco) e categoria (comparando por `norm_text` com `categories` do banco).
  - Preview atualizado via `hx-post="/quick-add/preview"` (`hx-trigger="input changed delay:160ms"`). `Enter` chama `POST /quick-add/commit`, grava no domínio certo, dispara toast Undo e atualiza a tela.

### 4.3 Central de Alertas Locais (`GET /drawer/alerts` -> `#side-drawer`)
Gaveta lateral direita (420px desktop, tela cheia mobile) agrupando alertas calculados sob demanda em `services/alerts.py`:
- **Urgentes (cereja):** contas vencidas ou vencendo em `<= 3 dias`, consertos `Urgente`, tarefas atrasadas.
- **Atenção (âmbar):** fatura fechando em `<= 3 dias`, categoria em `>= 85%` da meta, anomalia de valor (`> +25%` da mediana 6m), conta compartilhada paga sem `paid_by`, garantia/documento vencendo em `<= 30 dias`, manutenção preventiva vencida, despensa marcada `Acabou`.
- **Datas e Conquistas (matcha/peônia):** aniversário/data importante dentro da janela `remind_days_before`, item da Geladeira 30 dias liberado para decisão, objetivo atingido.
- Cada item tem botão de ação direta (`Marcar pago`, `Mandar para Mercado`, `Criar presente`, `Silenciar`).

### 4.4 Modo LAN Wi-Fi Seguro + Bloqueio por PIN
- **Variável `FINANCAS_ALLOW_LAN=1` (em `core/config.py`):**
  - Quando desligada (padrão): comportamento atual estrito em `127.0.0.1` / `localhost` / `::1` (com correção da verificação de porta em `core/security.py`).
  - Quando ligada: permite acesso de IPs privados RFC1918 (`192.168.x.x`, `10.x.x.x`, `172.16-31.x.x`) validando `origin_host == req_host` **e** `origin_port == req_port`, exibindo nas Configurações o endereço local para abrir no celular dos dois (ex.: `http://192.168.1.15:8000`) e recomendando ativar o PIN.
- **PIN opcional (`settings.pin_hash`):** hash `hashlib.scrypt` da stdlib Python + cookie `HttpOnly; SameSite=Strict` assinado via HMAC-SHA256 com chave local gerada na primeira execução em `<dir_do_db>/.session_secret` (fora do Git).

---

## 5. Especificação Detalhada das Folhas 1, 2 e 3

### 5.1 Folha 1: `Hoje` (`/`, ou `/hoje` durante transição do `S0`)

**Objetivo:** responder em 5 segundos: *"o que precisamos lembrar, fazer, comprar e acompanhar nesta semana?"* sem sobrecarregar a vista.

**Layout Desktop (`>= 1080px`):** grade assimétrica limpa `1.35fr 1fr` com no máximo 4 cartões visíveis. **Mobile (`< 640px`):** pilha vertical única na ordem: Saudação + Captura -> Mural da Geladeira -> Próximos 7 dias -> Tarefas & Compras -> Pulso Financeiro.

```text
+---------------------------------------------------------------------------------------------------+
| Bom dia, [P1] e [P2] · Terça, 29 de Dezembro                 [Check-in de Domingo] [+ Capturar]   |
+---------------------------------------------------+-----------------------------------------------+
| PROXIMOS 7 DIAS (Agenda + Contas + Datas)         | MURAL DA GELADEIRA (Recados fixados)          |
| [Hoje]  (Red)  Internet Fibra         -R$ 139,90  | [ ] Ligar p/ síndico sobre interfone   (P1)   |
| [Hoje]  (Rose) Dentista P2 15h                    | [ ] Fazer cópia da chave reserva     (Casal)  |
| [Qui 31](Amb)  Trocar filtro purificador (Casa)   | [ ] Buscar encomenda na portaria       (P2)   |
| [Sab 02](Rose) Aniversário Mãe P1 (em 4 dias!)    | + [Digitar recado rápido...           ] [Fix] |
|                -> [Adicionar presente em Compras] +-----------------------------------------------+
|                                                   | TAREFAS DA SEMANA (Rotina da casa)            |
|                                                   | Equilíbrio: P1 1h20 | P2 1h15                 |
|                                                   | [ ] Lavar banheiro (P1 · 30 min)    [Concluir]|
|                                                   | [ ] Trocar roupa de cama (P2 · 15m) [Concluir]|
|                                                   | Ver todas em Casa ->                          |
+---------------------------------------------------+-----------------------------------------------+
| COMPRAS & CASA EM RESUMO                          | PULSO DO MES (Dez/26)                         |
| · Mercado: 9 itens na lista  [Abrir lista]        | Entradas: R$ X  | Gastos: R$ Y | Livre: R$ Z  |
| · Precisamos comprar: 3 urgentes (Tênis, Lençol)  | Acerto rápido: P2 transfere R$ W para P1      |
| · Consertos abertos: 1 urgente (Chuveiro)         | [Abrir Canvas Financeiro ->] [Fechar mês]     |
+---------------------------------------------------+-----------------------------------------------+
```

- **Regras de negócio:**
  - `services/home_today.py` agrega no máximo: 8 eventos dos próximos 7 dias, 5 recados pinados (`couple_reminders WHERE is_done=0 AND is_pinned=1`), 5 tarefas pendentes da semana (`house_tasks`), contadores de mercado/compras/consertos e um resumo leve do mês financeiro atual (sem rodar histórico de 6 meses!).
  - **Check-in de Domingo (Modal 4 passos rápidos, 5 minutos):** (1) Revisar compromissos/contas da semana que entra; (2) Confirmar quem pega cada tarefa de rodízio; (3) Conferir lista de mercado/cardápio; (4) Escolher 1 conserto ou passeio foco da semana.
- **Estados vazios:** cada cartão vazio mostra uma frase curta acolhedora + 1 botão direto de criação.

---

### 5.2 Folha 2: `Finanças` (`/financas` com 4 Sub-abas)

Barra de sub-abas no topo da folha: **`Mês`** (`/financas`) | **`Cartões & Fluxo`** (`/financas/fluxo`) | **`Patrimônio`** (`/financas/patrimonio`) | **`Análises & Memórias`** (`/financas/analises`) + botões discretos **`Simular "E se?"`**, **`Importar`** e **`Fechar mês`**.

#### Sub-aba 2.1: `Mês` (`/financas`)
Mantém exatamente a experiência do Canvas atual, mas **muito mais limpa, rápida e completa**:
- **Mudança estrutural importante:** `#historico` e a visão completa do `#calendario` ganham casa própria em `Análises` e `Agenda` (mantendo um mini-bloco de "Próximos pendentes do mês" e link "Ver no Calendário"), reduzindo a altura vertical da folha `Mês` em ~35%! `#categorias` pode ficar recolhível ou em sub-aba/gaveta `Categorias` mantendo âncora `#categorias`.
- **Evoluções nesta sub-aba:**
  1. **Swaps HTMX granulares (`hx-swap-oob`):** marcar pago (`POST /entries/{id}/toggle-done`), trocar pagador (`POST /entries/{id}/paid-by`) e salvar aporte de objetivo atualizam apenas `#hub-card`, `#sobra-individual`, `#cat-node-{slug}` e `#upcoming-box` via OOB, sem recarregar `#workspace` inteiro nem perder texto de `#free-notes-area`.
  2. **Botão rápido `paid_by` inline** em `entry_row` (`templates/macros/ui.html`): em despesas marcadas como `Casal` (ou individuais pagas pelo outro), exibe um pill discreto clicável (`Pago por: P1`) que cicla `P1 -> P2 -> Conj.` via `POST /entries/{id}/paid-by`.
  3. **Divisão customizada por lançamento (`split_override_p1_pct`)** no `entry_modal.html`: toggle expansível *"Dividir diferente só este gasto"* + opção *"Já está pago/recebido"* na criação.
  4. **Acerto Acumulado (`#sobra-individual`):** mostra `"Saldo anterior"` + `"Contas pagas no mês"` + aviso `"X contas pagas sem pagador informado"` + botão **"Registrar Pix de acerto"** (`POST /settlements`) + política explícita de renda conjunta (`separate` / `offset_shared` / `split_pockets`).
  5. **Objetivos (`#objetivos`):** selo **"Reserva de Emergência"** (mostrando quantos meses de custo essencial cobre), **broto/galho SVG generativo de cerejeira** evoluindo de 0% a 100%, e recorte temporal `gm2.month <= month`.
  6. **Caderno (`#notas`):** ganha abas internas **`Cortes & Ideias`** | **`Geladeira (30 dias)`** com contagem regressiva, custo em horas de vida do casal, impacto em meses no objetivo prioritário e conversão com `month` preservado.
  7. **Ritual de Fechamento do Mês (`GET /modal/close-month`)** e **Modo Encontro Mensal do Café (`GET /financas/encontro`)**: wizard 5 passos que gera `month_closures` com carimbo visual de cereja selada no mês.

#### Sub-aba 2.2: `Cartões & Fluxo` (`/financas/fluxo`)
```text
+---------------------------------------------------------------------------------------------------+
| PROJEÇÃO DE FLUXO DE CAIXA DIÁRIO    [30d] [90d] [180d] [365d]   [Só fixos | Realista]           |
| [Gráfico SVG linha/área com marcador de menor saldo e alerta de dia negativo se < 0]              |
+---------------------------------------------------+-----------------------------------------------+
| MEUS CARTÕES DE CRÉDITO          [+ Novo cartão]  | EVENTOS ANUAIS E PROVISÕES      [+ Novo]      |
| [Nubank · Fecha 18 · Vence 25 · Melhor dia: 19]   | IPVA (Jan)      R$ 2.400/ano -> R$ 200/mês    |
| Fatura Dez: R$ 1.840 | Comprometido: R$ 4.120     | Seguro (Ago)    R$ 1.800/ano -> R$ 150/mês    |
| Limite: [=======-----] R$ 4.120 / R$ 10.000       | 13o Salário     +R$ 6.000 (50% Metas / 50%..) |
| [Ver fatura] [Pagar fatura] [Antecipar parcelas]  | Total provisão mensal sugerida: R$ 350/mês    |
+---------------------------------------------------+-----------------------------------------------+
```
- **Botão de topo:** **`Importar extrato / fatura (OFX / CSV / PDF)`** abre `/financas/importar` (fluxo 3 passos: Upload -> Revisão em lote com deduplicação `import_hash`, detecção `i/N` e criação de `import_rules` -> Confirmar com opção de desfazer `batch_id`).
- **Roteamento de compra no cartão (`services/cards.py`):** dada `purchase_date` e `card.closing_day`, se `purchase_date.day >= closing_day`, a 1ª parcela entra no mês seguinte (`shift_month(purchase_month, 1)`); caso contrário, entra no mesmo mês.

#### Sub-aba 2.3: `Patrimônio` (`/financas/patrimonio`)
- **Faixa superior (3 KPIs com `money-mask`):** `Total Ativos (Contas + Investimentos)` `-` `Total Dívidas` `=` **`Patrimônio Líquido`** + gráfico SVG de evolução mensal.
- **3 Blocos em grade responsiva:**
  1. **Contas & Carteiras (`accounts` + `transfers`):** saldo calculado vs saldo real conciliado, botão **"Conciliar saldo"** e botão **"+ Transferência interna"** (move entre contas sem afetar receitas/despesas).
  2. **Dívidas & Financiamentos (`debts`):** exibe sistema (`Price`/`SAC`), taxa, parcelas restantes e botão **"Simular amortização"** (comparando reduzir prazo vs parcela em `Decimal`).
  3. **Investimentos Simples (`investments` + `investment_snapshots`):** atualização mensal em tabela enxuta (saldo atual + aporte no mês -> calcula rendimento automático), gráfico de barras **Alocação Alvo `%` vs Real `%`** e calculadora de independência financeira.

#### Sub-aba 2.4: `Análises & Memórias` (`/financas/analises`)
- **Topo:** Índice de Saúde do Casal (0 a 100 com 5 pilares clicáveis) + Termômetro da Reserva (`X,Y meses de paz`) + Inflação Pessoal 12m + Detector de "Efeito Cafezinho".
- **Visualizações SVG puras (sem libs JS):**
  1. Evolução 6/12 meses (já existente, com `money-mask` nos deltas) + Evolução por Macrocategoria/Categoria.
  2. **Sankey Anual / Trimestral** (curvas Bézier `Rendas -> Macros -> Categorias -> Objetivos/Livre`).
  3. **Heatmap 365 dias** (intensidade diária + contagem de "Dias Verdes" sem gasto supérfluo).
  4. **Comparador de 2 Meses Quaisquer** (`select Mês A` vs `select Mês B`).
- **Rodapé afetivo:** **Pomar de Cerejas** (objetivos concluídos), **Linha do Tempo de Marcos + Humor Emocional dos Fechamentos**, link **"Retrospectiva do Ano"** (`/financas/retrospectiva?year=YYYY`) e botão **"Exportar Relatório Standalone HTML / Imprimir"**.

---

### 5.3 Folha 3: `Compras` (`/compras` com 3 Sub-abas)

**Objetivo:** unificar tudo o que o casal precisa comprar (do pão ao tênis, da cortina ao presente) com ergonomia de uma mão no celular.

#### Sub-aba 3.1: `Mercado & Reposição` (`/compras?tab=mercado`)
```text
+---------------------------------------------------------------------------------------------------+
| + [Adicionar item: Ex: Leite 2L, Sabão em pó...   ] [Corredor v] [Qtd]  [+ Adicionar]             |
+---------------------------------------------------------------------------------------------------+
| No carrinho: 4 de 11 itens · Estimado: R$ 142,50       [Fechar compra e lançar nas Finanças ->]   |
+---------------------------------------------------------------------------------------------------+
| HORTIFRUTI (3)                                                                                    |
| [x] Banana prata (1 cacho)     Último: R$ 8,90         [R$ 9,50 ]                           [x]   |
| [ ] Tomate italiano (6 un)     Último: R$ 12,40                                             [x]   |
| LIMPEZA (2)                                                                                       |
| [ ] Detergente neutro (2 un)   Último: R$ 4,50                                              [x]   |
+---------------------------------------------------------------------------------------------------+
```
- **UX de supermercado:** clicar na linha inteira (alvo `>= 48px`) alterna `in_cart` via HTMX (`hx-post="/compras/mercado/{id}/toggle"` com swap só na lista e barra do carrinho via OOB!). Itens marcados descem suavemente para o bloco "No carrinho".
- **Ponte Financeira:** clicar em **"Fechar compra e lançar nas Finanças"** abre modal pré-preenchido com a soma dos itens no carrinho (editável para o valor exato da nota fiscal), escolhe cartão/pagador, salva em `entries` (`category='Mercado'`), atualiza `grocery_price_history` para os itens com preço preenchido e limpa os itens marcados do carrinho!

#### Sub-aba 3.2: `Precisamos Comprar` (`/compras?tab=precisamos`)
- **Filtros em pílulas:** `Todos` | `Roupas` | `Casa` | `Eletrônicos` | `Presentes` + filtro por pessoa (`Casal` / `P1` / `P2`) + filtro de urgência (`Precisamos logo`, `Quando der`, `Geladeira 30d`).
- **Cartão de item (limpo e escaneável):**
  - Título + chip do dono + chip da categoria + chip de urgência.
  - Meta: tamanho/especificação (ex.: `Tam. 41 · Preto`), loja/referência, preço estimado (`money-mask`) e, se em `cooling`, contagem regressiva (*"Libera em 14 dias · Equivale a 6h20 de trabalho"*).
  - Ações diretas: **`Comprei! Virar gasto`** (abre `entry_modal` pré-preenchido com `linked_shopping_id` para marcar `status='bought'` ao salvar!), **`Virar objetivo`** (abre `goal_modal`), **`Editar`** e **`Desistimos`** (contabiliza economia evitada!).

#### Sub-aba 3.3: `Despensa & Medidas` (`/compras?tab=despensa`)
Grade em 2 colunas no desktop (empilhada no mobile):
- **Coluna A: Estoque Essencial (`pantry_items`):** itens críticos com seletor segmentado de 3 estados (`Tem` verde / `Acabando` âmbar / `Acabou` cereja). Quando clica em `Acabando` ou `Acabou`, aparece botão 1-clique **`+ Enviar para Mercado`** (cria item em `grocery_items` evitando duplicata).
- **Coluna B: Ficha de Medidas da Casa e do Casal (`home_measurements`):**
  - 3 grupos colapsáveis: **Casa** (`Colchão: 158x198 Queen`, `Vão geladeira: 72x185cm`, `Cortina sala: 3,00x2,50m`), **Medidas de P1** (`Camiseta M`, `Calça 40`, `Tênis 41`, `Anel 18`) e **Medidas de P2** (`Camiseta P`, `Calça 38`, `Tênis 36`, `Anel 14`). Edição inline rápida.

---

## 6. Especificação Detalhada das Folhas 4, 5 e 6

### 6.1 Folha 4: `Casa` (`/casa` com 3 Sub-abas)

**Objetivo:** organizar tudo que mantém o lar funcionando (rotina justa, consertos, preventivas, prestadores, garantias e dados vitais) sem clima de cobrança.

#### Sub-aba 4.1: `Tarefas & Rotina` (`/casa?tab=tarefas`)
```text
+---------------------------------------------------------------------------------------------------+
| EQUILÍBRIO DESTA SEMANA (últimos 7 dias)                                        [+ Nova tarefa]   |
| [======== P1: 2h15 (52%) ========][======= P2: 2h05 (48%) =======]              [Checklists]      |
| "Rotina bem equilibrada esta semana!"                                                             |
+---------------------------------------------------------------------------------------------------+
| PARA FAZER AGORA / ESTA SEMANA                                                                    |
| [ ] Lavar banheiro principal   · Banheiro · Semanal · Rodízio: vez de [P1] · 30 min   [Feito!]    |
| [ ] Tirar lixo reciclável      · Cozinha  · 2x/sem  · Qualquer um          · 10 min   [Feito!]    |
| [ ] Trocar lençóis             · Quarto   · Quinzenal · Juntos             · 15 min   [Feito!]    |
+---------------------------------------------------------------------------------------------------+
| CHECKLISTS REUTILIZÁVEIS (expandir ao clicar)                                                     |
| [Faxina de Sábado (0/9)]   [Receber Visitas (0/6)]   [Antes de Viajar (0/8)]   [+ Novo checklist] |
+---------------------------------------------------------------------------------------------------+
```
- **Regras de negócio (`services/house.py`):**
  - Ao clicar em **`Feito!`** (`POST /casa/tarefas/{id}/done`):
    1. Grava um registro em `house_task_logs (task_id, done_by, done_date, effort_minutes)`.
    2. Atualiza `last_done_date` e `last_done_by`.
    3. Recalcula `next_due_date` conforme `frequency` (`daily`: `+1d`, `twice_week`: `+3d`, `weekly`: `+7d`, `biweekly`: `+14d`, `monthly`: `+30d`, `once`: marca `is_active=0`).
    4. Se `assign_mode == 'rotate'`, alterna `current_assignee` (`'p1' <-> 'p2'`).
  - Se `assign_mode == 'anyone'`, um micro-seletor junto ao botão `Feito!` pergunta rapidamente quem fez (`P1` / `P2` / `Juntos`) para manter o termômetro de minutos honesto.
  - **Tom de copy obrigatório:** nunca usar rótulos punitivos ("P2 está devendo!"). Usar sempre linguagem colaborativa (*"Esta semana P1 fez 2h15 e P2 fez 2h05"*).
  - **Checklists reutilizáveis (`house_checklists`):** `items_json` guarda `[{"text": "...", "done": false}]`; botão **`Resetar checklist`** desmarca tudo em 1 clique para a próxima faxina ou viagem.

#### Sub-aba 4.2: `Consertos & Manutenção` (`/casa?tab=consertos`)
- **Bloco superior: Consertos e Pendências da Casa (`house_repairs`)**
  - Filtro rápido por status (`Em aberto`, `Orçando`, `Agendado`, `Resolvidos`) e por cômodo.
  - Cada cartão exibe: Título, Cômodo, badge de urgência (`Urgente` cereja / `Este mês` âmbar / `Sem pressa` neutro), prestador vinculado (se houver), orçamento estimado (`money-mask`), anexos (foto do defeito / orçamento PDF) e seletor de status em 1 clique.
  - Quando marcado como `Resolvido` (ou pelo botão **`Lançar gasto`**), oferece a **Ponte Conserto -> Finanças**: abre modal de lançamento pré-preenchido (`category='Moradia'` ou `'Manutenção'`, `amount=actual_cost or estimated_cost`, `title=repair.title`) e, ao salvar, grava `linked_entry_id` e atualiza `service_providers.last_price`.
- **Bloco inferior: Manutenção Preventiva Recorrente (`maintenance_plans`)**
  - Lista limpa com indicador visual de tempo restante:
    - Verde: faltam `> 30 dias`.
    - Âmbar: vence em `<= 30 dias`.
    - Cereja: vencido (*"Atrasado há 12 dias"*).
  - Botão **`Marcar feito hoje`** atualiza `last_done_date = today`, avança `next_due_date` em `interval_months` e pergunta opcionalmente se houve custo para lançar nas Finanças.

#### Sub-aba 4.3: `Pasta da Casa & Cofre` (`/casa?tab=cofre`)
Organizado em 4 cartões limpos em grade `2x2` (1 coluna no mobile):
1. **Inventário & Garantias (`home_assets`):** geladeira, máquina de lavar, notebook, sofá; exibe voltagem (`110V`/`220V`), data de compra, selo de garantia (`Garantia ativa até Ago/27` ou `Expirada`) e botão para anexar nota fiscal/manual em PDF (`attachments` com `entity_type='asset'`).
2. **Prestadores Confiáveis (`service_providers`):** busca rápida por especialidade (`Eletricista`, `Encanador`, `Chaveiro`, `Mecânico`), telefone com link `tel:` (para ligar direto do celular!), selo (`Favorito` / `Recomendado` / `Evitar`) e último valor cobrado.
3. **Dados Vitais da Casa (`home_vault` seções `house`, `contracts`, `utilities`):** contrato de aluguel/imobiliária, contato do síndico/portaria, código da conta de luz/água/gás, senha do Wi-Fi de visitas. Campos marcados com `is_sensitive=1` ficam mascarados (como `money-mask`) com botão `Mostrar`.
4. **Saúde & Pets (`home_vault` seções `health`, `pets`, `emergency`):** exibido quando `pets` ou saúde estiverem preenchidos/habilitados: convênio, tipo sanguíneo, alergias, vacinas/antipulgas do pet com data de renovação (`expires_on`) gerando alerta local.

---

### 6.2 Folha 5: `Planos` (`/planos` com 3 Sub-abas)

**Objetivo:** dar espaço bonito e funcional para o lazer, viagens, comida da semana e sonhos compartilhados.

#### Sub-aba 5.1: `Passeios & Dates` (`/planos?tab=passeios`)
```text
+---------------------------------------------------------------------------------------------------+
| O QUE VAMOS FAZER?                                 [Sortear plano para hoje!]  [+ Nova ideia]     |
| Filtros: [Todos] [Grátis] [Econômico] [Especial]  |  [Qualquer clima] [Sol] [Chuva] [Em casa]     |
+---------------------------------------------------------------------------------------------------+
| [CARD SORTEADO (aparece ao clicar em Sortear, com animação leve GSAP)]                            |
| "Piquenique no Parque Villa-Lobos" · Grátis · Sol · Meio dia · [Agendar na Agenda] [Sortear outro]|
+---------------------------------------------------------------------------------------------------+
| IDEIAS PARA FAZER (14)                                | DIÁRIO DE LUGARES QUE FOMOS (8)           |
| · Cafeteria artesanal na Vila Madalena (Econ. · Chuva)| · Bistrô do Largo (14/12 · R$ 180)        |
|   [Agendar] [Já fomos!]                               |   [Voltaria!] "Massa incrível na chuva"   |
| · Noite de pizza caseira + filme (Grátis · Em casa)   | · Trilha Pedra Grande (02/11 · R$ 40)     |
|   [Agendar] [Já fomos!]                               |   [Voltaria!] "Ir cedo antes das 8h"      |
+---------------------------------------------------------------------------------------------------+
```
- **Sorteador local (`POST /planos/passeios/sortear`):** seleciona aleatoriamente em Python (`random.choice`) entre `date_ideas WHERE status='idea'` respeitando os filtros ativos (`cost_tier`, `weather`, `duration`) e renderiza o cartão de sugestão com dois botões: **`Agendar na Agenda`** (abre modal de evento em `agenda_events` vinculado ao `date_idea`) ou **`Sortear outro`**.
- **Concluir passeio:** botão **`Já fomos!`** abre micro-modal perguntando data, `"Voltaria com certeza?"`, frase-memória e custo opcional (com checkbox `"Lançar nas Finanças"`).

#### Sub-aba 5.2: `Viagens & Projetos` (`/planos?tab=viagens`)
- **Lista de Encartes (`trips`):** cartões de viagens ou projetos especiais (*"Feriado Campos do Jordão"*, *"Reforma da Sala"*) mostrando datas, progresso da mala (`12/18 itens`), orçamento planejado vs gasto real (calculado automaticamente somando lançamentos em `entries` vinculados à `#tag` da viagem!).
- **Detalhe do Encarte (`/planos/viagens/{trip_id}`):**
  1. **Roteiro dia a dia (`trip_days`):** blocos ordenáveis por dia (`Dia 1`, `Dia 2`...) com horários/anotações.
  2. **Checklist de mala (`trip_packing`):** filtrado por `P1`, `P2` e `Casal` (ex.: documentos, carregadores, remédios), com checkboxes `>= 44px`.
  3. **Orçamento, Câmbio Offline e Acerto da Viagem:** se `currency_code != 'BRL'`, mostra conversão instantânea usando `fx_rate_to_brl` manual; lista todos os gastos com a `#tag` da viagem, barra `Gasto vs Orçamento` e **Acerto exclusivo da viagem** conforme `trips.split_mode`.
  4. **Reservas & Documentos (`attachments` com `entity_type='trip'`):** passagens, voucher do hotel, seguro viagem em PDF/imagem.

#### Sub-aba 5.3: `Cozinha & Cultura` (`/planos?tab=cozinha`)
- **Cardápio Semanal (`weekly_menu`):** grade enxuta `Seg` a `Dom` (`Almoço` / `Jantar`) selecionando uma receita cadastrada ou texto livre (*"Sobra de ontem"*, *"Restaurante"*). Navegação `< Semana anterior | Próxima semana >`.
- **Caderninho de Receitas (`recipes`):** receitas favoritas do casal com tempo de preparo, lista estruturada de ingredientes (`[{"name": "Tomate", "qty": "4 un", "aisle": "Hortifruti"}]`) e botão **`Mandar ingredientes para Mercado`** (com checkboxes para desmarcar o que já têm em casa!).
- **Estante a Dois (`media_shelf`):** abas curtas `Filmes & Séries` | `Restaurantes` | `Livros & Jogos`, com status `Queremos` / `Vendo` / `Concluído` e nota rápida.

---

### 6.3 Folha 6: `Agenda` (`/agenda` com 3 Sub-abas)

**Objetivo:** um calendário só para toda a vida do casal, sem precisar abrir um app para contas e outro para compromissos/aniversários.

#### Sub-aba 6.1: `Calendário Unificado` (`/agenda?tab=calendario`)
- Reutiliza exatamente a grade acessível `role="grid"` / `row` / `gridcell` + painel lateral `#day-panel` já construída, agora evoluída com:
  1. **Pílulas de Camadas no topo:**
     - `[x] Finanças` (Matcha entrada / Cereja gasto)
     - `[x] Compromissos` (Peônia `agenda_events`)
     - `[x] Datas Importantes` (Peônia contorno / ícone estrela SVG)
     - `[x] Casa & Manutenção` (Âmbar `house_tasks` / `maintenance_plans` / `house_repairs` agendados)
  2. **Células sempre limpas:** no desktop exibe no máximo 2 chips numéricos financeiros + 1 linha discreta de bolinhas das outras camadas; no mobile exibe apenas as bolinhas semânticas (zero poluição visual).
  3. **Painel do Dia (`#day-panel`):** agrupa os itens do dia selecionado em seções limpas (`Compromissos`, `Datas Importantes`, `Finanças`, `Casa`) com botões rápidos `+ Compromisso`, `+ Gasto` e `+ Entrada`.
  4. **Navegação por teclado ARIA:** `ArrowLeft`, `ArrowRight`, `ArrowUp`, `ArrowDown`, `Home`, `End` e `Enter` dentro do `role="grid"`.

#### Sub-aba 6.2: `Datas Importantes & Documentos` (`/agenda?tab=datas`)
- **Linha do tempo dos próximos 12 meses (`important_dates`):**
  - Ordenada por **quantos dias faltam** (`Hoje!`, `Em 4 dias`, `Em 22 dias`, `Em 3 meses`).
  - Se `origin_year` estiver preenchido, calcula automaticamente a idade ou tempo (*"Faz 4 anos de namoro!"*, *"Aniversário (32 anos)"*).
  - Para `kind IN ('birthday', 'anniversary')`: botão 1-clique **`Planejar presente`** (cria item em `shopping_items` com `group_kind='gift'`, `linked_date_id` e `estimated_price=gift_budget`!).
  - Para `kind IN ('document', 'contract', 'health')`: exibe selo de vencimento (CNH, passaporte, contrato de aluguel, vacina) e dispara alerta automático `remind_days_before` dias antes.

#### Sub-aba 6.3: `Lembretes & Combinados` (`/agenda?tab=lembretes`)
- **Coluna A: Lembretes do Casal (`couple_reminders`):** filtro `Ativos` / `Fixados na Geladeira` / `Concluídos`, botão de pino (`Fixar em Hoje`), prazo opcional e responsável.
- **Coluna B: Combinados & Sonhos do Casal (`couple_agreements`):**
  - Seções leves e afetivas em papel pautado: **Combinados da Casa** (pequenos acordos que trazem paz), **Sonhos deste Ano** e **Lista de Coisas para Viver Juntos**, com checkbox de realização que pode gerar um marco na Linha do Tempo (`couple_milestones`)!

---

## 7. Contratos Exatos das 6 Pontes Entre Módulos

Todo agente executor deve implementar estas pontes usando os contratos abaixo para que o app funcione como um único organismo:

| # | Ponte | Origem (ação do usuário) | Destino (efeito no banco/UI) | Contrato Técnico |
|---|---|---|---|---|
| **P1** | **Mercado / Compras -> Finanças** | (a) Botão `"Fechar compra e lançar"` em `Mercado`; (b) Botão `"Comprei! Virar gasto"` em `Precisamos Comprar`. | Cria `entries (kind='expense')`, atualiza `grocery_price_history`, limpa itens `in_cart=1` (ou marca `shopping_items.status='bought'` + `linked_entry_id`). | (a) `POST /compras/mercado/checkout` cria `entry` e atualiza histórico numa única transação `db_session()`. (b) `GET /modal/entry/new?from_shopping_id={id}&title=...&amount=...&owner=...` envia hidden `from_shopping_id` para `POST /entries`, que vincula e marca `bought`. |
| **P2** | **Conserto / Preventiva -> Finanças + Prestador** | Botão `"Lançar gasto"` em `house_repairs` ou modal de conclusão de `maintenance_plans`. | Cria `entries (kind='expense')`, grava `house_repairs.linked_entry_id` + `actual_cost`, e atualiza `service_providers.last_price`. | `GET /modal/entry/new?from_repair_id={id}&category=Moradia&...` envia hidden `from_repair_id` para `POST /entries`. |
| **P3** | **Data Importante -> Presente em Compras** | Botão `"Planejar presente"` em `important_dates` (na Agenda ou no cartão `Hoje`). | Cria `shopping_items (group_kind='gift', linked_date_id=..., estimated_price=gift_budget, urgency='now')`. | `POST /agenda/datas/{id}/to-gift` retorna aviso inline com link direto para `/compras?tab=precisamos&group=gift`. |
| **P4** | **Despensa / Receita -> Lista de Mercado** | (a) Botão `"+ Mercado"` em `pantry_items`; (b) Botão `"Mandar ingredientes"` em `recipes`. | Insere itens selecionados em `grocery_items` (evitando duplicata ativa por `norm_text(name)`). | (a) `POST /compras/despensa/{id}/to-grocery`; (b) `POST /planos/receitas/{id}/to-grocery` recebendo lista `selected_idx[]`. |
| **P5** | **Passeio / Viagem -> Agenda + Finanças** | (a) `"Agendar"` em `date_ideas`; (b) Criar `trips` com `tag_name` e lançar gasto na viagem. | (a) Cria `agenda_events (linked_date_idea_id=...)` e marca `date_ideas.status='planned'`; (b) Garante tag em `tags` e filtra despesas/acerto da viagem por `entry_tags`. | (a) `POST /planos/passeios/{id}/schedule`; (b) `services/plans.py:compute_trip_budget_and_split(conn, trip_id)` reutiliza `_split_amount_decimal` de `services/finance.py`. |
| **P6** | **Captura Rápida Universal (`q`) -> Qualquer Folha** | Digitar texto em `quick_add_modal.html` + `Enter`. | Roteia para `entries`, `grocery_items`, `shopping_items`, `house_repairs`, `house_tasks`, `date_ideas` ou `couple_reminders`, grava em `undo_history` e devolve `HX-Trigger: {"showToast": ...}`. | `POST /quick-add/preview` (puro, sem escrita) + `POST /quick-add/commit` (escreve + retorna OOB ou `HX-Redirect` opcional). |

---

## 8. Catálogo Completo de Rotas HTTP (Compatibilidade + Novas Rotas)

### 8.1 Regra de Compatibilidade com as 46 Rotas Existentes
- **No Sprint `S0` (Auditoria e Fundação `v3`):** `GET /` continua renderizando a tela financeira atual para que **todos os 12 testes existentes em `tests/test_app.py` passem sem alteração de contrato**, e `/financas` passa a existir como alias.
- **A partir do Sprint `S4` (Introdução da Folha `Hoje`):**
  - `GET /` passa a respeitar `settings.default_home_tab`: por padrão renderiza **Hoje** (`/hoje`), ou **Finanças** se o casal preferir abrir direto nas contas.
  - `GET /financas` (e `GET /workspace`) renderizam sempre o Canvas financeiro mensal.
  - Todos os testes antigos que validam o Canvas financeiro em `/` são atualizados explicitamente no `S4` para apontar para `/financas` (enquanto novos testes validam `/` como `Hoje`).

### 8.2 Mapa Resumido de Novas Rotas por Router

| Router | Prefixo / Rotas Principais | Propósito |
|---|---|---|
| `routers/pages.py` | `GET /`, `GET /hoje`, `GET /financas`, `GET /sw.js`, `GET /drawer/alerts`, `POST /alerts/{key}/dismiss`, `GET /lock`, `POST /unlock`, `POST /lock` | Shell das folhas, SW, alertas locais e bloqueio por PIN. |
| `routers/quick_add.py` | `GET /modal/quick-add`, `POST /quick-add/preview`, `POST /quick-add/commit` | Captura rápida universal em linguagem natural local. |
| `routers/undo.py` | `POST /undo/{undo_id}`, `POST /undo/latest` | Reversão atômica (`Ctrl+Z` / Toast Undo). |
| `routers/settlements.py` | `POST /settlements`, `DELETE /settlements/{id}` | Registro de Pix de acerto acumulado entre meses. |
| `routers/closures.py` | `GET /modal/close-month`, `POST /months/{month}/close`, `POST /months/{month}/reopen`, `GET /financas/encontro` | Ritual de fechamento, selo mensal e Modo Encontro do Café. |
| `routers/cards.py` | `GET /financas/fluxo`, `GET /fluxo/chart`, `POST/DELETE /cards`, `POST /cards/{id}/pay-statement`, `POST /cards/{id}/anticipate`, `POST/DELETE /seasonal` | Cartões reais, faturas, antecipação, sazonais e projeção 365d. |
| `routers/imports.py` | `GET /financas/importar`, `POST /imports/parse`, `POST /imports/commit`, `DELETE /imports/{batch_id}`, `POST/DELETE /import-rules` | Importador OFX/CSV/PDF + motor de regras locais. |
| `routers/wealth.py` | `GET /financas/patrimonio`, CRUD `/accounts`, `POST /accounts/{id}/reconcile`, `POST/DELETE /transfers`, CRUD `/debts`, `POST /debts/{id}/simulate`, CRUD `/investments`, `POST /investments/{id}/snapshot` | Contas, transferências internas, dívidas Price/SAC e investimentos. |
| `routers/analytics.py` | `GET /financas/analises`, `GET /financas/analises/compare`, `GET /financas/retrospectiva`, `GET /modal/simulator`, `POST /simulator/run`, `GET /report/month.html`, `GET /report/year.html` | Análises SVG, simulador "E se?", retrospectiva e relatório standalone. |
| `routers/attachments.py` | `POST /attachments`, `GET /attachments/{id}`, `DELETE /attachments/{id}` | Upload/download seguro de comprovantes, notas fiscais e reservas. |
| `routers/shopping.py` | `GET /compras`, CRUD `/compras/mercado`, `POST /compras/mercado/{id}/toggle`, `POST /compras/mercado/checkout`, CRUD `/compras/itens`, `POST /compras/itens/{id}/abandon`, CRUD `/compras/despensa`, `POST /compras/despensa/{id}/to-grocery`, CRUD `/compras/medidas` | Folha Compras inteira (Mercado, Precisamos Comprar, Despensa e Medidas). |
| `routers/house.py` | `GET /casa`, CRUD `/casa/tarefas`, `POST /casa/tarefas/{id}/done`, CRUD `/casa/checklists`, `POST /casa/checklists/{id}/toggle-item`, `POST /casa/checklists/{id}/reset`, CRUD `/casa/consertos`, CRUD `/casa/manutencoes`, `POST /casa/manutencoes/{id}/done`, CRUD `/casa/bens`, CRUD `/casa/prestadores`, CRUD `/casa/cofre` | Folha Casa inteira (Tarefas, Checklists, Consertos, Preventivas, Inventário, Prestadores e Cofre). |
| `routers/plans.py` | `GET /planos`, CRUD `/planos/passeios`, `POST /planos/passeios/sortear`, `POST /planos/passeios/{id}/schedule`, `POST /planos/passeios/{id}/done`, CRUD `/planos/viagens`, `GET /planos/viagens/{id}`, CRUD `/planos/viagens/{id}/dias`, CRUD `/planos/viagens/{id}/mala`, CRUD `/planos/cardapio`, CRUD `/planos/receitas`, `POST /planos/receitas/{id}/to-grocery`, CRUD `/planos/estante` | Folha Planos inteira (Passeios/Sorteador, Viagens/Encartes, Cardápio/Receitas e Estante). |
| `routers/agenda.py` | `GET /agenda`, `GET /agenda/day-panel`, CRUD `/agenda/eventos`, CRUD `/agenda/datas`, `POST /agenda/datas/{id}/to-gift`, CRUD `/agenda/lembretes`, `POST /agenda/lembretes/{id}/toggle`, `POST /agenda/lembretes/{id}/pin`, CRUD `/agenda/combinados`, `POST /agenda/marcos`, `GET /modal/sunday-checkin` | Folha Agenda inteira (Calendário multi-camada, Datas Importantes, Lembretes, Combinados e Check-in de Domingo). |

---

## 9. Design System Estendido, Padrões HTMX/OOB e JavaScript

### 9.1 Regras de Estilização (`static/app.css` + `static/vida.css`)
- **Não quebrar nenhum token existente** em `static/app.css`. Todo estilo das novas folhas entra em `static/vida.css` (incluído em `templates/base.html` com `?v={{ asset_version }}` e adicionado à lista de arquivos em `core/config.py:compute_asset_version()`).
- **Novos componentes visuais reutilizáveis:**
  - `.notebook-tabs` / `.notebook-tab` (`.is-active`): divisórias superiores de caderno.
  - `.subtabs-bar` / `.subtab-link`: sub-abas limpas dentro de cada folha.
  - `.life-grid-2` / `.life-grid-3`: grades fluidas que colapsam para `1fr` em `<= 820px`.
  - `.side-drawer`: gaveta lateral direita (`position: fixed; right: 0; top: 0; bottom: 0; width: min(440px, 100vw)`) com backdrop suave e fechamento por `Escape`.
  - `.toast-stack` / `.toast-card`: toast inferior fixo (`z-index: 70`, acima da `.mobile-bar`) para mensagens de sucesso e botão **Desfazer (`Ctrl+Z`)**.
  - `.grocery-row`: linha de supermercado com `min-height: 48px`, área clicável inteira e estado riscado suave.
  - `.status-pill` (`.is-green`, `.is-rose`, `.is-red`, `.is-amber`, `.is-muted`): pílula padrão para urgência, status de conserto, clima e camada da agenda.
- **Tema Noturno Opcional ("Caderno à Luz de Abajur", `html[data-theme="lamp"]`):**
  - Aplicado via pequeno script inline no `<head>` lendo `localStorage.getItem("nossas_financas_theme")` antes da pintura:
    - `--bg-canvas: #1d1417`, `--surface: #281c20`, `--surface-soft: #322328`, `--surface-tint: #3e2c32`
    - `--border: #4f3940`, `--border-strong: #87656d`
    - `--ink: #f8eeec`, `--ink-muted: #cbb7bc` (contraste `> 12:1` e `> 7.5:1`)
    - `--rose: #e36c95`, `--rose-dark: #f29ab8`, `--rose-tint: #3f222d`, `--rose-border: #6f3b4f`
    - `--green: #4fb388`, `--green-dark: #7ed4ae`, `--green-tint: #1d352c`, `--green-border: #326350`
    - `--red: #e56272`, `--red-dark: #f495a1`, `--red-tint: #402026`, `--red-border: #723640`
    - `--amber: #e2a253`, `--amber-dark: #f2c07e`, `--amber-tint: #3a2b1b`, `--amber-border: #6e4e2a`
- **Densidade Compacta (`body.density-compact`):** reduz padding vertical de `.node-row`, `.cat-summary`, `.grocery-row` e `.cal-cell` em ~25% no desktop, mantendo sempre `>= 44px` no mobile (`< 640px`).
- **Impressão (`@media print`):** oculta `.topbar`, `.mobile-bar`, `.paper-art`, botões e formulários inline; força `details.cat-node` abertos; ajusta largura `100%` e fundo branco.

### 9.2 Padrões HTMX OOB e `static/app.js`
1. **Regra de Swaps OOB em `Finanças`:** em `POST /entries/{id}/toggle-done` e `POST /entries/{id}/paid-by`, quando a requisição vier do Canvas (`hx-swap="none"` ou alvo específico), retornar apenas os fragmentos atualizados com `hx-swap-oob="outerHTML"` (`#hub-card`, `#sobra-individual`, `#cat-node-{slug}`, `#upcoming-box`), reduzindo payload em ~80% e preservando scroll, `<details>` e rascunhos não salvos.
2. **Toast + `Ctrl+Z` em `static/app.js`:**
   - Escutar `document.body.addEventListener("showToast", ...)` (disparado via header `HX-Trigger`).
   - Mostrar toast por 8 segundos com botão `Desfazer` que chama `htmx.ajax("POST", "/undo/" + detail.undo_id, ...)`.
   - Atalho global `Ctrl+Z` / `Cmd+Z` (apenas fora de `input`/`textarea`/`select`) chama `POST /undo/latest`.
3. **Preservação de rascunho livre + limpeza de `ScrollTrigger`:**
   - `snapshotWorkspaceUiState()` salva também o valor e estado `dirty` de `#free-notes-area` se `dirty === true`, restaurando após swap de `#workspace`.
   - Antes de qualquer swap em `#workspace`, se `window.ScrollTrigger`, chamar `window.ScrollTrigger.getAll().forEach(t => t.kill())` para evitar vazamento de memória.
4. **Atalhos de teclado atualizados (`shortcuts_modal.html`):**
   - `q`: Captura Rápida Universal
   - `n`: Novo lançamento financeiro
   - `/`: Busca global universal (pesquisa em Finanças, Compras, Casa, Planos e Agenda!)
   - `p`: Modo privacidade
   - `[` / `]`: Mês anterior / próximo mês
   - `t`: Voltar para mês atual (`Hoje`)
   - `Ctrl+Z`: Desfazer última ação
   - `1` a `6`: Ir direto para as 6 folhas (`Hoje`, `Finanças`, `Compras`, `Casa`, `Planos`, `Agenda`)
   - `Esc` / `?`: Fechar modal/gaveta / Ajuda

---

## 10. Playbook de Execução em 11 Sprints Atômicos (`S0` a `S10`)

Cada sprint abaixo foi recortado para caber confortavelmente no contexto de um **agente mais barato**, com escopo fechado, arquivos exatos, o que **NÃO** tocar e comando de verificação objetivo.

> **Instrução operacional para o agente executor em qualquer sprint:**
> 1. Leia a Seção 1 deste arquivo e o bloco exato do seu Sprint (`S_k`).
> 2. Antes de editar, rode `python -m unittest discover -s tests -v` para confirmar baseline verde.
> 3. Implemente **apenas** os arquivos listados no sprint. Não refatore módulos fora do escopo.
> 4. Ao terminar, rode `python -m unittest discover -s tests -v` e garanta zero falhas e zero travessões (`test_12`). Atualize `.planning/STATE.md` e `ARCHITECTURE.md` conforme `.planning/CONVENTIONS.md`.

---

### Sprint `S0`: Fechar Auditoria Pós-`ca053e6`, Migração `v3` Base e Performance (Sem Mudar Navegação Ainda)
- **Objetivo:** corrigir os 28 itens da auditoria de [IDEIAS_EVOLUCAO.md](IDEIAS_EVOLUCAO.md), acelerar `calendar-day`/`history` e preparar a migração `v3`.
- **Pré-requisitos:** commit `ca053e6`.
- **Arquivos a editar/criar:**
  - `[EDITAR]` `core/config.py`, `core/security.py`, `db.py`, `repositories/connection.py`, `repositories/migrations.py`, `repositories/entries.py`, `repositories/goals.py`, `repositories/categories.py`, `repositories/backup.py`, `services/formatting.py`, `services/finance.py`, `routers/web.py`, `routers/pages.py`, `routers/entries.py`, `routers/notes.py`, `routers/categories.py`, `routers/budgets.py`, `templates/base.html`, `templates/macros/ui.html`, `templates/partials/workspace.html`, `templates/partials/day_panel.html`, `templates/partials/history_section.html`, `templates/partials/budgets_modal.html`, `templates/partials/notes_list.html`, `templates/partials/search_results.html`, `templates/partials/entry_modal.html`, `static/app.css`, `static/app.js`, `.planning/CONVENTIONS.md`, `DESIGN.md`.
  - `[CRIAR]` `tests/test_audit_regressions.py`.
- **Checklist exato:**
  1. Corrigir porta em `_host_matches_request` (`core/security.py`) e espaços/quebras em `sanitize_csv_cell`.
  2. Corrigir `BR_THOUSANDS_ONLY_RE` (`"0.500"`) em `services/formatting.py` + adicionar `normalize_search_text` e registrar `norm_text` em `get_conn()` (`repositories/connection.py`).
  3. Corrigir `ROUND_HALF_UP` em `_split_amount_decimal`, agrupamento case-insensitive de `cat_map`, recorte `gm2.month <= ?` em `repositories/goals.py`, `end_month` vs `installment_total` em `delete_entry(..., scope='from_month')` e `as_uri()` no backup.
  4. Remover `conn.executescript()` misturado em migrações e implementar `_migration_v3` (Seção 3.2) com backfill de `entries.category_id` e atualização de `BACKUP_TABLES`.
  5. Criar `build_day_panel_context` leve para `GET /calendar-day` e otimizar `build_history_series` para consultas em lote na mesma conexão.
  6. Unificar `update_entry_route` numa única transação sem criar linhas fantasma vazias em `entry_months`; preservar `macro`, `status`, `q`, `h` em mutações e `month` nos botões de `notes_list.html`.
  7. Corrigir `money-mask` em `history_section.html` e `budgets_modal.html`, deduplicar `day_panel.html` com macro `entry_row` e `.notes-row` em `app.css`, adicionar `?v=` em `manifest.webmanifest`, exibir Busca/Privacidade no mobile e `:focus-within` no seletor de mês, salvar rascunho livre + limpar `ScrollTrigger` em `app.js`, e expor botão inline de `paid_by` em `entry_row`.
- **O que NÃO tocar:** ainda não criar as novas folhas `Hoje`, `Compras`, `Casa`, `Planos` ou `Agenda` (manter `GET /` renderizando o workspace financeiro).
- **Aceite e verificação:** `python -m unittest discover -s tests -v` passando todos os 12 testes originais + `test_audit_regressions.py` (mínimo 15 novos testes).

---

### Sprint `S1`: Casal 2.0 (Acerto Acumulado, Divisão por Item, Fechamento do Mês, Geladeira 30d e Desfazer `Ctrl+Z`)
- **Objetivo:** completar as regras avançadas de casal no financeiro e adicionar rede de segurança (`Undo` + `OOB`).
- **Pré-requisitos:** `S0`.
- **Arquivos a criar/editar:**
  - `[CRIAR]` `repositories/undo.py`, `repositories/settlements.py`, `repositories/closures.py`, `services/undo.py`, `routers/undo.py`, `routers/settlements.py`, `routers/closures.py`, `templates/partials/close_month_modal.html`, `templates/financas/encontro.html`, `tests/test_couple_finance_v3.py`.
  - `[EDITAR]` `app.py`, `services/finance.py`, `routers/entries.py`, `routers/notes.py`, `routers/settings.py`, `templates/base.html`, `templates/partials/workspace.html`, `templates/partials/entry_modal.html`, `templates/partials/settings_modal.html`, `templates/partials/notes_list.html`, `static/app.js`, `static/app.css`.
- **Checklist exato:**
  1. Implementar `settlements` (saldo acumulado de meses anteriores + botão `"Registrar Pix de acerto"` + alerta de contas pagas sem `paid_by` + incluir gastos individuais pagos pelo outro parceiro no acerto).
  2. Suportar `split_override_p1_pct` em `entry_modal.html` e `couple_income_policy` (`separate`, `offset_shared`, `split_pockets`) em `settings_modal.html` + checkbox `"Já pago/recebido"` ao criar lançamento.
  3. Implementar swaps HTMX OOB em `toggle-done` e `paid-by`.
  4. Implementar pilha `undo_history` + toast inferior + `Ctrl+Z` para exclusões e marcações rápidas.
  5. Implementar aba `Geladeira (30 dias)` em `#notas` (`kind='wish'`) com contagem regressiva e economia evitada.
  6. Implementar Ritual de Fechamento do Mês (`month_closures`, wizard 5 passos + carimbo visual no mês) e tela `/financas/encontro` (Modo Encontro Mensal do Café).
- **O que NÃO tocar:** tabelas `v4`/`v5`/`v6` (Compras, Casa, Cartões reais, Patrimônio).
- **Aceite e verificação:** `python -m unittest discover -s tests -v` verde com `test_couple_finance_v3.py`.

---

### Sprint `S2`: Shell Multi-Folhas (Divisórias do Caderninho) + Captura Rápida Universal (`q`) + Alertas Locais
- **Objetivo:** introduzir a arquitetura de divisórias das 6 folhas, `static/vida.css`, Captura Rápida Universal e gaveta de Alertas Locais mantendo `Finanças` 100% operacional em `/financas`.
- **Pré-requisitos:** `S1`.
- **Arquivos a criar/editar:**
  - `[CRIAR]` `services/quick_add.py`, `services/alerts.py`, `routers/quick_add.py`, `templates/partials/app_header.html`, `templates/partials/mobile_bar.html`, `templates/partials/quick_add_modal.html`, `templates/partials/alerts_drawer.html`, `static/vida.css`.
  - `[EDITAR]` `app.py`, `core/config.py`, `routers/web.py`, `routers/pages.py`, `routers/settings.py`, `templates/base.html`, `templates/index.html`, `templates/partials/workspace.html`, `templates/partials/settings_modal.html`, `static/app.js`.
- **Checklist exato:**
  1. Extrair header global para `app_header.html` com divisórias (`Hoje`, `Finanças`, `Compras`, `Casa`, `Planos`, `Agenda`) respeitando `settings.enabled_modules_json` (exibindo só módulos já implementados ou placeholder limpo controlado por flag).
  2. Atualizar `mobile_bar.html` com barra inferior + menu `Mais`, garantindo Busca, Alertas e Privacidade acessíveis em `320px`.
  3. Adicionar configuração `"Módulos ativos do caderninho"` e `"Tela inicial"` em `settings_modal.html`.
  4. Implementar `Quick Add` (`GET /modal/quick-add`, `POST /quick-add/preview`, `POST /quick-add/commit`, atalho `q`) funcionando inicialmente para Gastos/Entradas/Notas (e extensível nos próximos sprints).
  5. Implementar Gaveta de Alertas Locais (`#side-drawer`, `GET /drawer/alerts`) com vencimentos `<= 3d`, metas `>= 85%`, contas sem `paid_by` e itens da Geladeira liberados.
  6. Adicionar atalhos `1..6` e `t` em `static/app.js` e incluir `vida.css` no hash de `ASSET_VERSION`.
- **O que NÃO tocar:** ainda não implementar rotas CRUD de `Compras`, `Casa`, `Planos` ou `Agenda`.
- **Aceite e verificação:** zero overflow em `320px`..`1440px`, todos os testes passando, `/financas` e `/workspace` funcionando com `HX-Push-Url`.

---

### Sprint `S3`: Folha `Compras` Completa (Migração `v4` Parte Compras + Mercado + Precisamos Comprar + Despensa & Medidas)
- **Objetivo:** entregar a Folha 3 (`/compras`) completa, otimizada para celular no supermercado, com Pontes `P1` (Compra -> Finanças) e `P4` (Despensa -> Mercado).
- **Pré-requisitos:** `S2`.
- **Arquivos a criar/editar:**
  - `[CRIAR]` `repositories/shopping.py`, `services/shopping.py`, `routers/shopping.py`, `templates/shopping/page.html`, `templates/shopping/tab_mercado.html`, `templates/shopping/tab_precisamos.html`, `templates/shopping/tab_despensa_medidas.html`, `templates/shopping/checkout_modal.html`.
  - `[EDITAR]` `app.py`, `repositories/migrations.py` (adicionar `_migration_v4` completo com tabelas de Compras + Casa), `repositories/backup.py` (`BACKUP_TABLES`), `routers/entries.py` (suporte a `from_shopping_id` na Ponte `P1`), `services/quick_add.py` (suporte a `comprar` e `mercado`), `services/alerts.py` (despensa `Acabou`), `routers/pages.py` (busca universal incluindo `shopping_items` e `grocery_items`), `tests/test_life_modules.py`.
- **Checklist exato:**
  1. Implementar `_migration_v4` (Seção 3.3 completa).
  2. Implementar Aba `Mercado & Reposição` agrupada por corredor, último preço pago (`grocery_price_history`), toggle `in_cart` com alvo `>= 48px` e `POST /compras/mercado/checkout` criando gasto em `entries` numa transação única.
  3. Implementar Aba `Precisamos Comprar` (roupas, casa, eletrônicos, presentes) com filtros por tipo/dono/urgência, Geladeira 30d e botões `"Comprei! Virar gasto"` (`from_shopping_id`) e `"Virar objetivo"`.
  4. Implementar Aba `Despensa & Medidas` com 3 estados (`Tem`/`Acabando`/`Acabou`) + botão `"+ Mercado"` e ficha editável de Medidas da Casa e Numerações de P1/P2.
- **O que NÃO tocar:** telas de `Casa`, `Planos`, `Agenda`, `Cartões` e `Patrimônio`.
- **Aceite e verificação:** testes em `test_life_modules.py` cobrindo checkout do mercado -> `entries`, compra -> `entries` (marcando `bought`), despensa -> mercado sem duplicata e medidas.

---

### Sprint `S4`: Folha `Casa` Completa (Tarefas com Rodízio, Checklists, Consertos, Preventivas e Cofre) + Folha `Hoje`
- **Objetivo:** entregar a Folha 4 (`/casa`) completa com Ponte `P2` (Conserto -> Finanças) e ativar a Folha 1 (`/hoje` e `/`) como capa calma do caderninho.
- **Pré-requisitos:** `S3` (tabelas `v4` já criadas).
- **Arquivos a criar/editar:**
  - `[CRIAR]` `repositories/house.py`, `services/house.py`, `routers/house.py`, `services/home_today.py`, `templates/house/page.html`, `templates/house/tab_tarefas.html`, `templates/house/tab_consertos.html`, `templates/house/tab_cofre.html`, `templates/today/page.html`, `templates/today/partials/...`.
  - `[EDITAR]` `app.py`, `routers/pages.py` (`/` respeitando `default_home_tab`, `/hoje`, `/financas`), `routers/entries.py` (`from_repair_id` da Ponte `P2`), `services/quick_add.py` (conserto/tarefa), `services/alerts.py` (consertos urgentes, tarefas atrasadas, preventivas e garantias vencendo), `tests/test_app.py` (atualizar rotas de Canvas se necessário) e `tests/test_life_modules.py`.
- **Checklist exato:**
  1. Implementar Aba `Tarefas & Rotina`: CRUD, `POST /casa/tarefas/{id}/done` com rodízio automático `p1 <-> p2`, recálculo de `next_due_date`, termômetro de equilíbrio em minutos (últimos 7 dias) e Checklists reutilizáveis com botão `Resetar`.
  2. Implementar Aba `Consertos & Manutenção`: quadro por cômodo/status, Ponte `P2` para `entries` atualizando `service_providers.last_price`, e `maintenance_plans` com contador visual de vencimento.
  3. Implementar Aba `Pasta da Casa & Cofre`: `home_assets` (com garantias), `service_providers` (com link `tel:`), `home_vault` (com máscara em itens `is_sensitive=1` e bloco opcional `Saúde & Pets`).
  4. Implementar Folha 1 `Hoje` (`/hoje` e `/`) com os 4 blocos calmos (Seção 5.1).
- **O que NÃO tocar:** migrações `v5` e `v6` (`Planos`, `Agenda`, `Cartões`, `Patrimônio`).
- **Aceite e verificação:** testes completos de rodízio de tarefas, cálculo de minutos, conserto -> gasto + prestador, preventiva avançando data e renderização de `/hoje` + `/financas`.

---

### Sprint `S5`: Folha `Planos` (Passeios, Sorteador, Viagens, Cardápio/Receitas, Cultura) e Folha `Agenda` (Migração `v5`)
- **Objetivo:** entregar as Folhas 5 (`/planos`) e 6 (`/agenda`), conectando o calendário unificado por camadas, datas importantes, lembretes na geladeira de `Hoje` e Pontes `P3`, `P4` e `P5`.
- **Pré-requisitos:** `S4`.
- **Arquivos a criar/editar:**
  - `[CRIAR]` `repositories/plans.py`, `repositories/agenda.py`, `services/plans.py`, `services/agenda.py`, `routers/plans.py`, `routers/agenda.py`, `templates/plans/*`, `templates/agenda/*`.
  - `[EDITAR]` `app.py`, `repositories/migrations.py` (`_migration_v5` da Seção 3.4), `repositories/backup.py`, `services/home_today.py` (injetar `agenda_events`, `important_dates` e `couple_reminders` pinados na capa `Hoje`!), `services/quick_add.py` (lembrete/passeio), `services/alerts.py` (aniversários/documentos), `routers/pages.py` (busca universal completa nos 6 domínios), `static/app.js` (setas de teclado no `role="grid"`), `tests/test_life_modules.py`.
- **Checklist exato:**
  1. Implementar `_migration_v5` e atualizar `BACKUP_TABLES`.
  2. Implementar `Planos`: Passeios & Dates + Sorteador local + Diário de Lugares; Viagens & Projetos (encarte completo com roteiro, mala, câmbio offline e acerto por tag); Cozinha (cardápio semanal + receitas com envio de ingredientes para Mercado) & Estante.
  3. Implementar `Agenda`: Calendário multi-camada (`Finanças`, `Compromissos`, `Datas Importantes`, `Casa`) com navegação por setas; Datas Importantes com contagem regressiva e Ponte `P3` (`Planejar presente`); Lembretes (com pino para a Geladeira de `Hoje`), Combinados & Sonhos e Modal `Check-in de Domingo`.
- **O que NÃO tocar:** migração `v6` (cartões reais, importador, patrimônio).
- **Aceite e verificação:** todas as 6 folhas e todas as 6 pontes operando ponta a ponta com testes verdes em `test_life_modules.py`.

---

### Sprint `S6`: Migração `v6`, Cartões de Crédito Reais, Eventos Sazonais e Projeção de Fluxo de Caixa 365d
- **Objetivo:** entregar a Sub-aba `Finanças > Cartões & Fluxo` (`/financas/fluxo`) com cartões reais, ciclo fechamento/vencimento, antecipação, sazonais e projeção diária de caixa.
- **Pré-requisitos:** `S5` (ou `S2` se priorizar financeiro antes de `S3-S5`).
- **Arquivos a criar/editar:**
  - `[CRIAR]` `repositories/cards.py`, `repositories/seasonal.py`, `repositories/tags.py`, `services/cards.py`, `services/forecast.py`, `routers/cards.py`, `templates/financas/subnav.html`, `templates/financas/fluxo.html`, `tests/test_cards_imports_forecast.py`.
  - `[EDITAR]` `app.py`, `repositories/migrations.py` (`_migration_v6` completa da Seção 3.5 com backfill `card_name -> credit_cards`), `repositories/backup.py`, `repositories/entries.py`, `routers/entries.py` (roteamento `purchase_date` + ações em lote + `#tags` + modelos rápidos), `templates/partials/entry_modal.html`, `services/alerts.py` (fatura fechando).
- **Checklist exato:**
  1. Implementar `_migration_v6` com backfill seguro de `credit_cards`.
  2. Implementar ciclo de cartão (`purchase_date` -> fatura certa), limite comprometido (somando parcelas futuras abertas), melhor dia de compra, `Pagar fatura` e `Antecipar parcelas`.
  3. Implementar `seasonal_events` (IPVA/IPTU/13º com provisão mensal) e gráfico SVG de **Fluxo de Caixa Diário 30/90/180/365d** (`services/forecast.py`), exibindo chip de alerta no Hub quando houver dia negativo previsto.
  4. Ativar `#tags`, modelos rápidos (`entry_templates`) e ações em lote (`POST /entries/batch`).
- **O que NÃO tocar:** parsers OFX/CSV/PDF (`S7`) e Patrimônio (`S8`).
- **Aceite e verificação:** testes determinísticos de fechamento/vencimento, limite com parcelas futuras, antecipação e projeção 365d em `test_cards_imports_forecast.py`.

---

### Sprint `S7`: Importador Inteligente Local (`OFX` / `CSV` BR / `PDF`) e Motor de Regras Aprendidas
- **Objetivo:** eliminar digitação manual de faturas e extratos bancários brasileiros 100% offline.
- **Pré-requisitos:** `S6`.
- **Arquivos a criar/editar:**
  - `[CRIAR]` `repositories/imports.py`, `services/importers/__init__.py`, `services/importers/ofx_parser.py`, `services/importers/csv_profiles.py`, `services/importers/pdf_parser.py`, `services/importers/rule_engine.py`, `routers/imports.py`, `templates/financas/importar.html`.
  - `[EDITAR]` `app.py`, `requirements.txt` (adicionar `pypdf` pinado se desejado), `tests/test_cards_imports_forecast.py`.
- **Checklist exato:**
  1. Implementar parser `OFX/SGML` puro Python (sem dependência externa) + perfis `CSV` (Nubank, Inter, Itaú, Bradesco, Santander, C6 + mapeador genérico) + parser `PDF` opcional (`try: import pypdf`).
  2. Implementar `import_hash` determinístico para deduplicação, regex de detecção de parcelas (`(\d{1,2})\s*/\s*(\d{1,2})`) ajustando `start_month`, e `rule_engine.py` aplicando `import_rules` + similaridade local (`difflib`).
  3. Implementar fluxo UI 3 passos (Upload -> Revisão em lote com salvamento de novas regras -> Commit transacional + `DELETE /imports/{batch_id}` para desfazer lote inteiro).
- **O que NÃO tocar:** Patrimônio (`S8`) e Análises (`S9`).
- **Aceite e verificação:** fixtures sintéticas de OFX e CSV bancário em `tests/test_cards_imports_forecast.py` validando deduplicação, parcelas `3/10`, regras aprendidas e rollback de lote.

---

### Sprint `S8`: Patrimônio Líquido (Contas, Transferências, Dívidas Price/SAC, Investimentos) e Anexos Locais
- **Objetivo:** entregar a Sub-aba `Finanças > Patrimônio` (`/financas/patrimonio`) e o sistema universal de anexos/comprovantes locais (`attachments/`).
- **Pré-requisitos:** `S6` (tabelas `v6` já criadas).
- **Arquivos a criar/editar:**
  - `[CRIAR]` `repositories/wealth.py`, `repositories/attachments.py`, `services/wealth.py`, `routers/wealth.py`, `routers/attachments.py`, `templates/financas/patrimonio.html`, `tests/test_wealth_analytics.py`.
  - `[EDITAR]` `app.py`, `.gitignore` (`attachments/`), `core/config.py` (`ATTACHMENTS_DIR`), `requirements.txt` (`pillow` opcional para otimizar fotos), `templates/partials/entry_modal.html`, `templates/house/tab_consertos.html`, `templates/house/tab_cofre.html`, `templates/plans/trip_detail.html`, `services/alerts.py` (garantias em `attachments`).
- **Checklist exato:**
  1. Implementar `accounts` (conciliação de saldo real) e `transfers` (sem inflar receitas/despesas).
  2. Implementar `debts` com cálculos exatos em `Decimal` de **Tabela Price e SAC** + simulador de amortização (prazo vs parcela).
  3. Implementar `investments` + `investment_snapshots` (rendimento mensal, alocação alvo vs real e evolução do patrimônio líquido).
  4. Implementar upload/visualização/exclusão segura em `routers/attachments.py` (UUID, validação de extensão + magic bytes, limite 5 MB, proibido servir `.html`/`.svg`, `X-Content-Type-Options: nosniff`).
- **O que NÃO tocar:** Análises avançadas (`S9`).
- **Aceite e verificação:** testes em `test_wealth_analytics.py` validando Price/SAC, saldo líquido, transferências neutras e segurança de upload (rejeitando `.svg`/`.html`/arquivos > 5 MB).

---

### Sprint `S9`: Inteligência Financeira Local, Simulador "E se?", Análises SVG, Retrospectiva e Relatórios
- **Objetivo:** entregar a Sub-aba `Finanças > Análises & Memórias` (`/financas/analises`), o Laboratório "E se?" e relatórios standalone.
- **Pré-requisitos:** `S6` e `S8`.
- **Arquivos a criar/editar:**
  - `[CRIAR]` `services/intelligence.py`, `services/simulator.py`, `services/analytics.py`, `services/reports.py`, `routers/analytics.py`, `templates/financas/analises.html`, `templates/financas/retrospectiva.html`, `templates/financas/report_standalone.html`, `templates/partials/simulator_modal.html`.
  - `[EDITAR]` `app.py`, `services/alerts.py` (integrar anomalias e assinaturas zumbi), `services/finance.py` (Pomar SVG dos objetivos + recomendações Caderno -> Objetivos + horas de vida + Mesada sem culpa), `tests/test_wealth_analytics.py`.
- **Checklist exato:**
  1. Implementar `services/intelligence.py`: detector de anomalias (mediana + MAD), assinaturas sem revisão, duplicidades, Termômetro da Reserva, Saúde Financeira (0 a 100 em 5 pilares transparentes), Inflação Pessoal 12m e Efeito Cafezinho.
  2. Implementar `services/simulator.py` em memória (5 cenários + Pacotes de Mudança de Fase: *Morar juntos*, *Pet*, *Carro*, *Apartamento*, *Filho*).
  3. Implementar gráficos SVG inline puros: **Sankey Anual**, **Heatmap 365 dias** (+ Dias Verdes), **Evolução por Macro/Categoria 12m** e **Comparador de 2 Meses Quaisquer**.
  4. Implementar **Retrospectiva Anual**, **Pomar de Cerejas SVG** e **Relatório Standalone HTML (`/report/month.html` e `/report/year.html`)**.
- **O que NÃO tocar:** PIN, criptografia e Service Worker (`S10`).
- **Aceite e verificação:** testes cobrindo anomalias, saúde financeira, simulador sem escrita no DB, Sankey/Heatmap com dados vazios e cheios, e HTML standalone autocontido.

---

### Sprint `S10`: Segurança Local (PIN + LAN + Backup Criptografado), PWA SW, Tema Noturno, Print e Benchmark 5k
- **Objetivo:** blindar o app para uso real em notebook + celulares no Wi-Fi de casa, finalizar PWA/UX e provar performance em larga escala.
- **Pré-requisitos:** `S0` a `S9`.
- **Arquivos a criar/editar:**
  - `[CRIAR]` `static/sw.js`, `static/icons/icon-192.png`, `static/icons/icon-512.png`, `static/icons/icon-maskable-512.png`, `templates/partials/lock_screen.html`, `tests/test_perf_concurrency.py`.
  - `[EDITAR]` `core/config.py`, `core/security.py` (LAN + sessão PIN `scrypt` + HMAC), `repositories/backup.py` (backup criptografado `.nfbackup` + `.zip` com anexos + auto-backup diário + `PRAGMA quick_check`), `routers/pages.py` (`/sw.js`, `/lock`, `/unlock`, `/backup/export-encrypted`), `static/manifest.webmanifest`, `static/app.css`, `static/app.js`, `templates/base.html`, `templates/partials/backup_modal.html`, `templates/partials/settings_modal.html`.
- **Checklist exato:**
  1. Implementar `FINANCAS_ALLOW_LAN=1` seguro em `core/security.py` + bloqueio opcional por PIN (`scrypt` + cookie `HttpOnly; SameSite=Strict` + script CLI de reset local).
  2. Implementar backup criptografado opcional (`.nfbackup`) + pacote `.zip` com `attachments/` + auto-backup diário silencioso + `PRAGMA quick_check` em `/health`.
  3. Gerar ícones PNG via Python `Pillow`, registrar `static/sw.js` cacheando **apenas** `/static/*?v=*` com fallback amigável se o servidor local estiver desligado.
  4. Adicionar **Tema Noturno "Luz de Abajur"** (validado em WCAG AA via teste automatizado de luminância!), **Densidade Compacta** e `@media print`.
  5. Criar `tests/test_perf_concurrency.py`: concorrência multi-thread SQLite, fuzzing de parsers e benchmark com **5.000 lançamentos em 60 meses** garantindo resposta de `/financas` e `/hoje` abaixo de `150ms` em ambiente local.
- **Aceite e verificação:** suíte inteira verde (`python -m unittest discover -s tests -v`), auditoria visual em `1440px`, `1024px`, `820px`, `390px` e `320px` (modo claro + modo noturno), zero travessões (`test_12`) e zero requisições externas.

---

## 11. Checklist Rápido de Como Acionar Agentes Mais Baratos

Ao iniciar qualquer sprint `S_k` com um agente mais econômico, passe este comando curto:

> *"Implemente exatamente o **Sprint `S_k`** descrito em `ARQUITETURA_NOSSO_CADERNINHO.md`. Respeite integralmente a Seção 1 (100% Python offline, zero travessões, zero emojis na UI, zero leitura de `financas.db`, testes em banco temporário) e o recorte 'O que NÃO tocar'. Ao concluir, rode `python -m unittest discover -s tests -v`, corrija qualquer erro e atualize `.planning/STATE.md`."*
