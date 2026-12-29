# ARCHITECTURE.md

## 1. Visão Geral
O **Nossas Finanças** adota uma arquitetura **Hypermedia-Driven** (Python + Jinja2 + HTMX), com estado persistido em **SQLite** local e renderização parcial no servidor. O JavaScript cliente é mínimo: Alpine.js gerencia apenas estado efêmero de UI (modais, toggles de edição, soma ao vivo no modal de metas `%`), enquanto `static/app.js` cuida do desenho das curvas SVG Bézier, abertura do `<dialog>` nativo e coreografia GSAP.

```mermaid
flowchart LR
    U["Navegador (HTML + HTMX + Alpine + GSAP)"] -->|"HTTP GET/POST/DELETE"| F["FastAPI (app.py)"]
    F -->|"GZip + Cache-Control"| U
    F -->|"build_workspace_context()"| D["SQLite (db.py / financas.db)"]
    D -->|"rows"| F
    F -->|"Renderiza partials"| J["Jinja2 (templates/)"]
    J -->|"HTML parcial (swap) ou 422 retarget"| U
```

## 2. Esquema do Banco de Dados (`financas.db`)
Todas as tabelas são criadas de forma idempotente em `db.init_db()`, com migrações seguras (`PRAGMA table_info(settings)` + `ALTER TABLE` apenas se a coluna faltar) e `PRAGMA foreign_keys = ON`.

| Tabela | Propósito | Colunas principais & constraints |
|---|---|---|
| `settings` | Configuração global (linha única `id=1`) | `partner1_name`, `partner2_name`, `split_mode` (`proportional`/`equal`/`custom`), `custom_p1_pct` (`0..100`), `goals_target_pct` (`0..100`), `free_notes`, `updated_at` |
| `entries` | Fontes de renda e gastos planejados | `id`, `kind` (`income`/`expense`), `title`, `category`, `owner` (`p1`/`p2`/`couple`), `amount` (`>0`), `due_day` (`1..31`), `is_recurring` (`0`/`1`), `start_month`, `end_month`, `notes`, `created_at` |
| `entry_months` | Estado mensal por lançamento recorrente | PK(`entry_id`, `month`), `is_done` (`0`/`1`), `is_skipped` (`0`/`1`), FK `ON DELETE CASCADE` |
| `goals` | Metas de médio e longo prazo | `id`, `title`, `target_amount` (`>0`), `saved_amount` (`>=0`), `monthly_planned` (`>=0`), `owner`, `due_month`, `notes`, `created_at` |
| `goal_months` | Override e snapshot mensal de aporte | PK(`goal_id`, `month`), `planned_amount` (nullable; congelado ao marcar guardado), `is_contributed` (`0`/`1`), FK `ON DELETE CASCADE` |
| `macro_categories` | Grupos principais definidos pelo usuário | `id`, `name` (`UNIQUE COLLATE NOCASE`), `target_pct` (`0..100`), `color_key` (`green`/`rose`/`red`), `includes_goals` (`0`/`1`), `sort_order`, `created_at` |
| `categories` | Categorias de gasto gerenciáveis | `id`, `name` (`UNIQUE COLLATE NOCASE`), `macro_id` (FK `ON DELETE SET NULL`), `target_pct` (`0..100`), `created_at` |
| `category_budgets` | Espelho compatível de metas `%` por categoria | `category` (PK), `target_pct` (`0..100`), `updated_at` |
| `notes_plan` | Itens nominais do caderno de cortes | `id`, `text`, `kind` (`cut`/`adjust`/`idea`), `estimated_saving` (nullable), `owner`, `is_done` (`0`/`1`), `created_at` |

### Índices
- `idx_entries_kind_start` em `entries (kind, start_month)`
- `idx_entry_months_month` em `entry_months (month)`
- `idx_goal_months_month` em `goal_months (month)`

### Pragmas de Performance (ajustados para Windows/OneDrive)
```sql
PRAGMA foreign_keys = ON;
PRAGMA busy_timeout = 5000;
PRAGMA synchronous = NORMAL;
PRAGMA temp_store = MEMORY;
PRAGMA cache_size = -8000;
```

## 3. Fluxo de Dados e Sincronização
- **Ao criar/editar gasto (`kind='expense'`):** `db.ensure_category(conn, category)` garante que qualquer categoria nova digitada no modal já passe a existir em `categories` para ser gerenciada em `#categorias`.
- **Ao renomear uma categoria em `#categorias`:** `db.update_category()` atualiza `categories`, propaga o novo nome em `entries` e limpa/atualiza `category_budgets` na mesma transação.
- **Ao excluir uma categoria:** se houver lançamentos ligados (`COUNT > 0`), exige `move_to`; transfere os lançamentos primeiro e só então exclui.
- **Ao salvar metas `%` (`save_budgets` / `set_single_budget`):** sincroniza `categories.target_pct` e `category_budgets`.
- **Ao inicializar um banco existente (`_sync_categories_from_existing`):** nunca cria macrocategorias; apenas importa nomes de categorias ainda não registrados preservando percentuais já salvos (sem recriar categorias padrão que o usuário já excluiu quando `categories` já tem registros).

## 4. Catálogo Completo de Rotas HTTP / HTMX (`app.py`, 34 rotas)

### Sistema e Página
| Método | Caminho | Retorno | Função |
|---|---|---|---|
| `GET` | `/health` | JSON | Check simples `{"status": "ok"}` |
| `GET` | `/` | `index.html` | Renderização inicial da página única |
| `GET` | `/workspace` | `partials/workspace.html` | Troca parcial de mês, filtro ou recálculo |
| `GET` | `/calendar-day` | `partials/day_panel.html` | Atualiza apenas o painel do dia selecionado |
| `GET` | `/export.csv` | `text/csv` (UTF-8 BOM) | Exporta entradas, gastos e objetivos do mês |

### Lançamentos (Entradas e Gastos)
| Método | Caminho | Retorno | Função |
|---|---|---|---|
| `GET` | `/modal/entry/new` | `entry_modal.html` | Abre modal pré-preenchido (`kind`, `owner`, `category`, `day`) |
| `GET` | `/modal/entry/{entry_id}/edit` | `entry_modal.html` | Abre modal de edição |
| `POST` | `/entries` | `workspace.html` ou `422` | Valida e cria lançamento (`HX-Trigger: closeModal`) |
| `POST` | `/entries/{entry_id}` | `workspace.html` ou `422` | Valida e atualiza lançamento |
| `POST` | `/entries/{entry_id}/toggle-done` | `workspace.html` | Marca/desmarca recebido ou pago no mês |
| `DELETE` | `/entries/{entry_id}` | `workspace.html` | Remove com `scope=all`, `this_month` ou `from_month` |

### Configurações do Casal
| Método | Caminho | Retorno | Função |
|---|---|---|---|
| `GET` | `/modal/settings` | `settings_modal.html` | Abre edição de nomes e regra de divisão |
| `POST` | `/settings` | `workspace.html` ou `422` | Salva nomes, modo e `custom_p1_pct` |
| `POST` | `/settings/split` | `workspace.html` | Alterna rápido entre `proportional` e `equal` |

### Objetivos
| Método | Caminho | Retorno | Função |
|---|---|---|---|
| `GET` | `/modal/goal/new` | `goal_modal.html` | Abre modal de novo objetivo |
| `GET` | `/modal/goal/{goal_id}/edit` | `goal_modal.html` | Abre modal de edição de objetivo |
| `POST` | `/goals` | `workspace.html` ou `422` | Cria objetivo |
| `POST` | `/goals/{goal_id}` | `workspace.html` ou `422` | Atualiza objetivo |
| `POST` | `/goals/{goal_id}/month-amount` | `workspace.html` | Salva override do aporte apenas no mês selecionado |
| `POST` | `/goals/{goal_id}/toggle-contributed` | `workspace.html` | Congela snapshot mensal e soma/subtrai do acumulado |
| `DELETE` | `/goals/{goal_id}` | `workspace.html` | Remove objetivo e histórico |

### Metas de Percentual (`%`)
| Método | Caminho | Retorno | Função |
|---|---|---|---|
| `GET` | `/modal/budgets` | `budgets_modal.html` | Abre editor em lote com soma ao vivo |
| `POST` | `/budgets` | `workspace.html` ou `422` | Salva metas `%` (bloqueia soma `> 100%`) |
| `POST` | `/budgets/single` | `workspace.html` | Ajuste inline de `%` dentro de uma categoria |

### Caderno Livre (`#notas`)
| Método | Caminho | Retorno | Função |
|---|---|---|---|
| `POST` | `/notes` | `notes_section.html` | Cria anotação (`cut`/`adjust`/`idea`) |
| `POST` | `/notes/{note_id}/toggle` | `notes_section.html` | Marca/desmarca como concluído |
| `DELETE` | `/notes/{note_id}` | `notes_section.html` | Exclui anotação |
| `POST` | `/notes/freeform` | `notes_section.html` | Salva texto livre em `settings.free_notes` |

### Macrocategorias e Categorias (`#categorias`)
| Método | Caminho | Retorno | Função |
|---|---|---|---|
| `POST` | `/macros` | `workspace.html` | Cria macrocategoria (`name`, `target_pct`, `color_key`, `includes_goals`) |
| `POST` | `/macros/{macro_id}` | `workspace.html` | Atualiza macrocategoria |
| `DELETE` | `/macros/{macro_id}` | `workspace.html` | Exclui macro movendo filhas para Sem macrocategoria |
| `POST` | `/categories` | `workspace.html` | Cria categoria gerenciável |
| `POST` | `/categories/{cat_id}` | `workspace.html` | Renomeia (propagando), move de macro ou ajusta `%` |
| `DELETE` | `/categories/{cat_id}` | `workspace.html` | Exclui categoria (exige `move_to` se houver lançamentos) |

## 5. Convenção HTMX e Erros `422`
- Em erros de validação nos modais (`entries`, `goals`, `settings`, `budgets`), o FastAPI responde com HTTP `422` e os headers nativos `HX-Retarget: #dialog-content` e `HX-Reswap: innerHTML`.
- No cliente, `static/app.js` intercepta `htmx:beforeSwap` para `status === 422` (`shouldSwap = true; isError = false`), mantendo o modal aberto com os erros inline abaixo dos campos.
- Em sucesso nos modais, o backend devolve `#workspace` atualizado com `HX-Trigger: closeModal`, fechando o `<dialog>` automaticamente.
- Botões `hx-delete` posicionados dentro de `<form>` incluem `hx-params="none"` para não serializar campos extras na query string.

## 6. Performance
- **Sem Tailwind Play CDN em runtime:** removido no `M2` porque seu `MutationObserver` causava stalls a cada swap HTMX. Todo o CSS vive em `static/app.css` (`~7,8 KB` gzip).
- **Compressão e cache:** `GZipMiddleware(minimum_size=500)` e `Cache-Control: public, max-age=3600` em `/static/*`.
- **SVG sem layout thrash:** `drawCanvasFlows()` executa todas as leituras `getBoundingClientRect()` em lote antes de montar e inserir os `<path>` via `DocumentFragment`.
- **Debounce e hook único:** resize com debounce de `100ms`; `htmx:afterSwap` concentra a atualização de SVG/contadores sem duplicar em `htmx:afterSettle`.
- **Acesso isolado por request:** `db.db_session()` abre uma conexão, comita ou faz rollback e fecha de forma segura com `lifespan` do FastAPI.

## 7. Segurança Local
- Todas as queries SQL usam placeholders parametrizados (`?`).
- Autoescape do Jinja2 ativo por padrão nos templates HTML.
- Arrays/strings dinâmicos entregues ao Alpine.js usam `<script type="application/json">` ou atributos `data-*` (evitando quebra por aspas ou injeção inline).
- `financas.db` e arquivos auxiliares (`*.db-wal`, `*.db-shm`, `*.db-journal`) são bloqueados no `.gitignore`.

## 8. Testes Automatizados
A suíte de smoke tests (`verify_app.py` em diretório de scratch fora do repo, ou executável via `TestClient`) roda sobre um banco SQLite temporário (`tempfile.TemporaryDirectory`) sem tocar no `financas.db` real, validando:
- Ausência de travessões (`EM_DASH: CLEAN`).
- Estados vazios iniciais e `422` inline nos modais.
- Matemática proporcional, `50/50`, clamp de fevereiro e fechamento exato por centavo nos bolsos.
- Snapshot mensal de objetivos.
- Migração de banco legado sem `goals_target_pct`.
- CRUD completo de metas `%`, caderno livre, macrocategorias e categorias (incluindo propagação de renomeio e exclusão segura).
