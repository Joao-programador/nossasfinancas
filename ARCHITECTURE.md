# ARCHITECTURE.md

## 1. Visão Geral
**Nosso Caderninho (Nossas Finanças)** segue arquitetura **Hypermedia-Driven** 100% Python em camadas (`core/`, `repositories/`, `services/`, `routers/`), com `app.py` enxuto registrando `20` routers de domínio (`221` decorators `@router.*`). Todos os assets frontend (`HTMX 2.0.4`, `Alpine.js 3.14.8`, `GSAP 3.12.7`, `ScrollTrigger`, fontes `DM Sans` e `Kalam`) ficam vendorizados em `static/vendor/`.

```mermaid
flowchart LR
    U["Navegador + PWA SW (static/sw.js apenas /static/*)"] -->|"HTTP / CSRF / PIN gate"| M["Middleware (core/security.py)"]
    M --> R["22 Routers (routers/*.py)"]
    R --> S["23 Services (services/*.py)"]
    S --> D["22 Repositories (repositories/*.py)"]
    D --> DB["SQLite v6 (54 tabelas, FINANCAS_DB_PATH)"]
    R --> J["54 Templates Jinja2 (templates/)"]
    J -->|"HTML parcial / 422 inline / HX-Push-Url / OOB"| U
```

## 2. Banco de Dados (`PRAGMA user_version = 6`, `54` tabelas)
Migrações idempotentes e transacionais (sem `executescript`) em `repositories/migrations.py`, com backup automático em `<dir_do_db>/backups/` antes de evoluir versões antigas:

- **`v1`:** consolidação de metas em `categories.target_pct`, `macro_categories`, `entry_months`, `goal_months`, `notes_plan`.
- **`v2`:** `month_settings`, colunas de cartão/parcelas/`default_paid_by` em `entries`, `actual_amount`/`paid_by` em `entry_months`, `due_month` em `goals`.
- **`v3`:** `undo_log`, `settlements`, `month_closures`, `dismissed_alerts`, colunas estendidas de `settings`, `split_override_p1_pct` em `entries`, campos `wish_*` em `notes_plan` e índices compostos.
- **`v4`:** colunas de personalização em `settings` (`custom_labels_json`, `custom_lists_json`, `paper_style`, `accent_palette`) e tabelas de **Compras** e **Casa** (`grocery_items`, `pantry_items`, `shopping_items`, `partner_sizes`, `house_tasks`, `house_repairs`, `maintenance_plans`, `home_assets`, `vault_items`, `service_providers`, etc., sem `CHECK` rígido em listas personalizáveis).
- **`v5`:** tabelas de **Planos** e **Agenda** (`date_ideas`, `trips`, `trip_days`, `trip_packing`, `trip_expenses`, `recipes`, `media_shelf`, `agenda_events`, `important_dates`, `couple_reminders`, `sunday_checkins`, etc.).
- **`v6`:** finanças avançadas (`credit_cards`, `card_statements`, `seasonal_events`, `import_batches`, `import_rules`, `accounts`, `transfers`, `debts`, `debt_amortizations`, `investments`, `investment_snapshots`, `tags`, `entry_tags`, `entry_templates`, `category_rollovers`, `attachments`), FKs opcionais em `entries` e backfill automático de `card_name` para `credit_cards`.

### Caminho, Journal e Backups
- `FINANCAS_DB_PATH` define o caminho do banco (padrão: `financas.db` na raiz); `FINANCAS_ATTACHMENTS_DIR` define a pasta de anexos (padrão: `<dir_do_db>/attachments`).
- Fora do OneDrive: `PRAGMA journal_mode = WAL`; dentro do OneDrive: `DELETE`.
- `repositories/backup.py`: snapshot diário automático, backup/restore JSON cobrindo todas as `54` tabelas em ordem segura de FK, `.zip` com `backup.json` + `attachments/` (sem path traversal/symlinks), `.nfbackup` cifrado (`NFBK1\n` + PBKDF2-SHA256 200k + AES-GCM via `cryptography`) e `PRAGMA quick_check` exposto em `GET /health`.

## 3. Organização de Módulos

- **`core/`:** `config.py` (caminhos, `ALLOW_LAN`, `ASSET_VERSION` incluindo `sw.js` e ícones PNG), `customization.py` (labels/listas/paletas/papéis), `security.py` (Host/LAN, CSRF estrito por porta, CSP, `scrypt` + HMAC-SHA256 cookie de sessão PIN).
- **`routers/` (221 decorators `@router.*`):**
  - Core/shell: `pages.py` (22: `/`, `/financas`, `/health`, `/sw.js`, `/lock`, `/unlock`, `/logout`, `/settings/pin`, `/backup.*`, `/export.csv`, `/search`, `/history`, `/calendar-day`), `web.py` (`build_shell_context`, Jinja filters), `customize.py` (3), `undo.py` (2), `quick_add.py` (5).
  - Finanças: `cards.py` (15, registrado **antes** de `entries.router` para que `POST /entries/batch` não seja capturado por `POST /entries/{entry_id}`), `entries.py` (7), `settings.py` (4), `goals.py` (8), `budgets.py` (3), `notes.py` (6), `categories.py` (7), `settlements.py` (2), `closures.py` (4), `imports.py` (6), `wealth.py` (16), `attachments.py` (4), `analytics.py` (7).
  - Folhas de vida: `home.py` (2), `shopping.py` (22), `house.py` (29), `plans.py` (28), `agenda.py` (19).
- **`services/`:** `formatting.py`, `finance.py`, `undo.py`, `quick_add.py`, `alerts.py` (integra vencimentos, metas, despensa, consertos, manutenções, garantias de `home_assets` e `attachments`, datas importantes, fechamento de cartão e `category_spikes` de `intelligence.py`), `home_today.py`, `shopping.py`, `house.py`, `plans.py`, `agenda.py`, `cards.py`, `forecast.py`, `wealth.py`, `intelligence.py`, `simulator.py`, `analytics.py`, `reports.py` e `importers/` (`ofx_parser.py`, `csv_profiles.py`, `pdf_parser.py`, `rule_engine.py`).
- **`scripts/reset_pin.py`:** utilitário CLI local para recuperar acesso caso o PIN seja esquecido.

## 4. Segurança e PWA Offline
- **CSRF e Host guard:** `POST`/`PUT`/`PATCH`/`DELETE` exigem mesma origem/porta; `FINANCAS_ALLOW_LAN=1` libera exclusivamente IPs privados RFC1918 + `.local`.
- **PIN opcional:** `hashlib.scrypt` (`N=16384, r=8, p=1`), salt de 16 bytes, cookie `nf_session` (`HttpOnly; SameSite=Strict`) assinado por `<dir_do_db>/.session_secret`.
- **Anexos:** whitelist `{.pdf, .png, .jpg, .jpeg, .webp}`, limite 5 MB, conferência de *magic bytes*, nome salvo com `uuid4().hex`, `X-Content-Type-Options: nosniff` e checagem de contenção dentro de `ATTACHMENTS_DIR`.
- **Service Worker (`static/sw.js`):** Cache-First apenas em GET mesmo-origin `/static/*` (exceto `/static/sw.js`); Network-Only absoluto para todas as rotas de dados/HTML/mutações, com página offline acolhedora quando o servidor local está parado.
- **CSV / HTML standalone:** sanitização contra *formula injection* em CSV e escape/ausência de URLs externas em relatórios standalone.

## 5. Suíte de Testes (7 arquivos, 50 testes)
- `tests/test_app.py` (12): parser `Decimal`, slugs, offline/CSP, teto `100%`, macros, parcelas/acerto, trava de objetivos, notas, CSRF/backup/CSV, migração `v0`, busca/histórico, zero travessões.
- `tests/test_audit_regressions.py` (16): regressões pós-`ca053e6` (porta CSRF, transação atômica, `norm_text`, 404 macro, backup com `#`, `calendar-day` leve).
- `tests/test_couple_finance_v3.py` (6): override de divisão por lançamento, Undo, fechamento/selo, Geladeira 30 dias, Quick Add e alertas, configurações estendidas.
- `tests/test_life_modules.py` (4): render das 6 folhas + personalização + pontes `P1`..`P5` + busca universal.
- `tests/test_cards_imports_forecast.py` (4): roteamento de fatura, limite comprometido, pagamento/antecipação, sazonais, forecast 30..365d, OFX/CSV/parcelas/regras/rollback e `/entries/batch`.
- `tests/test_wealth_analytics.py` (3): contas/transferências neutras/Price-SAC/investimentos, segurança de anexos (rejeita `.svg`, `.html`, PDF falso, `>5MB`), anomalias, saúde, simulador sem escrita no DB e relatórios HTML offline.
- `tests/test_perf_concurrency.py` (5): concorrência SQLite WAL em 6 threads, fuzzing de parsers (`parse_brl_amount`, `parse_quick_add`, `detect_installment`, `parse_csv`, `parse_ofx`), matriz WCAG AA (`>= 4.5:1`) em claro + `lamp` + 4 paletas, migração sintética `v0/v2 -> v6` e benchmark de 5.000 lançamentos / 60 meses.
