# ARCHITECTURE.md

## 1. Visão Geral
O **Nossas Finanças** segue arquitetura **Hypermedia-Driven** em camadas Python puras (`core/`, `repositories/`, `services/`, `routers/`), com `app.py` enxuto (`38` linhas) e fachada `db.py` para compatibilidade. Todos os assets frontend (`HTMX 2.0.4`, `Alpine.js 3.14.8`, `GSAP 3.12.7`, `ScrollTrigger`, fontes `DM Sans` e `Kalam`) ficam vendorizados em `static/vendor/` para operação 100% offline.

```mermaid
flowchart LR
    U["Navegador (HTML + HTMX + Alpine + GSAP locais)"] -->|"HTTP / CSRF guard"| M["Middleware (core/security.py)"]
    M --> R["Routers (routers/*.py)"]
    R --> S["Services (services/finance.py, formatting.py)"]
    S --> D["Repositories (repositories/*.py)"]
    D --> DB["SQLite v2 (FINANCAS_DB_PATH)"]
    R --> J["Jinja2 + Macros (templates/)"]
    J -->|"HTML parcial / 422 inline / HX-Push-Url"| U
```

## 2. Esquema do Banco de Dados (`PRAGMA user_version = 2`)
Migrações versionadas, idempotentes e não destrutivas em `repositories/migrations.py`, com backup automático em `backups/` antes de evoluir bancos existentes.

| Tabela | Propósito | Colunas principais |
|---|---|---|
| `settings` | Configuração global (`id=1`) | `partner1_name`, `partner2_name`, `split_mode`, `custom_p1_pct`, `goals_target_pct`, `free_notes`, `updated_at` |
| `month_settings` | Override mensal de divisão (`v2`) | `month` (PK), `split_mode`, `custom_p1_pct`, `updated_at` |
| `macro_categories` | Grupos principais ordenáveis | `id`, `name` (`UNIQUE COLLATE NOCASE`), `target_pct`, `color_key`, `includes_goals`, `sort_order`, `created_at` |
| `categories` | Fonte única de categorias e metas `%` | `id`, `name` (`UNIQUE COLLATE NOCASE`), `macro_id` (FK `ON DELETE SET NULL`), `target_pct`, `created_at` |
| `entries` | Entradas, gastos, cartões e parcelas | `id`, `kind`, `title`, `category`, `owner`, `amount`, `due_day`, `is_recurring`, `start_month`, `end_month`, `notes`, `payment_method`, `card_name`, `installment_total`, `default_paid_by` |
| `entry_months` | Estado e valor mensal realizado | PK(`entry_id`, `month`), `is_done`, `is_skipped`, `actual_amount`, `paid_by` |
| `goals` | Metas de médio e longo prazo | `id`, `title`, `target_amount`, `saved_amount`, `monthly_planned`, `owner`, `due_month`, `notes` |
| `goal_months` | Override/snapshot mensal de aporte | PK(`goal_id`, `month`), `planned_amount`, `is_contributed` |
| `notes_plan` | Checklist livre de cortes/ideias | `id`, `text`, `kind`, `estimated_saving`, `owner`, `is_done`, `created_at` |

*Nota de migração (`v1`):* a antiga tabela espelho `category_budgets` foi mesclada em `categories.target_pct` e removida.

### Modo de Journal e Caminho Configurável
- `FINANCAS_DB_PATH` define o caminho do banco (padrão: `financas.db` na raiz).
- Fora do OneDrive: `PRAGMA journal_mode = WAL`.
- Dentro do OneDrive: `PRAGMA journal_mode = DELETE` (evita corrupção por sincronização de `-wal`/`-shm`), exibindo dica discreta na interface.
- Backups rotativos (até `5` cópias via `sqlite3.Connection.backup`) salvos em `<dir_do_db>/backups/`.

## 3. Catálogo de Rotas (46 rotas de aplicação + `/favicon.ico`)

### `routers/pages.py` (12 rotas + favicon)
- `GET /health`: status e `schema_version`.
- `GET /`: página completa.
- `GET /workspace`: partial do workspace (emite `HX-Push-Url: /?month=...` para manter URL sincronizada).
- `GET /calendar-day`: painel do dia selecionado (respeita filtros ativos).
- `GET /history`: gráfico SVG + comparativo (`h=6|12`).
- `GET /modal/search`, `GET /search`: busca global ao vivo.
- `GET /modal/shortcuts`: legenda de atalhos de teclado.
- `GET /modal/backup`, `GET /backup.json`, `POST /backup/restore`: backup completo e restauração transacional.
- `GET /export.csv`: CSV UTF-8 BOM (`scope=month|full`) com proteção contra *formula injection*.
- `GET /favicon.ico`: `204 No Content`.

### `routers/entries.py` (7 rotas)
- `GET /modal/entry/new`, `GET /modal/entry/{entry_id}/edit`
- `POST /entries`, `POST /entries/{entry_id}`
- `POST /entries/{entry_id}/toggle-done`, `POST /entries/{entry_id}/paid-by`
- `DELETE /entries/{entry_id}`

### `routers/settings.py` (4 rotas)
- `GET /modal/settings`, `POST /settings` (`apply_scope=month|global`)
- `POST /settings/split`, `DELETE /settings/month-split`

### `routers/goals.py` (8 rotas)
- `GET /modal/goal/new`, `GET /modal/goal/{goal_id}/edit`
- `POST /goals`, `POST /goals/{goal_id}`, `DELETE /goals/{goal_id}`
- `POST /goals/{goal_id}/month-amount` (bloqueia `422` se `is_contributed=1`), `DELETE /goals/{goal_id}/month-amount` (volta ao padrão)
- `POST /goals/{goal_id}/toggle-contributed`

### `routers/budgets.py` (3 rotas)
- `GET /modal/budgets` (contexto leve sem carregar calendário/notas/histórico)
- `POST /budgets`, `POST /budgets/single` (ambos validam teto `<= 100%` com `422` inline)

### `routers/notes.py` (5 rotas)
- `POST /notes`, `POST /notes/freeform` (registrado antes de `/notes/{note_id}`)
- `POST /notes/{note_id}`, `POST /notes/{note_id}/toggle`, `DELETE /notes/{note_id}`
- Checklist (`#notes-list-card`) e bloco pautado (`#notes-pad-card`) atualizam de forma independente.

### `routers/categories.py` (7 rotas)
- `POST /macros`, `POST /macros/{macro_id}`, `POST /macros/{macro_id}/move`, `DELETE /macros/{macro_id}`
- `POST /categories`, `POST /categories/{cat_id}`, `DELETE /categories/{cat_id}`

## 4. Segurança e Performance
- **Proteção CSRF local (`core/security.py`):** bloqueia `POST`/`PUT`/`PATCH`/`DELETE` com `Sec-Fetch-Site: cross-site` ou `Origin`/`Referer` divergente (`403`).
- **Headers de segurança:** `Content-Security-Policy` estrito em `'self'`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: same-origin`.
- **Sanitização CSV:** prefixo `'` em células textuais iniciadas por `=`, `+`, `-`, `@`, `\t` ou `\r`.
- **Cache-busting:** `?v=<sha256[:10]>` em CSS, JS e `fonts.css` com `Cache-Control: public, max-age=31536000, immutable`.
- **Preservação de estado UI:** `static/app.js` preserva `<details data-cat-key>` abertos e foco de teclado em swaps `#workspace`.

## 5. Testes (`tests/test_app.py`)
12 testes `unittest` + `TestClient` sobre banco temporário validando:
- Parser `Decimal` (`1.500`, `1.500,50`, `1,500.50`, rejeição de `1e3`).
- Normalização `slugify_ascii`.
- Offline completo (zero CDNs externos), headers de segurança e cache-busting.
- Teto `<= 100%` em todas as rotas de metas e macros + preservação de erro `422`.
- `sqlite3.IntegrityError` (`UNIQUE` vs `FOREIGN KEY`) e reordenação `sort_order`.
- `end_month`, cartões/parcelas (`1/3`, `3/3`), `actual_amount`, `paid_by`/acerto rápido e divisão mensalizada.
- Trava e reset de objetivos + ritmo de `due_month`.
- Alvos independentes de `#notas`, edição e preservação de formulário em `422`.
- Proteção CSRF (`403`), `HX-Push-Url`, sanitização CSV e roundtrip de backup JSON.
- Migração de banco legado `v0` (incluindo `category_budgets` -> `categories.target_pct`).
- Busca global e histórico de 12 meses.
- Ausência de travessões em todo o repositório.
