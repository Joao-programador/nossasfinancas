# IDEIAS_EVOLUCAO.md: Auditoria Pós-`ca053e6` e Visão de Evolução do Nossas Finanças

Documento de diagnóstico técnico/UX e visão ambiciosa de evolução do **Nossas Finanças**, construído sobre a leitura integral do repositório após o commit `ca053e6` (milestones `M1` a `M7`, esquema SQLite `PRAGMA user_version = 2`, 46 rotas de aplicação e 12 testes automatizados).

Premissas preservadas em todas as propostas:
- **100% Python e 100% offline:** FastAPI + Jinja2 + HTMX + Alpine.js + GSAP + SVG/HTML5 Canvas + CSS puro + SQLite local, com bibliotecas Python opcionais apenas locais (`pypdf`, `pillow`, `openpyxl`, `cryptography`, `reportlab`) e zero build step externo ou nuvem.
- **Identidade Caderninho de Cerejas:** papel creme-rosa pontilhado, paleta matcha (`--green`), peônia (`--rose`), cereja (`--red`) e âmbar (`--amber`), tipografia `Kalam` + `DM Sans`, contraste WCAG AA `>= 4.5:1`, responsivo até `320px`, alvos de toque `>= 44px`, zero emojis decorativos e zero travessões.
- **Privacidade absoluta:** nenhum dado real de `financas.db` foi lido ou exposto neste documento.

---

## 1. Auditoria Pós-`ca053e6` (Diagnóstico Real no Código)

A refatoração do commit `ca053e6` deu um salto enorme em modularização, segurança local e operação offline. Ainda assim, a inspeção linha a linha revelou **28 pontos concretos** entre bugs sutis, gargalos de performance, dívidas técnicas, lacunas de UX/privacidade e cobertura de testes.

### 1.1 Bugs Sutis e Inconsistências de Regra de Negócio

1. **CSRF na mesma máquina ignora diferença de porta (`core/security.py:25-39`):**
   - `_host_matches_request` retorna `True` na linha 31 assim que `origin_host == req_host`, antes de verificar `parsed.port` versus `request.url.port` (que só roda nas linhas 33-37 quando os hosts diferem, como `localhost` vs `127.0.0.1`).
   - Como outra aplicação local em `http://127.0.0.1:3000` envia `Sec-Fetch-Site: same-site` (não `cross-site`) e `Origin: http://127.0.0.1:3000`, um site malicioso ou app local em outra porta conseguiria enviar `POST`/`DELETE` para `127.0.0.1:8000`.
   - **Correção:** validar sempre `origin_port == req_port` (quando ambas estiverem definidas) mesmo quando `origin_host == req_host`.

2. **Armadilha silenciosa entre `db.DB_PATH` e `config.DB_PATH` (`db.py:64`, `repositories/connection.py:16`, `.planning/CONVENTIONS.md:19`):**
   - `.planning/CONVENTIONS.md:19` orienta sobrescrever `db.DB_PATH` em testes, e `db.py:64` faz `DB_PATH = config.DB_PATH`.
   - Porém `repositories/connection.py:16` lê `Path(config.DB_PATH)` diretamente. Um script ou teste futuro que altere apenas `db.DB_PATH` gravaria silenciosamente no `financas.db` real do casal.
   - **Correção:** atualizar `CONVENTIONS.md` para `config.DB_PATH` e fazer `get_db_path()` checar overrides ou remover a cópia estática em `db.py` (usando `__getattr__` no módulo `db.py`).

3. **`parse_brl_amount` interpreta `"0.500"` como `R$ 500,00` (`services/formatting.py:12-13,52-58`):**
   - `BR_THOUSANDS_ONLY_RE = re.compile(r"^\d{1,3}(\.\d{3})+$")` aceita zero inicial. Entradas como `"0.500"` ou `"0.250"` são convertidas em `500.00` e `250.00` (erro de 1000x para valores abaixo de R$ 1 com três casas decimais). O mesmo ocorre em `COMMA_MULTI_THOUSANDS_RE` para `"0,500,000"`.
   - **Correção:** exigir primeiro dígito `[1-9]` (`r"^[1-9]\d{0,2}(\.\d{3})+$"`).

4. **Arredondamento inconsistente (`ROUND_HALF_EVEN` vs `ROUND_HALF_UP`) na divisão do casal (`services/finance.py:184-186`):**
   - `money_decimal` e `parse_brl_amount` usam `ROUND_HALF_UP`, mas `_split_amount_decimal` chama `.quantize(Decimal("0.01"))` sem especificar `rounding=ROUND_HALF_UP`, herdando o padrão `ROUND_HALF_EVEN` (banker's rounding). Assim, `R$ 1,01` em 50/50 arredonda P1 para `R$ 0,50`, enquanto `R$ 1,03` arredonda para `R$ 0,52`.

5. **Saldo acumulado de objetivos ignora o recorte temporal do mês visualizado (`repositories/goals.py:24-35`):**
   - A subconsulta `SUM(COALESCE(gm2.planned_amount, g.monthly_planned)) FROM goal_months gm2 WHERE gm2.goal_id = g.id AND gm2.is_contributed = 1` não filtra `gm2.month <= ?`.
   - Ao navegar para meses passados, `current_saved`, `remaining` e `pace_status` já refletem aportes feitos em meses futuros. Se a intenção for mostrar sempre o acumulado "até o mês visualizado" (para coerência histórica), falta `AND gm2.month <= ?` (ou exibir explicitamente "acumulado hoje" vs "até este mês").

6. **Exclusão "Daqui para frente" em compra parcelada ressuscita parcelas ao editar (`repositories/entries.py:312-319` e `205-209`):**
   - `delete_entry(..., scope="from_month")` altera `end_month = prev_month`, mas mantém `installment_total` intacto (ex.: `10`). Se o usuário abrir o lançamento em um mês anterior e salvar qualquer ajuste sem apagar o campo de parcelas, `update_entry` (`repositories/entries.py:207-208`) recalcula `end_month = shift_month(start_month, installment_total - 1)`, reabrindo parcelas já encerradas.
   - Adicionalmente, `delete_entry(..., scope="this_month")` (`repositories/entries.py:303-309`) marca `is_skipped = 1` sem zerar `is_done = 0`, deixando registros com `is_done = 1` e `is_skipped = 1` simultaneamente.

7. **Botões "Virar gasto" e "Virar objetivo" no Caderno ignoram o mês em exibição (`templates/partials/notes_list.html:81,93` e `routers/notes.py:18-135`):**
   - Os botões de conversão não enviam `month={{ month }}` na querystring (e `build_notes_context` em `services/finance.py:137-159` nem recebe `month`).
   - Se o casal estiver planejando um mês futuro (ex.: `2027-02`) e converter uma nota em gasto ou objetivo, o modal abre no mês atual do relógio e, ao salvar, troca todo o `#workspace` de volta para o mês atual.

8. **Rota órfã na UI e lacunas no Acerto Rápido (`routers/entries.py:381-395`, `services/finance.py:512-531`, `templates/partials/workspace.html:774-791`):**
   - `POST /entries/{entry_id}/paid-by` está implementada no backend, mas nenhum template a chama; hoje alterar `paid_by` exige abrir o modal de edição completo.
   - O cálculo de acerto considera apenas `owner == 'couple'`. Se `p1` pagar uma conta individual de `p2` (`owner == 'p2'`, `effective_paid_by == 'p1'`), o valor não entra no acerto.
   - Se houver despesas compartilhadas marcadas como `is_done = 1` sem `paid_by` informado, o card de acerto some (quando nenhuma tem `paid_by`) ou calcula sobre um subconjunto sem alertar quantas contas pagas estão sem pagador definido.

9. **Agrupamento de categorias case-sensitive no Canvas (`services/finance.py:589-591` vs `734-738`):**
   - No Canvas, `cat_map[item["category"]].append(item)` usa a string exata; variações de caixa vindas de backup ou edição direta (`"mercado"` vs `"Mercado"`) criam dois acordeões separados, enquanto `#categorias` (`cat_month_totals`) agrupa por `.strip().lower()`.

10. **Commit implícito de `conn.executescript()` em migração (`repositories/migrations.py:25,244-249`):**
    - Em Python `sqlite3`, `executescript()` força `COMMIT` antes de executar. Se qualquer operação após o script falhar dentro de `_migration_v1` (como a migração de `category_budgets`), o `rollback()` do `db_session()` não desfaz o DDL anterior, deixando o banco parcialmente migrado ainda com `user_version = 0`.

11. **URI de backup SQLite frágil a caracteres especiais (`repositories/connection.py:57`):**
    - `sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)` quebra se o caminho no Windows contiver `#`, `?` ou `%`. Usar `f"{db_path.as_uri()}?mode=ro"` elimina o risco.

12. **`CSV completo` (`scope=full`) só exporta lançamentos de um único mês (`routers/pages.py:239,297-350`):**
    - Mesmo quando o usuário clica em `CSV completo`, `export_csv` chama `fetch_entries_for_month(conn, target_month)`. O arquivo inclui macros, categorias e notas, mas não traz lançamentos de outros meses.

13. **Busca global é ASCII-only, não escapa wildcards e abre modal no mês errado (`repositories/entries.py:101-120`, `routers/pages.py:130-163`, `templates/partials/search_results.html:9`):**
    - `LIKE ? COLLATE NOCASE` no SQLite só ignora caixa em ASCII: buscar `"saude"` não encontra `"Saúde"` e `"salario"` não encontra `"Salário"`. Caracteres `%` e `_` digitados pelo usuário funcionam como wildcards SQL.
    - A busca consulta apenas `entries`, ignorando `goals`, `notes_plan` e `categories`.
    - Clicar em um resultado avulso de outro mês abre `/modal/entry/{id}/edit?month={{ month }}` (o mês atual da tela, não `item.start_month`), exibindo o campo "Valor só em <mês atual>" para um gasto que pertence a outro mês.

14. **Sanitização CSV deixa passar fórmula após espaço ou quebra de linha (`core/security.py:74-78`):**
    - `sanitize_csv_cell` verifica apenas `text[0] in FORMULA_PREFIXES`. Strings iniciadas por espaço ou `\n` seguido de `=`, `+`, `-` ou `@` (ex.: `" =CMD..."`) escapam da proteção.

### 1.2 Gargalos de Performance, Arquitetura e Dívidas Técnicas

15. **`GET /calendar-day` recalcula todo o workspace + 6 meses de histórico (`routers/pages.py:85-103`):**
    - Clicar em um dia no calendário chama `build_workspace_context(...)` completo (incluindo `build_history_series` com nova conexão SQLite e 12+ queries) apenas para devolver o pequeno partial `day_panel.html`.
    - **Correção:** criar `build_day_panel_context(month, day, ...)` consultando apenas `settings`, `entries` do mês e `categories` (se `macro_filter` estiver ativo).

16. **Custo multiplicado em `build_history_series` + swaps globais em `#workspace` (`services/finance.py:338-365,799`):**
    - Toda mutação simples (marcar conta paga, salvar aporte, editar categoria) executa `build_workspace_context`, que abre uma segunda conexão SQLite dentro de `build_history_series` e dispara `2 * N` queries (`N=6` ou `12`), incluindo subconsulta correlacionada em `goal_months`.
    - **Correção:** agregar os 6/12 meses em lote na mesma conexão (1 query de `entries` ativos no intervalo + 1 query de `entry_months` + 1 de `goal_months`) e adotar swaps HTMX granulares (`hx-swap-oob`) em ações frequentes.

17. **3 commits separados e criação de linhas fantasma em `entry_months` ao editar (`routers/entries.py:345-363`):**
    - `update_entry_route` executa `update_entry`, `set_entry_month_amount` e `set_entry_month_paid_by` em três sessões distintas. Mesmo com `month_actual_amount` e `month_paid_by` vazios, grava uma linha vazia `(is_done=0, is_skipped=0, actual_amount=NULL, paid_by=NULL)` em `entry_months`.

18. **`Cache-Control: immutable` em `/static/manifest.webmanifest` sem `?v=` (`core/security.py:69-70`, `core/config.py:24-31`, `templates/base.html:7`):**
    - Todo arquivo sob `/static/` recebe `max-age=31536000, immutable`, mas `manifest.webmanifest` é referenciado sem `?v={{ asset_version }}` e `compute_asset_version()` só faz hash de `app.css`, `app.js` e `vendor/fonts.css` (ignorando `manifest.webmanifest` e `vendor/*.js`).

19. **Instâncias antigas do GSAP `ScrollTrigger` não são destruídas após swap de `#workspace` (`static/app.js:331-354,477-487`):**
    - Ao trocar de mês ou executar mutações em `#workspace`, os nós alvo dos `ScrollTrigger` originais saem do DOM, mas as instâncias permanecem registradas na memória até o reload completo.

20. **Duplicações e código residual pós-refatoração:**
    - `templates/partials/day_panel.html:23-65` duplica manualmente a estrutura de `entry_row` definida em `templates/macros/ui.html:14-63`.
    - `static/app.css:2258-2263` e `static/app.css:3022-3025` definem `.notes-row` duas vezes com direções flex conflitantes.
    - `services/finance.py:679` formata BRL manualmente com `.replace(",", "X")...` em vez de chamar `format_brl()`.
    - `routers/categories.py:130` (`delete_macro_route`) ignora o booleano de retorno de `delete_macro(macro_id)` e retorna status `200` com aviso de sucesso mesmo para ID inexistente.
    - `static/vendor/fonts.css` e `static/vendor/fonts/` carregam dois arquivos Devanagari (`font-05` e `font-06`, total de ~218 KB) sem uso em `pt-BR`.

21. **Restauração de backup com feedback invisível e validação incompleta (`repositories/backup.py:52-97`, `routers/pages.py:227-231`):**
    - `restore_backup_route` grava `"Backup restaurado com sucesso."` em `ctx["cat_notice"]`, que só aparece lá embaixo na seção `#categorias` (fora da dobra ao fechar o modal no topo).
    - `restore_full_backup` não avisa se `payload["schema_version"] > LATEST_SCHEMA_VERSION`, não reseta `sqlite_sequence` e não chama `ensure_category` para despesas cujas categorias faltem no JSON.

### 1.3 Inconsistências de UX, Acessibilidade, Privacidade e Documentação

22. **Mobile (`< 640px`) perde Busca Global, Modo Privacidade e atalho de Histórico (`static/app.css:2557-2561`, `templates/partials/workspace.html:1330-1345`):**
    - `.topbar-actions { display: none; }` oculta os únicos botões de Busca Global (`/`), Modo Privacidade (`p`) e `#historico`, e `.mobile-bar` não inclui esses acessos. No celular é impossível usar busca global ou ocultar valores.

23. **Vazamento de valores no Modo Privacidade (`p`) (`templates/partials/history_section.html:63-91`, `templates/partials/budgets_modal.html:89,124,137`, `templates/partials/workspace.html:522,630,1222`):**
    - As variações em `R$` de `#historico` (`.history-kpi-diff`), os valores de base e prévia do modal `Metas %` e os atributos `title`/`<title>` do calendário e do gráfico SVG permanecem legíveis quando `privacy-mode` está ativo.

24. **Perda de filtros ativos em qualquer mutação (`routers/entries.py`, `routers/goals.py`, `routers/categories.py`, `routers/budgets.py`, `routers/settings.py`, `templates/macros/ui.html:16-19`):**
    - Os formulários de ação enviam apenas `month`, `filter_mode` e `selected_day`, descartando `macro`, `status`, `q` e `h=12`. Marcar um gasto pago enquanto filtra por `"Só cartão"` ou com o histórico em `"12 meses"` reseta esses estados.
    - Em `routers/web.py:18-33`, `build_push_url` também não persiste `h` nem `day`.

25. **Rascunho livre do Caderno ainda se perde em swaps de `#workspace` (`static/app.js:98-127`, `templates/partials/notes_pad.html`):**
    - Embora isolado do checklist `#notes-list-card`, qualquer ação que troque `#workspace` (como marcar um item pago ou mudar de mês) apaga o texto não salvo em `#free-notes-area`, sem aviso `beforeunload` nem backup temporário em `snapshotWorkspaceUiState`.

26. **Foco de teclado oculto no seletor de mês e navegação incompleta no grid (`templates/partials/workspace.html:43-58`, `static/app.css:2960-2972`):**
    - `.month-picker-native` tem `opacity: 0`, escondendo o anel `:focus-visible` do input; falta `.month-picker-wrap:focus-within` com contorno `--rose`.
    - O calendário usa `role="grid"`, mas ainda não implementa navegação por setas (`ArrowLeft`/`ArrowRight`/`ArrowUp`/`ArrowDown`).

27. **Microdetalhes de copy e alinhamento documental pós-`ca053e6`:**
    - `templates/partials/workspace.html:584`: exibe `({{ card.count }} item)` sempre no singular (`"4 item"`).
    - `templates/partials/workspace.html:1301`: rodapé exibe `financas.db` fixo mesmo quando `FINANCAS_DB_PATH` aponta para outro arquivo.
    - `templates/partials/entry_modal.html:214-224`: informar `Parcelas >= 2` não ativa visualmente `Repetir todo mês` nem mostra prévia do mês final; falta opção "Já pago/recebido" na criação.
    - `templates/partials/budgets_modal.html` + `README.md:17`: a documentação fala em agrupamento visual por macrocategoria, mas o modal lista em ordem alfabética simples com subtítulo de texto.
    - `.planning/CONVENTIONS.md:9,13,19` e `DESIGN.md:120,136` ainda mencionam `verify_app.py`, bibliotecas via CDN e auditoria visual pendente.

28. **Lacunas relevantes na suíte de testes (`tests/test_app.py`):**
    - Não há cobertura para: `delete_entry` (`this_month` e `from_month` com parcelas), `delete_category` (`move_to` e última categoria), `couple_income` nos recibos, `GET /calendar-day` com filtros combinados, `POST /entries/{id}/paid-by`, `DELETE /settings/month-split`, falha de FK/tamanho > 10 MB em `restore_full_backup`, CSRF na mesma máquina em porta diferente, busca com acentos, concorrência SQLite e benchmark com milhares de lançamentos.

---

## 2. Catálogo Exaustivo de Novas Features

Para que o app cresça muito sem perder a calma visual do Caderninho de Cerejas, cada feature abaixo declara claramente onde vive (página principal, gaveta lateral, modal ou folha dedicada do caderno) e como se encaixa no esquema SQLite `v3+`.

### Domínio A: Inteligência Financeira Local (100% Python, Zero Nuvem/IA Externa)

#### A1. Projeção de Fluxo de Caixa Diário (30 / 90 / 180 / 365 dias)
- **Problema real que resolve:** Mesmo fechando o mês no azul, um casal pode ficar no vermelho no dia 15 se o aluguel e o cartão vencerem antes do segundo salário cair. Hoje o app só mostra totais mensais, sem enxergar o saldo dia a dia nem o efeito futuro das parcelas terminando.
- **Como funciona na visão do usuário (Caderninho de Cerejas):**
  - Na nova folha **Cartões & Fluxo** (com mini-alerta na faixa do Canvas quando houver risco de caixa negativo no mês atual), exibe um gráfico de linha/área SVG limpo sobre fundo pautado com horizonte selecionável (`30d`, `90d`, `180d`, `365d`).
  - Destaca o **menor saldo projetado do período** (ponto cereja se `< 0`, âmbar se abaixo de uma margem de segurança configurável, matcha se confortável) e mostra linha pontilhada de comparação: *"Cenário só fixos/parcelas"* vs *"Cenário realista (com média histórica de variáveis)"*.
  - Clicar em um dia crítico abre o detalhamento exato do que entra e sai naquela data.
- **Banco, rotas e serviços:**
  - Migração `v3`: reutiliza `entries`, `entry_months`, `goals`, `accounts` (saldo inicial) e `seasonal_events`. Nova coluna opcional em `settings`: `cash_safety_floor REAL DEFAULT 0.0`.
  - Novo serviço `services/forecast.py`: `build_cashflow_projection(start_date, days, scenario)` usando `Decimal` e calendário real (`effective_day`).
  - Rotas em novo `routers/analytics.py`: `GET /fluxo`, `GET /fluxo/chart?days=90&scenario=real`.
- **Complexidade / Impacto:** `M` / `Alto`.
- **Riscos e como evitar poluir a página única:** Evitar colocar mais um gráfico grande no `#workspace`. Na página principal aparece apenas um chip discreto no Hub quando houver vale negativo previsto (*"Atenção: caixa previsto fica negativo em -R$ 420 no dia 18"* com link para `/fluxo`).

#### A2. Detector Automático de Anomalias, Duplicidades e Assinaturas Esquecidas
- **Problema real que resolve:** Contas de luz/mercado sobem silenciosamente mês a mês, serviços de streaming aumentam sem aviso e cobranças duplicadas passam batido no dia a dia corrido.
- **Como funciona na visão do usuário:**
  - Gera "bilhetinhos de atenção" determinísticos na Central de Alertas e na folha **Análises**:
    - **Conta fora da curva:** *"Energia veio R$ 310 (+38% acima da sua mediana de R$ 225 nos últimos 6 meses)"*.
    - **Aumento silencioso de recorrência:** *"Internet subiu em 2 meses seguidos (R$ 119 -> R$ 134 -> R$ 149)"*.
    - **Possível duplicidade:** *"Dois lançamentos de R$ 89,90 em 'Mercado' com 1 dia de diferença"*.
    - **Assinatura sem revisão:** *"Streaming X está recorrente há 9 meses (R$ 658/ano). Vale manter?"* com botão 1-clique **Enviar para o Caderno de Cortes**.
- **Banco, rotas e serviços:**
  - Migração `v3`: tabela `dismissed_alerts (alert_key TEXT PRIMARY KEY, dismissed_at TEXT, snooze_until_month TEXT)` para o casal silenciar alertas legítimos (ex.: conta de dezembro mais alta por viagem).
  - Novo serviço `services/intelligence.py`: cálculos estatísticos em Python puro (`median`, desvio absoluto mediano `MAD`, detecção de tendências e duplicidades).
  - Rotas: `GET /alerts`, `POST /alerts/{key}/dismiss`, `POST /alerts/{key}/to-note`.
- **Complexidade / Impacto:** `M` / `Alto`.
- **Riscos e como evitar poluir:** Falsos positivos geram fadiga. Exigir mínimo de 3 meses de histórico para anomalia percentual, usar mediana em vez de média simples (robusta a outliers), permitir "Ignorar este alerta" e concentrar tudo no sininho da topbar.

#### A3. Termômetro de Reserva de Emergência e Índice de Saúde Financeira do Casal
- **Problema real que resolve:** Saber que sobraram R$ 800 no mês não responde à pergunta estratégica: *"Se um de nós perder a renda amanhã, por quantos meses conseguimos manter a casa de pé?"*
- **Como funciona na visão do usuário:**
  - Card acolhedor na folha **Análises** (e badge compacto opcional na seção `#objetivos`) mostrando:
    - **Meses de Tranquilidade:** `Reserva atual / Custo Essencial Mensal` (ex.: `4,2 meses` de meta `6 meses`), com barra segmentada em blocos de 1 mês.
    - **Índice de Saúde do Casal (0 a 100)** transparente e clicável, abrindo a decomposição dos 5 pilares reais (Taxa de Poupança, Peso dos Fixos, Cobertura da Reserva, Comprometimento com Parcelas/Cartão e Aderência às Metas `%`), cada um com dica objetiva de como subir a nota.
- **Banco, rotas e serviços:**
  - Migração `v3`: `macro_categories.is_essential INTEGER NOT NULL DEFAULT 0`, `goals.is_emergency_fund INTEGER NOT NULL DEFAULT 0`, `settings.emergency_target_months INTEGER NOT NULL DEFAULT 6`.
  - Serviço `services/intelligence.py`: `compute_financial_health(conn, month)`.
- **Complexidade / Impacto:** `P` / `Alto`.
- **Riscos e como evitar poluir:** Nunca julgar o casal com texto moralista nem esconder a fórmula. Exibir sempre a conta aberta (*"Custo essencial: R$ X/mês baseado nas suas macros essenciais"*), mantendo apenas um indicador sutil na página principal.

#### A4. Laboratório "E se?" (Simulador Financeiro em Sandbox Local)
- **Problema real que resolve:** Antes de parcelar uma geladeira em 10x, mudar de emprego ou alterar a divisão do casal, o casal hoje precisa "sujar" o banco cadastrando lançamentos falsos ou abrir uma planilha paralela.
- **Como funciona na visão do usuário:**
  - Modal amplo ou gaveta **Simular "E se?"** (acessível pelo Hub e pela folha Análises) com faixa visual indicando **"Modo simulação: nada é salvo"**.
  - 5 simuladores imediatos rodando sobre os dados reais do mês em memória:
    1. **Nova compra parcelada:** valor, parcelas (`Nx`), cartão e responsável -> mostra imediatamente novo saldo dos próximos N meses, impacto no bolso de cada um e se alguma categoria estoura a meta `%`.
    2. **Acelerar objetivos:** simular `+$ X/mês` ou marcar cortes do Caderno -> mostra nova data de conclusão de cada objetivo.
    3. **Queda ou mudança de renda:** simular redução de `%` ou perda temporária de renda de P1 ou P2 -> calcula déficit mensal e quantos meses a reserva aguenta.
    4. **Comparar regras de divisão:** tabela lado a lado comparando sobra de P1 e P2 em Proporcional, 50/50, Manual e Renda Conjunta abatendo fixos.
    5. **Antecipar parcela ou dívida:** compara desconto na antecipação versus rendimento da reserva (`% CDI` informado).
  - Botão final opcional: **Transformar simulação em plano real** (abre modal pré-preenchido).
- **Banco, rotas e serviços:**
  - Zero escrita no banco durante simulação! Tudo roda em memória em `services/simulator.py` reutilizando `services/finance.py`.
  - Rotas em `routers/analytics.py`: `GET /modal/simulator`, `POST /simulator/run` (HTMX atualiza apenas o painel de resultados em `< 20ms`).
- **Complexidade / Impacto:** `M` / `Alto`.
- **Riscos e como evitar poluir:** O risco é criar um formulário confuso com 20 campos de uma vez. Solução: abas limpas (1 cenário ativo por vez) e resultados sempre traduzidos para os mesmos 3 cartões familiares do app (Hub, Bolso P1/P2 e Prazo dos Objetivos).

#### A5. Motor de Recomendações Determinísticas (Caderno <-> Metas <-> Objetivos)
- **Problema real que resolve:** Hoje o Caderno de Cortes (`notes_plan`), as Metas `%` e os Objetivos (`goals`) não conversam entre si; o casal anota cortes possíveis, mas não vê qual decisão gera o maior ganho real.
- **Como funciona na visão do usuário:**
  - Dentro do próprio Caderno (`#notas`), cada item `Cortar` ou `Revisar` com `estimated_saving > 0` exibe uma linha sutil calculada na hora: *"Economizar isso antecipa 'Viagem' em 3 meses"* ou *"Zera o estouro de 'Lazer'"*.
  - No topo do Caderno, um resumo ordena os 3 cortes de maior impacto no objetivo prioritário, com botão 1-clique para aplicar (criar aporte extra no objetivo).
- **Banco, rotas e serviços:**
  - Migração opcional `v3`: `goals.priority INTEGER NOT NULL DEFAULT 0` (para definir qual objetivo é o foco principal).
  - Lógica pura em `services/intelligence.py`, injetada em `build_notes_context`.
- **Complexidade / Impacto:** `P` / `Médio`.
- **Riscos e como evitar poluir:** Manter a regra sagrada de que o Caderno nunca altera o saldo oficial automaticamente; as recomendações são apenas badges informativos sutis de 1 linha.

---

### Domínio B: Finanças Reais do Brasil para Casal

#### B1. Importador Inteligente de Extratos e Faturas (`OFX`, `CSV` Bancário BR e `PDF` Local) + Regras Aprendidas
- **Problema real que resolve:** Digitar 60 compras do mês manualmente no cartão ou conta corrente é a principal causa de abandono de apps locais de finanças.
- **Como funciona na visão do usuário:**
  - Modal/subpágina **Importar Extrato / Fatura** com fluxo em 3 passos claros:
    1. **Upload local:** aceita `.ofx`, `.csv` (perfis prontos para Nubank, Inter, Itaú, Bradesco, Santander, C6, Caixa, BB e mapeamento manual de colunas) e `.pdf` de fatura (via `pypdf` local, opcional). Usuário escolhe a conta ou cartão e o responsável padrão.
    2. **Conciliação e revisão rápida:** tabela limpa mostrando apenas itens novos (duplicados já marcados e pulados automaticamente por hash!). Cada linha já traz **categoria sugerida** (por regras aprendidas + similaridade local), detecção automática de parcela no texto (`"LOJA X 03/10"` -> `installment_total=10`, calculando o `start_month` original!), seletor rápido `Casal / P1 / P2`, checkbox `Incluir` e atalho `Salvar regra` (*"Sempre classificar 'IFOOD' como Delivery"*).
    3. **Confirmar importação:** insere tudo em uma única transação SQLite com resumo (*"28 importados, 4 duplicados ignorados, 3 novas regras salvas"*) e opção **Desfazer lote** (`batch_id`).
- **Banco, rotas e serviços:**
  - Migração `v4`:
    - `import_batches (id, source_type, filename, account_or_card, created_at, item_count)`
    - `import_rules (id, pattern, match_type, category, owner, payment_method, card_id, default_paid_by, priority, hits_count)`
    - Colunas em `entries`: `import_hash TEXT`, `import_batch_id INTEGER REFERENCES import_batches(id) ON DELETE SET NULL`, `purchase_date TEXT`. Índice único parcial `idx_entries_import_hash ON entries(import_hash) WHERE import_hash IS NOT NULL`.
  - Novos módulos `services/importers/` (`ofx_parser.py`, `csv_profiles.py`, `pdf_parser.py`, `rule_engine.py`) e `routers/imports.py`.
- **Complexidade / Impacto:** `G` / `Alto`.
- **Riscos e como evitar poluir:** Formatos bancários mudam com frequência, especialmente PDFs. Solução: tratar `OFX` e `CSV` (com mapeador visual genérico de fallback) como cidadãos de primeira classe e `PDF` como parser assistido com revisão obrigatória; isolar o fluxo inteiro em modal/página `/importar` sem tocar no Canvas.

#### B2. Gestão Real de Cartões de Crédito (Ciclo Fechamento/Vencimento, Limite e Antecipação)
- **Problema real que resolve:** Hoje `card_name` é texto livre em `entries`. O app não sabe quando a fatura fecha (uma compra dia 22 cai neste mês ou no próximo?), quanto do limite total está comprometido com parcelas futuras, nem permite antecipar parcelas com desconto.
- **Como funciona na visão do usuário:**
  - Cadastro de cartões reais na folha **Cartões & Fluxo** (com atalho no modal de configurações): nome, titular (`P1`/`P2`/`Casal`), dia de fechamento, dia de vencimento, limite total e cor (`green`/`rose`/`red`).
  - No modal de lançamento, escolher cartão + **data da compra** calcula e exibe automaticamente: *"Fatura de Jan/27 (fecha dia 18, vence dia 25)"*.
  - Painel de cada cartão mostra: **Fatura atual**, **Limite comprometido** (somando todas as parcelas futuras abertas!), **Limite disponível**, selo **"Melhor dia para comprar"** (dia seguinte ao fechamento), lista de **Assinaturas no cartão**, botão **Pagar fatura** (marca todos os itens da fatura como pagos de uma vez ou registra pagamento parcial alertando sobre rotativo) e botão **Antecipar parcelas** (permite quitar parcelas futuras no mês atual com campo de desconto real).
- **Banco, rotas e serviços:**
  - Migração `v4`:
    - `credit_cards (id, name UNIQUE COLLATE NOCASE, owner, closing_day, due_day, credit_limit, color_key, is_active, created_at)`
    - `card_statements (card_id, month, status CHECK('open','closed','paid','partial'), paid_amount, paid_at, PRIMARY KEY(card_id, month))`
    - Colunas em `entries`: `card_id INTEGER REFERENCES credit_cards(id) ON DELETE SET NULL`, `purchase_date TEXT`, `installment_group_id TEXT`.
    - Migração automática converte `entries.card_name` distintos existentes em registros de `credit_cards` sem perder nenhum dado.
  - Novo repositório `repositories/cards.py`, serviço `services/cards.py` e rotas em `routers/cards.py`.
- **Complexidade / Impacto:** `G` / `Alto`.
- **Riscos e como evitar poluir:** O resumo compacto `card-summary-box` no Canvas continua leve (apenas total da fatura por cartão com link direto para a folha **Cartões & Fluxo**).

#### B3. Eventos Anuais, Sazonais e Provisões Mensais ("Sinking Funds" + 13º / Férias / PLR)
- **Problema real que resolve:** Todo começo de ano (IPVA, IPTU, seguro, matrícula, material escolar) e datas especiais (aniversários, Natal, revisões) quebram o orçamento mensal porque não aparecem nos outros 11 meses. Do lado das entradas, 13º salário, férias e PLR acabam sendo gastos sem plano prévio.
- **Como funciona na visão do usuário:**
  - Seção **Sazonais & Provisões** (na folha **Cartões & Fluxo** ou aba em **Objetivos**): o casal cadastra despesas anuais com mês previsto e valor (ex.: `IPVA: R$ 2.400 em Jan`, `Seguro: R$ 1.800 em Ago`, `Natal: R$ 1.200 em Dez`).
  - O app calcula a **provisão mensal automática** (ex.: `R$ 450/mês`) e oferece 1 clique para gerar o "Cofrinho de Sazonais" no mês (ou um objetivo dedicado) de modo que, quando janeiro chegar, o dinheiro já esteja reservado.
  - Para receitas sazonais (`13º`, `Férias`, `PLR`, `IRPF`), permite pré-definir a regra de destino (`50% Objetivos`, `30% Provisão Anual`, `20% Livre`) antes mesmo de o dinheiro cair.
- **Banco, rotas e serviços:**
  - Migração `v4`: `seasonal_events (id, kind CHECK('income','expense'), title, category, owner, annual_amount, due_month_num CHECK(1..12), is_active, auto_provision INTEGER, notes)`.
  - Serviço `services/seasonal.py` integrado à projeção de 365 dias (`A1`) e opcionalmente ao bloco de objetivos.
- **Complexidade / Impacto:** `M` / `Alto`.
- **Riscos e como evitar poluir:** Evitar dupla contagem entre a provisão mensal e o gasto efetivo no mês do vencimento: quando o evento sazonal vence no mês `due_month_num`, o gasto pode ser marcado como "Coberto pela provisão", não estourando a meta mensal.

#### B4. Contas Bancárias, Saldo Real e Transferências Internas
- **Problema real que resolve:** Hoje o app sabe o planejado e o que foi marcado como pago/recebido, mas não sabe quanto realmente existe hoje na conta de cada um ou na conta conjunta. Transferir R$ 1.000 da conta pessoal para a conta conjunta hoje não tem lugar próprio (se lançar como gasto/entrada, infla o orçamento!).
- **Como funciona na visão do usuário:**
  - Cadastro de **Contas / Carteiras** na folha **Patrimônio** (`Conta Corrente P1`, `Conta Conjunta`, `Caixinha Liquidez`, `Dinheiro`), com saldo atual conciliável (*"Conferir saldo real"*).
  - Novo tipo opcional de movimentação: **Transferência interna** (origem -> destino, incluindo Pix de acerto do casal e aportes para objetivos!), que ajusta o saldo das contas envolvidas **sem alterar** receitas, despesas ou metas `%`.
  - Diferença entre saldo calculado e saldo bancário real acende lembrete suave (*"Falta lançar R$ 84,50 na Conta Conjunta para bater com o extrato"*).
- **Banco, rotas e serviços:**
  - Migração `v5`:
    - `accounts (id, name UNIQUE COLLATE NOCASE, account_type, owner, initial_balance, initial_date, is_liquid, include_in_net_worth, is_archived)`
    - `transfers (id, from_account_id, to_account_id, amount, transfer_date, month, note, related_settlement_id, related_goal_id)`
    - Coluna opcional `entries.account_id REFERENCES accounts(id) ON DELETE SET NULL`.
  - Repositório `repositories/accounts.py` e rotas em `routers/wealth.py`.
- **Complexidade / Impacto:** `G` / `Alto`.
- **Riscos e como evitar poluir:** Tornar `account_id` 100% **opcional** no modal de lançamento! Casais que só querem usar o Canvas simples nunca são obrigados a cadastrar conta bancária.

#### B5. Gestão de Dívidas e Financiamentos (Tabela Price e SAC + Amortização)
- **Problema real que resolve:** Casais com financiamento imobiliário, de carro ou empréstimo pessoal precisam acompanhar saldo devedor real, juros pagos e decidir se compensa amortizar no prazo ou na parcela.
- **Como funciona na visão do usuário:**
  - Na folha **Patrimônio**, aba **Dívidas & Financiamentos**: cadastra saldo devedor, taxa de juros mensal/anual, sistema (`Price`, `SAC` ou `Fixo`), prazo restante e vincula (opcionalmente) ao lançamento recorrente da parcela no Canvas.
  - Exibe gráfico SVG da curva de saldo devedor vs juros acumulados e **Simulador de Amortização Extraordinária**: digita *"E se amortizarmos R$ 5.000 hoje?"* e vê lado a lado *"Reduzir prazo: elimina 14 parcelas e economiza R$ 11.420 em juros"* vs *"Reduzir parcela: cai R$ 68/mês"*.
- **Banco, rotas e serviços:**
  - Migração `v5`: `debts (id, title, owner, system CHECK('price','sac','fixed'), principal_initial, current_balance, annual_rate_pct, remaining_months, linked_entry_id, notes)` e `debt_amortizations (id, debt_id, month, extra_amount, mode CHECK('term','installment'), interest_saved, created_at)`.
  - Serviço `services/debts.py` com fórmulas exatas em `Decimal` (zero float drift).
- **Complexidade / Impacto:** `M` / `Médio`.
- **Riscos e como evitar poluir:** Fica 100% isolado na folha **Patrimônio**; o Canvas continua vendo apenas a parcela mensal normal.

#### B6. Carteira de Investimentos Simples, Alocação e Patrimônio Líquido
- **Problema real que resolve:** Conforme o casal evolui de "fechar o mês" para "construir patrimônio", surge a necessidade de enxergar o todo: saldo em contas + investimentos + objetivos menos dívidas = **Patrimônio Líquido do Casal**.
- **Como funciona na visão do usuário:**
  - Folha **Patrimônio** com visão limpa e sem jargão de home broker:
    - **Evolução do Patrimônio Líquido** (gráfico SVG mensal de Ativos, Passivos e Patrimônio Líquido).
    - **Carteira manual descomplicada:** ativos agrupados por classe (`Liquidez / Reserva`, `Renda Fixa`, `Ações`, `FIIs`, `Previdência`, `Outros`), atualização mensal de saldo com cálculo automático de rendimento no mês (`saldo_atual - saldo_anterior - aportes`), vínculo opcional com objetivos (`goals`) e barra de **Alocação Alvo `%` vs Real `%`** (*"Neste mês, para manter sua alocação, priorize R$ 600 em Renda Fixa"*).
    - **Calculadora de Independência Financeira / Juros Compostos** 100% offline usando a taxa real de poupança do casal.
- **Banco, rotas e serviços:**
  - Migração `v5`:
    - `investments (id, name, asset_class, owner, target_alloc_pct, linked_goal_id, rate_label, notes, is_archived)`
    - `investment_snapshots (investment_id, month, balance, net_contribution, PRIMARY KEY(investment_id, month))`
  - Serviço `services/wealth.py` e rotas em `routers/wealth.py`.
- **Complexidade / Impacto:** `G` / `Alto`.
- **Riscos e como evitar poluir:** Não tentar virar planilha tributária de IR de bolsa (preço médio de centenas de notas de corretagem). Foco em **clareza patrimonial mensal de casal** com 1 atualização rápida por mês durante o Ritual de Fechamento.

#### B7. Acerto Acumulado entre Meses, Divisão Customizada por Lançamento e Política de Renda Conjunta
- **Problema real que resolve:** Na vida real, nem toda conta conjunta segue a mesma regra (ex.: casa é 60/40, mas a viagem é 50/50 e uma compra pessoal passada no cartão do outro é 0/100). Além disso, se o Pix de acerto não foi feito em novembro, o valor deveria acumular para dezembro em vez de sumir!
- **Como funciona na visão do usuário:**
  - **Botão rápido de pagador (`paid_by`) direto na linha** (1 clique alterna ou abre micro-seletor `P1 / P2 / Conj.`, finalmente ativando a rota `/entries/{id}/paid-by`).
  - **Divisão por lançamento:** opção expansível no modal de lançamento (*"Regra diferente só neste gasto"*, ex.: `50/50`, `70/30` ou `100% P2 (reembolso)`).
  - **Card de Acerto evoluído:** mostra `"Saldo de meses anteriores"` + `"Contas pagas em Dez/26"` + alerta `"3 contas pagas sem pagador informado"` + botão **"Registrar Pix feito"** (total ou parcial), zerando ou abatendo o saldo acumulado com histórico auditável.
  - **Política de Renda Conjunta** nas configurações: escolher entre `Manter separado no resumo` (atual), `Abater das despesas compartilhadas antes do rateio` ou `Ratear para os bolsos (50/50 ou proporcional)`.
- **Banco, rotas e serviços:**
  - Migração `v3`:
    - `entries.split_override_p1_pct REAL` (nullable; `0..100`, quando preenchido sobrescreve a regra do mês só para aquele lançamento).
    - `settings.couple_income_policy TEXT NOT NULL DEFAULT 'separate' CHECK(couple_income_policy IN ('separate','offset_shared','split_pockets'))`.
    - `settlements (id, month, from_partner CHECK('p1','p2'), to_partner CHECK('p1','p2'), amount REAL, settled_date TEXT, note TEXT, created_at TEXT)`.
  - Atualização direta em `services/finance.py` (`build_workspace_context`) e `routers/entries.py` / novo `routers/settlements.py`.
- **Complexidade / Impacto:** `M` / `Alto`.
- **Riscos e como evitar poluir:** Manter os controles avançados recolhidos atrás de um toggle discreto no modal de lançamento; na página principal só aparece o card de acerto já existente, agora muito mais útil e honesto.

#### B8. Inflação Pessoal do Casal e Índice de Rigidez do Custo de Vida
- **Problema real que resolve:** O IPCA oficial diz 4,5%, mas o mercado, o condomínio e o plano de saúde do casal subiram 14% em 12 meses. Enxergar a própria inflação ajuda a renegociar contratos e reajustar metas `%`.
- **Como funciona na visão do usuário:**
  - Card analítico na folha **Análises** comparando a cesta de despesas recorrentes e categorias do trimestre atual versus 6 e 12 meses atrás:
    - Taxa de **Inflação Pessoal do Casal (12m)** + top 5 itens/categorias que mais encareceram em `%` e `R$`.
    - Barra de **Rigidez Orçamentária**: `% Custos Fixos Comprometidos` vs `% Variáveis Ajustáveis` vs `% Livre/Objetivos`.
- **Banco, rotas e serviços:**
  - Sem nova tabela obrigatória (usa histórico de `entries` + `entry_months` + `macro_categories.is_essential`).
  - Função `compute_personal_inflation(conn, month)` em `services/intelligence.py`.
- **Complexidade / Impacto:** `P` / `Médio`.
- **Riscos e como evitar poluir:** Exibir estado vazio honesto quando houver menos de 3 meses de histórico real, evitando números artificiais.

---

### Domínio C: Experiência de Casal, Rituais e Produtividade

#### C1. Ritual de Fechamento do Mês (Wizard Guiado + Selo Mensal Imutável)
- **Problema real que resolve:** Sem um ritual de fechamento, pendências ficam esquecidas, variáveis reais não são conferidas, o Pix de acerto atrasa e o casal nunca tem certeza se o mês passado "fechou de verdade".
- **Como funciona na visão do usuário:**
  - Botão discreto no topo do mês (**"Fechar Dez/26"** na última semana do mês ou em meses passados em aberto).
  - Abre um modal-wizard calmo em 5 etapas rápidas:
    1. **Pendências do mês:** lista tudo que ainda não está pago/recebido com botões rápidos (`Pagar`, `Ajustar valor`, `Pular este mês`).
    2. **Acerto do casal:** mostra contas sem pagador + botão de registrar Pix de acerto.
    3. **Objetivos:** confirma aportes guardados no mês.
    4. **Resumo & 1 combinado:** mostra onde bateu/passou metas `%`, destaca 1 corte sugerido do Caderno e permite escrever uma nota-memória (*"Mês da mudança, seguramos bem o delivery!"*).
    5. **Selar o mês:** gera um **carimbo visual de cereja selada** no cabeçalho do mês e salva um snapshot imutável (com opção explícita de reabrir se precisar corrigir algo depois).
- **Banco, rotas e serviços:**
  - Migração `v3`: `month_closures (month PRIMARY KEY, closed_at, mood_p1, mood_p2, reflection_note, snapshot_json, total_income, total_expenses, total_goals, free_balance, is_locked INTEGER DEFAULT 1)`.
  - Rotas em `routers/closures.py`: `GET /modal/close-month`, `POST /months/{month}/close`, `POST /months/{month}/reopen`.
- **Complexidade / Impacto:** `M` / `Alto`.
- **Riscos e como evitar poluir:** O selo não deve travar o casal com burocracia punitiva; se precisar corrigir um mês selado, um botão claro `"Reabrir mês"` desbloqueia com confirmação.

#### C2. Relatório Mensal e Anual Imprimível / Exportação Standalone (HTML + PDF Local)
- **Problema real que resolve:** Muitos casais gostam de arquivar o fechamento do mês/ano, mandar o resumo um para o outro ou imprimir uma folha bonita para revisar juntos na mesa.
- **Como funciona na visão do usuário:**
  - No modal de Backup/Exportação e ao finalizar o Fechamento do Mês:
    - **Baixar Folha do Mês (HTML Standalone):** gera um único arquivo `.html` 100% autocontido (CSS inline + gráficos SVG inline, sem precisar do servidor rodando!) com resumo, recibos de bolso, metas, objetivos e evolução.
    - **Imprimir / Salvar PDF:** folha `@media print` dedicada com layout editorial A4 limpo (ou geração direta de PDF via `reportlab` opcional em Python).
- **Banco, rotas e serviços:**
  - Sem alteração de banco.
  - Novo template `templates/report_standalone.html` + `services/reports.py` + rotas `GET /report/month.html`, `GET /report/year.html` (e opcional `GET /report/month.pdf`).
- **Complexidade / Impacto:** `P` / `Médio`.
- **Riscos e como evitar poluir:** Fica apenas nos menus de exportação e no passo final do fechamento, com custo zero no layout principal.

#### C3. Linha do Tempo do Casal, Diário Financeiro e Retrospectiva Anual ("Wrapped Local")
- **Problema real que resolve:** Finanças pessoais costumam parecer uma lista interminável de contas a pagar. Celebrar conquistas concretas mantém o casal motivado no longo prazo.
- **Como funciona na visão do usuário:**
  - Na folha **Análises & Memórias**:
    - **Linha do Tempo do Casal:** marcos detectados automaticamente (*"Quitamos a geladeira (10/10)"*, *"Objetivo Viagem 100% concluído"*, *"Recorde de sobra do ano"*) intercalados com memórias dos fechamentos mensais e anotações manuais.
    - **Retrospectiva Anual (`2026 em Nossas Cerejas`):** resumo visual 100% calculado dos dados do SQLite: total recebido/gasto/guardado no ano, mês mais econômico, categoria campeã, total de parcelas encerradas, quanto os cortes marcados como feitos no Caderno pouparam no ano e evolução dos objetivos.
- **Banco, rotas e serviços:**
  - Migração `v4`: `couple_milestones (id, month, title, description, kind CHECK('auto','manual','goal_reached','debt_paid'), metric_value, created_at)`.
  - Serviço `services/retrospective.py` + rotas `GET /analises/retrospectiva?year=2026`, `POST /milestones`.
- **Complexidade / Impacto:** `M` / `Médio`.
- **Riscos e como evitar poluir:** Fica inteiramente na folha **Análises & Memórias**; nunca interrompe o trabalho diário com pop-ups forçados.

#### C4. Lista de Desejos com Período de Reflexão ("Geladeira de 30 Dias")
- **Problema real que resolve:** Compras por impulso são a maior sabotagem das metas do casal. Esperar 15 ou 30 dias elimina grande parte dos gastos que pareciam urgentes na hora.
- **Como funciona na visão do usuário:**
  - Nova aba/tipo integrada ao Caderno (`#notas` -> `Lista de Desejos / Geladeira`) ou filtro dentro de `notes_plan`: o casal anota o desejo, valor estimado, quem quer e o prazo de espera (`7`, `15` ou `30 dias`).
  - Mostra contagem regressiva (*"Faltam 12 dias na geladeira"*) e **custo de oportunidade real** (*"Equivale a 2,1 meses do aporte de 'Viagem'"*).
  - Quando o prazo vence, destaca suavemente com 3 botões: **Ainda queremos (virar gasto)**, **Juntar antes (virar objetivo)** ou **Desistimos (celebrar economia evitada!)**, somando a economia evitada no painel de conquistas!
- **Banco, rotas e serviços:**
  - Migração `v3`: estender `notes_plan` com `kind IN ('cut','adjust','idea','wish')`, `wait_until_date TEXT`, `wish_status TEXT CHECK(wish_status IN ('cooling','ready','bought','abandoned'))`, `decided_at TEXT`.
  - Evolução limpa de `repositories/notes.py`, `routers/notes.py` e `templates/partials/notes_list.html`.
- **Complexidade / Impacto:** `P` / `Alto`.
- **Riscos e como evitar poluir:** Reaproveita o componente do Caderno já existente com filtro por abas (`Cortes & Ideias` | `Geladeira`), sem criar uma 7ª seção pesada na página.

#### C5. Anexos e Comprovantes Locais (Nota Fiscal, Boleto, Garantia)
- **Problema real que resolve:** Na hora de acionar uma garantia, conferir um boleto pago ou comprovar um pagamento de conta dividida, o arquivo está perdido no WhatsApp ou no e-mail.
- **Como funciona na visão do usuário:**
  - Dentro do modal de edição de lançamento, uma seção discreta **Comprovantes & Garantia**: anexar imagem (`.jpg`, `.png`, `.webp`) ou `.pdf`, opcionalmente informando data de fim da garantia (`warranty_until`).
  - Ícone de clipe discreto na linha do lançamento quando há anexo; clique abre prévia segura inline. Se a garantia estiver a 30 dias de vencer, gera alerta local.
  - Arquivos salvos em `<dir_do_db>/attachments/` (ou `FINANCAS_ATTACHMENTS_DIR`, fora do Git!) com nomes UUID aleatórios e validação de MIME/magic bytes (e compressão opcional de fotos via `Pillow`).
- **Banco, rotas e serviços:**
  - Migração `v5`: `entry_attachments (id, entry_id REFERENCES entries(id) ON DELETE CASCADE, month, original_name, stored_name, mime_type, size_bytes, warranty_until, created_at)`.
  - Rotas em `routers/attachments.py`: `POST /entries/{id}/attachments`, `GET /attachments/{att_id}` (com `Content-Disposition` seguro e `nosniff`), `DELETE /attachments/{att_id}`.
  - Backup JSON pode exportar versão leve (só metadados) ou pacote `.zip` completo (`backup.json` + `attachments/`).
- **Complexidade / Impacto:** `M` / `Médio`.
- **Riscos e como evitar poluir:** Validar extensão + magic bytes + limite de tamanho por arquivo (ex.: 5 MB), nunca servir HTML/SVG carregado pelo usuário (evita XSS sob mesmo origin!) e manter `attachments/` no `.gitignore`.

#### C6. Etiquetas Livres (`#tags`), Modelos Rápidos (Templates) e Ações em Lote
- **Problema real que resolve:** Categorias são hierárquicas (1 por gasto), mas gastos reais cruzam categorias (ex.: `#viagem-praia` tem Transporte, Mercado e Lazer; `#reforma` tem Moradia e Outros). Além disso, repetir lançamentos frequentes e atualizar 10 contas pagas uma por uma consome cliques demais.
- **Como funciona na visão do usuário:**
  - **Tags (`#etiqueta`):** campo de chips no modal de lançamento e filtro por `#tag` na busca/calendário/análises, com card instantâneo *"Total da tag #viagem-praia: R$ 2.840 em 11 lançamentos"*.
  - **Modelos Rápidos:** barra de 4 a 6 atalhos favoritos no topo do modal de novo lançamento (*"Mercado"*, *"Delivery"*, *"Gasolina"*, *"Farmácia"*) que preenchem categoria, responsável, cartão e pagador com 1 clique (só falta o valor!).
  - **Ações em Lote:** botão `"Selecionar vários"` no calendário/lista de gastos liberando barra contextual: **Marcar pagos**, **Definir quem pagou**, **Mover categoria**, **Reajustar recorrências (`+%` ou `+R$`)** e **Duplicar variáveis do mês anterior**.
- **Banco, rotas e serviços:**
  - Migração `v4`:
    - `tags (id, name UNIQUE COLLATE NOCASE, color_key)`
    - `entry_tags (entry_id REFERENCES entries(id) ON DELETE CASCADE, tag_id REFERENCES tags(id) ON DELETE CASCADE, PRIMARY KEY(entry_id, tag_id))`
    - `entry_templates (id, label, kind, title, category, owner, default_amount, payment_method, card_id, default_paid_by, sort_order)`
  - Rotas em `routers/entries.py` (`/entries/batch`, `/templates`) e `routers/tags.py`.
- **Complexidade / Impacto:** `M` / `Alto`.
- **Riscos e como evitar poluir:** Modo de seleção múltipla fica oculto até ser ativado explicitamente; modelos rápidos vivem dentro do modal `+ Lançar`, economizando cliques sem adicionar ruído à página.

#### C7. Visualizações Avançadas em SVG Puro e Modo Envelopes / Base Zero Opcional
- **Problema real que resolve:** Gráficos de barras mensais de 3 colunas mostram o macro, mas não revelam *qual categoria cresceu ao longo do ano*, *em quais dias da semana o casal gasta mais*, nem permitem comparar dois meses distantes.
- **Como funciona na visão do usuário:**
  - Todas concentradas na folha **Análises & Memórias**, em SVG inline puro (0 bibliotecas externas, 100% compatíveis com modo privacidade):
    1. **Heatmap Anual (365 dias):** grade de quadradinhos em escala creme -> rosa -> cereja mostrando intensidade diária de gastos e contagem de **Dias sem gasto supérfluo**.
    2. **Sankey Anual / Trimestral:** evolução direta das curvas Bézier do Canvas para o acumulado de 3, 6 ou 12 meses (`Rendas -> Macrocategorias -> Categorias -> Objetivos / Livre`).
    3. **Evolução por Categoria / Macrocategoria (12m):** gráfico de linhas/barras empilhadas clicável por macro.
    4. **Comparador de 2 Meses Quaisquer:** seleciona `Mês A` vs `Mês B` e vê tabela de deltas por categoria, sobra de cada bolso e taxa de poupança.
    5. **Modo Envelopes / Base Zero com Rollover (opcional nas configurações):** permite que saldo não gasto de uma categoria com meta `%` (ex.: sobrou R$ 120 de `Lazer`) acumule ou zere no mês seguinte, com visual de envelope de papel dobrado.
- **Banco, rotas e serviços:**
  - Migração `v5` (apenas para rollover de envelopes): `categories.allow_rollover INTEGER NOT NULL DEFAULT 0`, `category_rollovers (category_id, month, carried_amount, PRIMARY KEY(category_id, month))`.
  - Demais gráficos usam consultas agregadas puras em `services/analytics.py` e templates SVG em `templates/analytics/`.
- **Complexidade / Impacto:** `G` / `Alto`.
- **Riscos e como evitar poluir:** Nenhuma dessas visualizações entra na página mensal principal, preservando o tempo de carga e a clareza imediata do Canvas.

---

### Domínio D: Usabilidade, Visual, Offline e Engenharia

#### D1. Central de Notificações e Alertas Locais Inteligentes
- **Problema real que resolve:** Contas vencendo em 2 dias, faturas fechando amanhã ou categorias que bateram 90% da meta só são descobertas quando o usuário procura ativamente.
- **Como funciona na visão do usuário:**
  - Ícone discreto de sininho na topbar (desktop e mobile) com contador numérico apenas quando houver alertas ativos.
  - Abre popover/gaveta limpa agrupando: **Urgentes** (vencidos / vencem em <= 3 dias), **Atenção** (fatura fechando, meta >= 85%, anomalia de valor, conta paga sem `paid_by`, garantia vencendo) e **Conquistas** (objetivo atingido, item da Geladeira liberado).
  - Cada item traz ação direta 1-clique (`Marcar pago`, `Abrir lançamento`, `Silenciar`).
- **Banco, rotas e serviços:**
  - Reutiliza `dismissed_alerts` (`A2`). Serviço `services/alerts.py` agrega alertas sob demanda (sem daemon ou polling em loop).
  - Rota `GET /modal/alerts` ou gaveta `#alerts-drawer`.
- **Complexidade / Impacto:** `P` / `Alto`.
- **Riscos e como evitar poluir:** Nunca usar pop-ups automáticos nem badge vermelho berrante para tudo; distinguir visualmente alerta financeiro real de dica informativa.

#### D2. Desfazer / Refazer (`Ctrl+Z` + Toast Undo Real no Servidor)
- **Problema real que resolve:** Clicar sem querer em "Excluir tudo", desmarcar um objetivo guardado ou sobrescrever um valor mensal hoje não tem retorno rápido sem restaurar um backup inteiro.
- **Como funciona na visão do usuário:**
  - Após qualquer mutação destrutiva ou rápida (excluir lançamento/nota/objetivo, pular mês, marcar pago, alterar valor), surge um toast calmo no canto inferior: `"Gasto 'Academia' excluído · Desfazer (Ctrl+Z)"`.
  - Clicar em **Desfazer** ou apertar `Ctrl+Z` (fora de inputs) reverte a operação exatamente no SQLite e atualiza a tela.
- **Banco, rotas e serviços:**
  - Migração `v3`: `undo_history (id INTEGER PRIMARY KEY AUTOINCREMENT, action_label TEXT, inverse_payload_json TEXT, created_at TEXT, is_undone INTEGER DEFAULT 0)` (mantendo os últimos 30 eventos, limpa automaticamente os mais antigos).
  - Novo serviço `services/undo.py` + rota `POST /undo/{undo_id}` e `POST /undo/latest` + header `HX-Trigger: {"showToast": {...}}` tratado em `static/app.js`.
- **Complexidade / Impacto:** `M` / `Alto`.
- **Riscos e como evitar poluir:** Garantir que o undo de exclusão restaure também `entry_months` e `entry_tags` associados dentro da mesma transação (salvando o snapshot completo da linha + filhos no `inverse_payload_json`).

#### D3. Swaps HTMX Granulares (`hx-swap-oob`) + Consultas Agregadas de Baixa Latência
- **Problema real que resolve:** Hoje clicar num checkbox de "Pago" re-renderiza 1.338 linhas de HTML de `#workspace` e roda 15+ queries SQLite (incluindo 6 meses de histórico!). Além de mais lento com anos de uso, zera filtros e rascunhos não salvos.
- **Como funciona na visão do usuário:**
  - Invisível na aparência, dramático na sensação: marcar pago, trocar `paid_by`, salvar aporte de objetivo ou clicar em um dia do calendário responde instantaneamente, sem perder posição de scroll, sem fechar editores inline do Alpine e sem apagar rascunhos do Caderno!
- **Banco, rotas e serviços:**
  - Sem mudança de schema.
  - Dividir `workspace.html` em parciais bem delimitados (`#canvas-section`, `#pocket-section`, `#goals-section`, `#history-panel`, `#day-panel`) e responder ações pontuais com o bloco alterado + fragmentos `hx-swap-oob="true"` (ex.: Hub + Bolso + Card afetado).
  - Otimizar `build_history_series` para 3 queries agregadas no intervalo total em vez de `2 * N` queries.
  - Corrigir `GET /calendar-day` para não chamar `build_workspace_context`.
- **Complexidade / Impacto:** `M` / `Alto`.
- **Riscos e como evitar poluir:** Cuidar para que `drawCanvasFlows` em `static/app.js` seja chamado também após swaps parciais de `#canvas-section` e que o estado do Hub (`animateHubTotal`) continue sincronizado.

#### D4. PWA Offline Completo com Service Worker Seguro + Ícones Reais
- **Problema real que resolve:** Já existe `manifest.webmanifest` e assets vendorizados, mas ainda faltam ícones PNG (`192px`/`512px`/`maskable`) para instalação limpa no Windows/mobile e um Service Worker seguro para cachear o shell estático e mostrar página amigável se o servidor Python local estiver desligado.
- **Como funciona na visão do usuário:**
  - Permite instalar o **Nossas Finanças** como aplicativo de janela própria no Edge/Chrome ("App de desktop local").
  - Se o usuário abrir o atalho antes de iniciar o `uvicorn`, o Service Worker exibe uma folha bonita no tema Caderninho explicando com 1 comando como ligar o servidor local (em vez da tela cinza de erro do navegador).
- **Banco, rotas e serviços:**
  - Gerar ícones PNG via script Python `Pillow` em `static/icons/` e referenciar no `manifest.webmanifest` com `?v=`.
  - Rota `GET /sw.js` em `routers/pages.py` servindo `static/sw.js` com `Cache-Control: no-cache`. O SW aplica `Cache-First` **apenas** em `/static/*?v=...` e `Network-Only` com fallback visual amigável nas rotas HTML/POST (nunca cacheando dados financeiros mutáveis).
- **Complexidade / Impacto:** `P` / `Médio`.
- **Riscos e como evitar poluir:** Nunca cachear respostas de API/HTML com dados financeiros no Service Worker para evitar mostrar saldo velho após uma mutação.

#### D5. Segurança Local: Bloqueio por PIN Opcional, Backup Criptografado e Auto-Backup Programado
- **Problema real que resolve:** Se o notebook for compartilhado em casa ou usado no trabalho, qualquer pessoa que abrir `http://127.0.0.1:8000` vê toda a vida financeira do casal. E guardar um `.json` em texto puro na nuvem expõe valores privados.
- **Como funciona na visão do usuário:**
  - **Bloqueio por PIN / Senha local (opcional):** ativa nas configurações com tempo de bloqueio automático (ex.: 15 min) + botão rápido `Trancar agora`. Exibe tela acolhedora de "Caderninho fechado com fita" pedindo o PIN.
  - **Backup Criptografado (`.nfbackup`):** opção no modal de Backup para baixar e restaurar com senha do casal (criptografia autenticada AES-GCM/Fernet via `cryptography` ou PBKDF2-HMAC-SHA256 + stream autenticado).
  - **Auto-backup silencioso na abertura:** 1 snapshot automático por dia na primeira requisição do dia + verificação rápida `PRAGMA quick_check` reportada em `/health` e no modal de Backup.
- **Banco, rotas e serviços:**
  - Migração `v4`: colunas em `settings`: `pin_hash TEXT`, `pin_salt TEXT`, `pin_timeout_min INTEGER DEFAULT 0`, `last_auto_backup_date TEXT`.
  - Sessão assinada em memória/cookie `HttpOnly; SameSite=Strict` validada em `core/security.py`.
  - Rotas: `GET /lock`, `POST /unlock`, `POST /lock`, `POST /settings/pin`, `POST /backup/export-encrypted`.
- **Complexidade / Impacto:** `M` / `Médio`.
- **Riscos e como evitar poluir:** PIN começa **desligado** por padrão (zero fricção para quem usa em PC pessoal); incluir instrução clara de recuperação via CLI local (caso o casal esqueça o PIN, pode resetar localmente via script Python no próprio computador, sem nunca perder dados).

#### D6. Refinamentos do Design System: Densidade, Tema Noturno "Luz de Abajur", Impressão e Mobile Completo
- **Problema real que resolve:** Casais com 40+ lançamentos no mês sentem a tela comprida; uso noturno pede menos brilho sem trair o tema de caderninho; e no mobile hoje faltam Busca Global, Privacidade e Histórico.
- **Como funciona na visão do usuário:**
  - **Mobile completo:** barra superior compacta no celular ganha ícones de **Busca**, **Privacidade** e **Alertas** (alvos `>= 44px`), e a barra inferior ou menu rápido dá acesso direto ao **Histórico** e às novas folhas.
  - **Densidade (`Confortável` / `Compacta`):** reduz paddings de `.node-row`, `.cat-summary` e `.cal-cell` via classe `body.density-compact` salva em `localStorage`.
  - **Tema Noturno Quente Opcional ("Caderno à Luz de Abajur"):** paleta cuidadosamente calibrada em ameixa-cacau quente (`--bg-canvas: #1d1417`, `--surface: #281c20`, `--ink: #f7ece9`, `--green: #58b88f`, `--rose: #e8779e`, `--red: #eb6a7a`), mantendo contraste WCAG AA `>= 4.5:1` em todos os pares e deixando o papel creme-rosa como padrão diurno.
  - **`@media print`:** formatação limpa para imprimir qualquer página diretamente.
  - **Teclado ARIA completo:** setas no calendário (`role="grid"`), `:focus-within` no seletor de mês e atalho `t` para voltar ao mês atual (`Hoje`).
- **Banco, rotas e serviços:**
  - Preferências puramente visuais (densidade e tema) salvas em `localStorage` (com aplicação imediata no `<head>` antes da pintura para evitar flash branco).
  - Ajustes em `static/app.css`, `static/app.js`, `templates/base.html` e `templates/partials/workspace.html`.
- **Complexidade / Impacto:** `P` / `Médio`.
- **Riscos e como evitar poluir:** Validar rigorosamente todo par de cor do tema noturno com script de luminância WCAG (como feito em `DESIGN.md`) antes de publicar.

#### D7. Normalização Estrutural (`category_id` FK), Precisão Monetária e Suíte de Testes de Guerra
- **Problema real que resolve:** Vínculo textual de `entries.category` gera risco de divergência de caixa e obriga `UPDATE` em massa ao renomear. E 12 testes são uma boa base, mas insuficientes quando entrarem importadores, cartões, contas e patrimônio.
- **Como funciona na visão do usuário:**
  - Benefício silencioso: renomeios instantâneos, busca sem acento funcionando perfeitamente (`"saude"` acha `"Saúde"`), zero corrupção em edições rápidas simultâneas e garantia de velocidade mesmo após 5 anos de uso.
- **Banco, rotas e serviços:**
  - Migração `v3`:
    - Coluna `entries.category_id INTEGER REFERENCES categories(id) ON DELETE RESTRICT` (preenchida na migração para despesas e mantida sincronizada com `entries.category` para compatibilidade).
    - Colunas normalizadas `search_norm` (ASCII sem acentos, geradas via `slugify_ascii`/normalização NFKD) ou função Python `conn.create_function("norm_text", 1, ...)` registrada em `get_conn()` para busca acento-insensível instantânea em SQLite!
    - Índices compostos para consultas multi-mês (`idx_entries_recurring_range (is_recurring, start_month, end_month)`).
  - **Decisão honesta sobre centavos inteiros vs `REAL`:** manter as colunas existentes em `REAL` arredondado a 2 casas + aritmética 100% `Decimal(..., ROUND_HALF_UP)` em Python (corrigindo `_split_amount_decimal`) evita risco desnecessário de migrar e quebrar backups antigos; novas tabelas financeiras críticas (como amortizações) podem usar `INTEGER` em centavos ou `TEXT` decimal se precisarem de > 2 casas em taxas de juros.
  - **Testes em `tests/` modularizados:** `test_formatting_fuzz.py`, `test_finance_rules.py`, `test_migrations.py`, `test_security_backup.py`, `test_concurrency.py` e `test_performance_5k.py` (benchmark 5 anos / 5.000 lançamentos + validação de tempo `< 50ms`).
- **Complexidade / Impacto:** `M` / `Alto`.
- **Riscos e como evitar poluir:** Garantir que backups JSON da `v2` continuem restaurando perfeitamente na `v3+` rodando um normalizador de schema na restauração.

---

## 3. Top 10 "Features Matadoras" (Maior Impacto por Esforço)

Seleção das 10 evoluções que mais transformam o **Nossas Finanças** de um ótimo planejador mensal em uma referência mundial de finanças de casal, ordenadas pelo melhor equilíbrio entre valor percebido e esforço técnico:

| # | Feature | Esforço | Por que muda o jogo |
|---|---|---|---|
| **1** | **Correção do Lote de Auditoria + Swaps HTMX Granulares (`D3` + Sec. 1)** | `M` | Elimina todos os bugs sutis (CSRF porta, `"0.500"`, `paid_by` órfão, busca sem acento, mobile sem busca/privacidade, `calendar-day` lento) e deixa o app instantâneo preservando filtros e rascunhos. |
| **2** | **Importador `OFX` / `CSV` BR + Regras Aprendidas (`B1`)** | `G` | Remove o maior atrito de qualquer app local (digitação manual). Importar a fatura ou extrato em 30 segundos com categorização automática e detecção de parcelas `i/N` multiplica a retenção do casal. |
| **3** | **Gestão Real de Cartões de Crédito (`B2`)** | `G` | No Brasil, o cartão é o centro do orçamento. Saber a fatura exata pela data da compra (fechamento vs vencimento), limite comprometido por parcelas futuras e antecipar parcelas evita o efeito bola de neve. |
| **4** | **Acerto Acumulado + Divisão por Lançamento + `paid_by` 1-Clique (`B7`)** | `M` | Resolve o maior foco de confusão entre casais: quem pagou cada conta, exceções de rateio (viagem 50/50 vs casa 60/40) e Pix de acerto que carrega o saldo se não foi pago no mês passado. |
| **5** | **Ritual de Fechamento do Mês + Selo Mensal (`C1`)** | `M` | Dá começo, meio e fim ao ciclo financeiro. Transforma o app em um hábito mensal de 10 minutos que o casal faz junto, com snapshot confiável do passado. |
| **6** | **Projeção de Fluxo de Caixa Diário 30/90/180/365d (`A1`)** | `M` | Tira o casal do "espelho retrovisor" e dá visibilidade do futuro: alerta o dia exato de possível aperto no mês e mostra o alívio financeiro quando parcelas grandes terminam. |
| **7** | **Laboratório "E se?" em Sandbox (`A4`)** | `M` | Ajuda nas decisões reais antes de passar o cartão: testar uma compra em 10x, uma mudança de salário ou um corte do Caderno em segundos, sem poluir os dados oficiais. |
| **8** | **Eventos Anuais e Provisões Mensais / Sinking Funds (`B3`)** | `M` | Acaba com o susto cíclico de IPVA, IPTU, seguro e Natal, transformando picos anuais em reservas mensais calmas e dando destino inteligente ao 13º e férias. |
| **9** | **Detector de Anomalias + Central de Alertas Locais (`A2` + `D1`)** | `M` | Faz o caderno "cuidar" do casal de forma proativa e 100% offline: avisa vencimentos, metas em 85%, contas que subiram demais e assinaturas esquecidas sem precisar de nuvem. |
| **10** | **Desfazer (`Ctrl+Z` + Toast Undo) + Entrada Rápida Natural (`D2` + Ideia 10)** | `M` | Eleva a ergonomia ao nível Big Tech: lançar um gasto em 3 segundos digitando `"mercado 185 nubank casal"` e ter rede de segurança imediata contra cliques errados. |

*(Menção honrosa de altíssimo valor emocional com esforço `P`: **Geladeira de 30 Dias (`C4`)** e **Termômetro de Reserva de Emergência (`A3`)**, que podem entrar muito cedo sem peso estrutural.)*

---

## 4. Roadmap Sugerido (`M8` em Diante) e Arquitetura de Preservação da Leveza

### 4.1 Como Crescer 5x Sem Poluir a Página Única

O maior perigo de evoluir o **Nossas Finanças** é transformar a página única (`workspace.html`, hoje com 1.338 linhas e 6 seções) em uma parede infinita cheia de gráficos e formulários. A solução arquitetural recomendada é adotar **Marcadores de Página do Caderno** (4 folhas leves compartilhando a mesma topbar fixa, o mesmo papel pontilhado e navegação HTMX suave):

| Superfície | O que fica lá | Por que fica lá |
|---|---|---|
| **Folha 1: Mês (`/`, página principal)** | Canvas de Fluxo (3 colunas + Bézier), Conta no Bolso + Acerto Rápido, Objetivos do Mês, Caderno (Cortes & Geladeira) e Calendário Mensal. *(Opcionalmente `#categorias` pode virar gaveta ou aba secundária de organização.)* | Responde em 5 segundos à pergunta central do produto: *"como está este mês e quanto sobra para cada um?"* |
| **Folha 2: Cartões & Fluxo (`/fluxo`)** | Gestão completa de Cartões (ciclo, limite, faturas, antecipação), Projeção de Caixa 30/90/180/365d e Eventos Sazonais / Provisões Anuais. | Visão tática de curto/médio prazo sem sobrecarregar o Canvas mensal. |
| **Folha 3: Patrimônio (`/patrimonio`)** | Contas/Carteiras e Saldos Reais, Transferências Internas, Dívidas/Financiamentos (Price/SAC) e Carteira de Investimentos + Patrimônio Líquido. | Atualizado 1x por mês ou quinzena; não precisa disputar atenção com o dia a dia. |
| **Folha 4: Análises & Memórias (`/analises`)** | Evolução 6/12m + Categorias, Sankey Anual, Heatmap 365d, Comparador de 2 Meses, Inflação Pessoal, Saúde Financeira, Diário/Marcos e Retrospectiva Anual. | Leitura estratégica e celebrativa para o casal revisar junto. |
| **Modais e Gavetas (`<dialog>` / slide-over)** | `+ Lançar` (com Quick Add e Modelos), Importar Extrato, Simulador "E se?", Ritual de Fechamento do Mês, Central de Alertas, Busca Global Universal, Metas %, Backup/PIN, Configurações. | Fluxos focados de começo-meio-fim que devolvem o usuário ao ponto exato onde estava. |

### 4.2 Dependências entre Milestones

```mermaid
flowchart TD
    M8["M8: Polimento Pós-ca053e6, Swaps OOB e Fundação v3"] --> M9["M9: Casal Avançado, Fechamento, Geladeira e Undo"]
    M8 --> M10["M10: Cartões Reais, Sazonais e Fluxo 365d (v4)"]
    M10 --> M11["M11: Importador OFX/CSV/PDF + Regras Locais"]
    M9 --> M12["M12: Inteligência Local, Simulador 'E se?' e Alertas"]
    M10 --> M12
    M9 --> M13["M13: Patrimônio, Contas, Dívidas e Investimentos (v5)"]
    M12 --> M14["M14: Análises SVG, Memórias, Retrospectiva e Relatórios"]
    M13 --> M14
    M8 --> M15["M15: Segurança Local (PIN/Cripto), PWA SW, Tema Noturno e Escala"]
```

### 4.3 Detalhamento dos Milestones (`M8` a `M15`)

- **M8: Polimento Pós-`ca053e6`, Performance e Fundação Estrutural (`PRAGMA user_version = 3`):**
  - Corrige todos os 28 itens da Auditoria (CSRF porta, `"0.500"`, `ROUND_HALF_UP`, `db.DB_PATH`, `executescript`, URI backup, busca sem acentos em todas as entidades, `money-mask` completo, mobile com Busca/Privacidade/Histórico, preservação de filtros e rascunhos, `day_panel.html` usando macro, `CONVENTIONS.md`/`DESIGN.md` atualizados).
  - Implementa `GET /calendar-day` enxuto, consultas agregadas em `build_history_series`, swaps HTMX granulares (`hx-swap-oob`) e `entries.category_id` FK.
  - Expande `tests/` para 35+ testes (incluindo fuzzing, concorrência e benchmark de 5.000 lançamentos).

- **M9: Experiência de Casal 2.0, Ritual de Fechamento e Rede de Segurança (`v3`):**
  - `paid_by` em 1 clique na linha, divisão customizada por lançamento (`split_override_p1_pct`), política de renda conjunta e **Acerto Acumulado** (`settlements`).
  - **Ritual de Fechamento do Mês** (`month_closures`) com carimbo de cereja selada.
  - **Geladeira de 30 Dias** no Caderno, **Desfazer (`Ctrl+Z` + Toast Undo)**, **Entrada Rápida (`q`)** e **Modelos Rápidos** de lançamento.

- **M10: Cartões Reais, Sazonais e Projeção de Caixa 365 Dias (`PRAGMA user_version = 4`):**
  - Introduz os **Marcadores de Página** no topo (liberando a Folha **Cartões & Fluxo**).
  - Entidade `credit_cards` (fechamento/vencimento/limite/antecipação/faturas) migrada de `card_name`.
  - **Eventos Anuais / Provisões (`seasonal_events`)** e **Projeção de Fluxo de Caixa Diário (30/90/180/365d)**.
  - **Tags (`#etiquetas`)** e **Ações em Lote** (marcar pagos, reajustar recorrências por `%`/`R$`, duplicar variáveis).

- **M11: Importação Inteligente Local (`OFX` / `CSV` BR / `PDF`) e Motor de Regras (`v4`):**
  - Parsers 100% Python offline com perfis bancários brasileiros, deduplicação por `import_hash`, detecção automática de parcelas no texto, motor de regras aprendidas (`import_rules`) e fila de conciliação em lote com desfazer por `batch_id`.

- **M12: Inteligência Financeira Local, Central de Alertas e Simulador "E se?" (`v4`):**
  - **Central de Alertas Locais** (sininho com vencimentos, faturas, metas >= 85%, anomalias e garantias).
  - **Detector de Anomalias / Assinaturas Esquecidas / Duplicidades**.
  - **Termômetro de Reserva de Emergência**, **Índice de Saúde do Casal**, **Recomendações Caderno -> Objetivos** e **Laboratório "E se?"** em sandbox.

- **M13: Patrimônio Líquido, Contas, Dívidas e Investimentos (`PRAGMA user_version = 5`):**
  - Abre a Folha **Patrimônio**: contas/carteiras com conciliação de saldo real e **transferências internas** (sem inflar gastos/rendas), **dívidas Price/SAC** com simulador de amortização, **carteira de investimentos simples** com rebalanceamento e gráfico de Patrimônio Líquido.
  - **Anexos e Comprovantes Locais** (`entry_attachments` + alerta de garantia) e **Envelopes com Rollover** opcional.

- **M14: Análises Avançadas, Memórias e Relatórios Editoriais (`v5`):**
  - Abre a Folha **Análises & Memórias**: **Sankey Anual**, **Heatmap 365 dias**, **Evolução por Categoria (12m)**, **Comparador de 2 Meses**, **Inflação Pessoal do Casal**.
  - **Linha do Tempo do Casal**, **Retrospectiva Anual ("Wrapped Local")**, **Relatório Mensal/Anual Standalone HTML + Print/PDF**.

- **M15: Blindagem Local, PWA Completo e Polimento Editorial (`v5`):**
  - **PIN local opcional**, **Backup Criptografado (`.nfbackup`)**, auto-backup diário silencioso + `quick_check`.
  - **Service Worker seguro** + ícones PNG reais, **Densidade Compacta**, **Tema Noturno "Luz de Abajur"** validado em WCAG AA e navegação ARIA completa por teclado.

---

## 5. Ideias Ousadas / Fora da Caixa (10 Conceitos Únicos para o Caderninho de Cerejas)

Ideias criativas desenhadas especificamente para um app local de finanças de casal com alma de caderno artesanal, todas 100% viáveis em Python + SVG + SQLite offline:

1. **Modo "Encontro Mensal do Café" (Date Night Financeiro de 15 Minutos):**
   - Uma tela de leitura calma e afetiva em modo apresentação para o casal sentar lado a lado com café ou vinho no fim do mês. Em vez de tabelas, passa por **5 cartões ilustrados com cerejas**: (1) *"O grande retrato do mês"*, (2) *"Nossa maior conquista"*, (3) *"Onde o calo apertou"*, (4) *"Pix de acerto + 1 objetivo para acelerar"* e (5) *"Nosso combinado e 1 pequeno prazer aprovado sem culpa para o mês que vem"*. Transforma o momento mais evitado dos casais em um ritual gostoso.

2. **Tradutor de Preço em "Horas de Vida do Casal":**
   - Com o casal informando opcionalmente suas horas trabalhadas por semana nas configurações, o app calcula o valor líquido da hora combinada e exibe discretamente no Caderno de Cortes, na Geladeira de 30 Dias e no Simulador: *"Esta compra de R$ 640 equivale a 14h30 de trabalho de vocês dois"*. Muda a perspectiva de consumo instantaneamente sem ser chato nem restritivo.

3. **Pomar de Cerejeiras Vivo (SVG Generativo das Conquistas):**
   - Cada objetivo do casal nasce como um broto botânico em SVG paramétrico (calculado em Python a partir do `%` concluído): `0-24%` broto matcha, `25-49%` folhas novas, `50-74%` flores de cerejeira rosa, `75-99%` cerejas formando e `100%` galho carregado de cerejas maduras! Ao longo dos anos, objetivos concluídos não somem: passam a compor o **"Pomar do Casal"** na folha de Memórias, com data e foto/nota de cada sonho realizado.

4. **Regra da "Mesada Sem Culpa" (Guilt-Free Fun Money):**
   - Muito dinheiro gasto em casal gera atrito não pelo valor, mas pela sensação de vigilância. O app calcula automaticamente uma fatia combinada da sobra livre (ex.: 10% ou valor fixo igual para cada um) chamada **"Bolso Livre Sem Explicação"**, exibida nos recibos passo a passo como um envelope separado que cada parceiro gasta como quiser, sem precisar justificar nem categorizar em detalhes.

5. **Simulador de "Mudanças de Fase da Vida" (Pacotes de Decisão de Casal):**
   - Além de simular uma compra parcelada, traz moldes editáveis para decisões grandes de casal: **"Morar juntos"**, **"Adotar um pet"**, **"Ter um carro"**, **"Mudar de apartamento"**, **"Tirar sabático / estudar"** ou **"Ter um filho"**. Ao escolher um molde, o app gera um rascunho de novas linhas típicas (custos mensais + provisões anuais) editáveis e mostra um **Canvas "Antes vs Depois"** lado a lado para o casal decidir com os pés no chão.

6. **Detector de "Efeito Cafezinho Composto" (Pequenos Vazamentos):**
   - Um filtro inteligente local que agrupa gastos frequentes de valor baixo (configurável, ex.: `< R$ 50` em categorias não essenciais ou tags) e traduz o impacto acumulado anual e em metas: *"19 lançamentos pequenos em 'Delivery e Lanches' somaram R$ 532 neste mês = R$ 6.384/ano = paga 80% da sua Reserva!"*. Mostra o padrão sem apontar o dedo para uma compra isolada.

7. **Mini-Caderno Destacável de Viagem ou Projeto ("Encarte Especial"):**
   - Um encarte autocontido dentro do app para grandes eventos temporários (viagem internacional, casamento, reforma da cozinha). Tem orçamento próprio, gastos vinculados por `#tag` ou diretos no encarte, **conversor offline de moeda** (cotação manual USD/EUR/ARS -> BRL + IOF opcional), regra de divisão exclusiva da viagem e botão de **Acerto Final da Viagem** independente das contas da casa!

8. **Check-in de Paz Financeira (Termômetro Emocional do Casal):**
   - Planilhas medem dinheiro, mas não medem paz. No Ritual de Fechamento, cada parceiro marca em 1 clique como sentiu o mês (`Leve`, `No controle`, `Apertado`, `Cansativo`) e escolhe 1 prioridade para o próximo mês (`Poupar mais`, `Quitar cartão`, `Mais lazer`, `Organizar contas`). Na folha **Análises & Memórias**, a linha emocional aparece ao lado da taxa de poupança, revelando quando um corte radical economizou R$ 500 mas deixou os dois exaustos!

9. **Desafio Colaborativo de "Dias Verdes" (No-Spend Streak) e Cofrinho Progressivo:**
   - Integração suave no calendário: dias do mês sem nenhum gasto variável/supérfluo ganham uma folhinha matcha discreta, construindo sequências ("6 dias verdes no mês!"). Como complemento opcional, um **Cofrinho 52 Semanas** (ou modo invertido para começar mais forte no 13º) gera metas semanais leves cujo valor vai direto para um objetivo escolhido pelo casal.

10. **Barra Mágica de Lançamento Rápido em Linguagem Natural 100% Local (`Quick Add`, atalho `q`):**
    - Sem nenhuma IA na nuvem! Um parser determinístico em Python (regex + vocabulário dinâmico das categorias, nomes dos parceiros e cartões do próprio `financas.db`) permite abrir um campo de 1 linha (`q`) e digitar:
      - `"mercado 245,80 nubank casal dia 14"`
      - `"geladeira 300 10x itau moradia"`
      - `"freela +1200 p1 hoje"`
    - Enquanto digita (com HTMX debounced em 150ms ou parser local espelhado), o app mostra os chips interpretados (`Gasto`, `Mercado`, `R$ 245,80`, `Cartão Nubank`, `Casal`, `Dia 14`) prontos para confirmar com `Enter` ou abrir no modal completo para ajustar detalhes. Lança qualquer despesa em menos de 4 segundos!
