# AVALIACAO.md: Nossas Finanças

Avaliação técnica e de produto completa do projeto **Nossas Finanças**, realizada em **29/12/2026** sobre o commit `127f4b2`, cobrindo backend (`app.py`, `db.py`), templates Jinja2, `static/app.js`, `static/app.css`, documentação, integridade estrutural de `financas.db` (sem leitura de valores pessoais) e testes isolados em banco temporário.

**Status final (29/12/2026):** todos os lotes (Lote 1, Lote 2 e Lote 3) implementados, migrados para `PRAGMA user_version = 2` com backup automático e validados por suíte automatizada (`tests/test_app.py`) e auditoria visual multi-viewport (`1440x900`, `1024x768`, `820x1180`, `390x844`, `320x700`).

---

## 1. Resumo da Evolução

| Item | Antes (`127f4b2`) | Depois (pós-refatoração) |
|---|---|---|
| Estrutura backend | `app.py` (2.016 linhas) + `db.py` (1.020 linhas) | `app.py` (38 linhas) + `core/`, `repositories/`, `services/`, `routers/` + fachada `db.py` |
| Rotas HTTP | 34 | 46 rotas de aplicação (+ `/favicon.ico` 204) |
| Esquema SQLite | Sem `user_version`, tabela espelho `category_budgets` | `PRAGMA user_version = 2`, backup automático pré-migração, `month_settings`, cartões/parcelas, `actual_amount`, `paid_by`, `categories.target_pct` como fonte única |
| Dependências frontend | CDNs externos (HTMX, Alpine, GSAP, Google Fonts) | 100% local em `static/vendor/` + manifest PWA + `?v=` SHA-256 |
| Testes no repositório | 0 arquivos | `tests/test_app.py` (12 testes `unittest` + `TestClient` em banco temporário) |
| `requirements.txt` | `>=` sem pinagem | Versões exatas pinadas |
| Segurança local | Sem proteção CSRF/Origin, sem CSP, CSV cru | Middleware CSRF (`Origin`/`Referer`/`Sec-Fetch-Site`), CSP, `nosniff`, `DENY`, sanitização CSV |

---

## 2. Bugs e Riscos Reais (Prioridade Alta)

- [x] **2.1 Erro de 1000x no parser monetário brasileiro (`parse_amount`)**
  Unificado em `services/formatting.py` (`parse_brl_amount` com `Decimal` + `ROUND_HALF_UP`). Rejeita notação científica (`1e3`), sinais e `_`; trata corretamente `1.500`, `12.345`, `1.250.000`, `1.500,50`, `1,500.50` e `1500,50`.
- [x] **2.2 Teto de 100% nas Metas `%` é burlável fora do modal principal**
  Centralizado em `validate_category_budget_cap` e `validate_macro_budget_cap` (`services/finance.py`) e aplicado em `POST /budgets`, `POST /budgets/single`, `POST /categories`, `POST /categories/{cat_id}`, `POST /macros` e `POST /macros/{macro_id}` com HTTP `422`.
- [x] **2.3 Lançamento "fantasma" ao editar `start_month` após `end_month`**
  `end_month` validado e exposto em `entry_modal.html`, limpo automaticamente se `start_month > end_month`, e botão "Daqui para frente" exibido apenas quando `start_month < month`.
- [x] **2.4 Perda silenciosa de rascunho livre no Caderno (`#notas`)**
  Separado em dois alvos HTMX independentes (`#notes-list-card` e `#notes-pad-card`) com indicador `Alterações não salvas` e preservação de campos em erros `422`.
- [x] **2.5 Banco SQLite dentro da pasta OneDrive corporativa**
  Suporte a `FINANCAS_DB_PATH` em `core/config.py`, `WAL` automático quando fora do OneDrive (`DELETE` quando dentro), backup rotativo em `backups/` (5 snapshots) e aviso discreto na interface quando o banco está em pasta OneDrive.
- [x] **2.6 `except Exception:` mascara erros de banco em macros e categorias**
  Substituído por `sqlite3.IntegrityError` (distinguindo `UNIQUE` de `FOREIGN KEY`) e `sqlite3.OperationalError` com logging em `routers/categories.py`.
- [x] **2.7 Alteração retroativa em aporte de objetivo já marcado como "Guardado"**
  `GoalMonthLockedError` bloqueia edição direta (`422`) quando `is_contributed = 1`; input fica desabilitado na UI com mensagem clara pedindo desmarcar primeiro.
- [x] **2.8 Riscos leves de segurança local, CSV e disponibilidade offline**
  `sanitize_csv_cell` contra formula injection, middleware CSRF/Origin + headers CSP/`nosniff`/`DENY` em `core/security.py` e vendorização offline completa em `static/vendor/`.

---

## 3. O que Falta

### 3.1 Produto (finanças de casal)
- [x] **Valor variável realizado por mês (`entry_months.actual_amount`)** implementado com badge `Ajustado` e edição por mês no modal de lançamento.
- [x] **Cartão de crédito e parcelamentos (`Nx`)** com `payment_method`, `card_name`, `installment_total`, cálculo automático de `end_month`, badge `i/N` e resumo de cartões no Canvas.
- [x] **"Quem pagou" (`paid_by`) e acerto de contas entre o casal** com cálculo centavo-a-centavo no card `Acerto rápido das contas já pagas`.
- [x] **Regra de divisão por mês (`month_settings`)** com escopo `Apenas neste mês` vs `Padrão global` e botão para remover exceção.
- [x] **Comparativo mensal e histórico (6 a 12 meses)** na seção `#historico` com gráfico de barras SVG inline e deltas vs mês anterior.
- [x] **Backup completo em JSON e restauração transacional** (`/backup.json`, `/backup/restore`, `/modal/backup`) + CSV ampliado (`scope=month|full`).
- [x] **Reordenação de macrocategorias (`sort_order`)** via `POST /macros/{macro_id}/move` (`up`/`down`).
- [x] **Ritmo necessário para bater o prazo do objetivo (`due_month`)** com status `No prazo`, `Precisa R$ X/mês` ou `Prazo venceu`.
- [x] **Reset de override mensal de objetivo** via `DELETE /goals/{goal_id}/month-amount` (`Voltar ao padrão`).
- [x] **Edição, confirmação de exclusão e conversão no Caderno (`#notas`)** com botões inline de editar, confirmar exclusão, `Virar gasto` e `Virar objetivo`.
- [x] **Busca global e filtro por macrocategoria / status** via `/modal/search`, `/search`, filtro de macro no Canvas e filtros de status/cartão/busca no calendário.
- [x] **Seletor direto de mês/ano** (`<input type="month">`) integrado ao rótulo do mês no cabeçalho.
- [x] **Modo privacidade** (`togglePrivacyMode()`, persistido em `localStorage`) e **atalhos de teclado** (`n`, `/`, `p`, `[`, `]`, `Esc`, `?`).
- [x] **Uso 100% offline** com HTMX, Alpine.js, GSAP, ScrollTrigger e 8 fontes woff2 (`DM Sans`, `Kalam`) em `static/vendor/` + `static/manifest.webmanifest`.

### 3.2 Engenharia e Qualidade
- [x] **Suíte de testes versionada (`tests/test_app.py`)** cobrindo 12 cenários de ponta a ponta em banco temporário.
- [x] **Auditoria visual multi-viewport (`M6` / `R-35`)** realizada em `1440x900`, `1024x768`, `820x1180`, `390x844` e `320x700` com polimento de topbar e alvos de toque.
- [x] **Migrações versionadas com `PRAGMA user_version`** (`v1` e `v2`) em `repositories/migrations.py`.
- [x] **Pinagem de versões em `requirements.txt`** (`fastapi==0.141.1`, `uvicorn==0.52.3`, `Jinja2==3.1.6`, `python-multipart==0.0.32`).

---

## 4. O que Pode Ser Melhorado

### 4.1 UX, HTMX e Consistência Visual
- [x] **Preservação de estado em swaps `#workspace`** (`snapshotWorkspaceUiState` / `restoreWorkspaceUiState` em `static/app.js` mantém `<details class="cat-node">` abertos e foco de teclado) + swaps independentes em `#notes-list-card`, `#notes-pad-card`, `#day-panel`, `#history-panel` e `#search-results`.
- [x] **Estado na URL (`HX-Push-Url`)** mapeando `GET /workspace?...` para `/?month=...` para F5/Voltar funcionarem corretamente.
- [x] **Erros inline `422` em vez de HTTP `400` texto puro** em `goal_month_amount_route`, `save_single_budget_route` e preservação de `goals_target_pct` no modal `Metas %`.
- [x] **Feedback consistente em `#categorias` e `selected_day`** preservado em navegações/erros `422`.
- [x] **Barra inferior mobile completa** (`Canvas`, `Categ.`, `Metas`, `Notas`, `Agenda`, `+`).
- [x] **Legenda de `Renda conjunta` e `aria-label` no Hub** quando há renda conjunta.
- [x] **Cabeçalho do `day_panel.html` com filtro ativo** exibindo totais filtrados e contagem de itens ocultos.
- [x] **Status `near` com rótulo textual explícito** (`quase no limite`) e tokens `--amber` com contraste `>= 5,5:1`.
- [x] **Exclusão da única categoria com lançamentos** explicada claramente na UI (`categories_section.html` / `macros/ui.html`).

### 4.2 Acessibilidade, CSS e Documentação
- [x] **ARIA válido no calendário** (`role="row"` em `.cal-week` e `role="gridcell"` nas células).
- [x] **Normalização de `slug` com `unicodedata` + índice único** evitando colisão de `id` em categorias acentuadas.
- [x] **Contraste WCAG corrigido:** `.cal-cell.is-outside` (`#6f5458` em `#faf3f2` = `6,21:1`), `--amber-dark` (`#7a420b` em `#fffcfb` = `7,88:1`), `--amber` (`#8f4e0e` em `#fcebed` = `5,59:1`).
- [x] **Cache-busting em `/static/*`** com hash SHA-256 (`?v={{ asset_version }}`) e `Cache-Control: immutable`.
- [x] **CSS deduplicado** (`.cat-bar-track` único) e estilos de extensão organizados.
- [x] **Zero travessões em todo o projeto** (en-dashes de `DESIGN.md` corrigidos e garantido por `test_12_no_em_or_en_dashes_in_project`).
- [x] **Precisão decimal no slider de `settings_modal.html`** (`step="0.5"` + campo numérico `step="0.1"`).

### 4.3 Arquitetura e Manutenibilidade
- [x] **Fonte única de verdade das metas `%`:** tabela legada `category_budgets` migrada e removida; `categories.target_pct` centraliza tudo e o modal `Metas %` exibe a macrocategoria de cada item.
- [x] **Modularização:** `core/`, `repositories/`, `services/`, `routers/` + fachada `db.py` e `app.py` enxuto.
- [x] **Macros Jinja2 (`templates/macros/ui.html`):** `cherry_icon`, `entry_row`, `pocket_card` e `category_row`.
- [x] **Eliminação de consultas e cálculos duplicados:** `build_budget_modal_context`, `compute_budget_bar`, `build_notes_context`.
- [x] **`htmx.ajax` inline substituído por `<form hx-delete>` declarativo** em `category_row`.
- [x] **Rota `/favicon.ico` (`204 No Content`)** para zerar 404 nos logs do navegador.

---

## Nota sobre restrição geométrica residual
- Em largura extrema de `320px`, um calendário de 7 colunas resulta matematicamente em células de `~40px` de largura (com altura `54px >= 44px`), mantendo zero overflow horizontal.
