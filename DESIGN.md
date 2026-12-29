# DESIGN.md: Nossas Finanças

Sistema de design completo do aplicativo **Nossas Finanças**, construído sob a direção **Caderninho de Cerejas** (combinação dos pedidos explícitos do usuário: clima fofinho de casal, cores rosa/vermelho/verde, tema de cerejas, tipografia manuscrita de caderno e planejamento claro em página única).

---

## 1. Design Read e Dials (`antislop`)

> Reading this as: **Operate-mode single-page visual planning canvas, categories manager, goals workbench, scratchpad notebook, and monthly cashflow calendar** for a **young couple**, in a **warm cherry-and-matcha dotted notebook language**, dial **ENERGY 2 / RHYTHM 2 / MOTION 2**.

| Dial | Valor | Significado prático neste app |
|---|---|---|
| **ENERGY** | `2` (Balanced) | Acolhedor e afetivo (papel creme-rosa, cerejas, `Kalam`), mas calmo e confiável para decisões reais de dinheiro. |
| **RHYTHM** | `2` (Consistent with breaks) | Alterna o fluxo visual de 3 colunas com os dois recibos amplos de bolso, grade de macrocategorias, cards de objetivos, caderno pautado e calendário semanal. |
| **MOTION** | `2` (Purposeful choreography) | Entrada escalonada na carga, desenho das curvas SVG, reveals leves via ScrollTrigger, contagem animada no total e balanço das cerejas no hover. Ações rotineiras permanecem secas e rápidas. |

## 2. Delight Thesis (`impeccable`)
Abrir o **Nossas Finanças** deve dar a sensação de abrir a primeira página de um caderninho pontilhado de cerejas em uma mesa iluminada: carinhoso e pessoal, mas nítido, leve e confiável na hora de fazer contas de verdade.

## 3. Paleta de Cores e Tokens Semânticos (`R-01`, `R-21`, `R-29`)

O tema é **claro fixo** por decisão explícita de identidade: um caderno de papel creme-rosa para uso diurno favorece a leitura simultânea de verde, rosa e vermelho sem o aspecto agressivo de cores neon em fundo escuro.

### 3.1 Superfícies e Neutros
| Token CSS | Hex | Função |
|---|---|---|
| `--bg-canvas` | `#faf0ec` | Fundo base em papel creme-rosa |
| `--surface` | `#fffcfb` | Cartões e folhas elevadas (branco quente sólido, sem blur) |
| `--surface-soft` | `#f8ecea` | Cabeçalhos secundários, formulários de criação e hover suave |
| `--surface-tint` | `#f4e2e2` | Trilhas de barras de progresso |
| `--border` | `#e3c8c5` | Bordas de repouso e divisórias |
| `--border-strong` | `#9e6b68` | Bordas de inputs e contornos interativos |
| `--ink` | `#2a191c` | Texto principal (espresso-ameixa escuro) |
| `--ink-muted` | `#63464b` | Texto secundário, legendas e metadados |

### 3.2 Cores Semânticas (3 cores pedidas pelo usuário)
| Papel | Token principal | Hover / Dark | Tint (fundo suave) | Borda | Stroke SVG | Significado no app |
|---|---|---|---|---|---|---|
| **Rosa (Peônia)** | `--rose: #b5305e` | `#97234b` / `#9e2650` | `#fbeaf0` | `#e5b5c6` | `#d45b84` | Identidade do casal, ação primária (`+ Lançar`), foco, seleção, objetivos e parceiro 2 |
| **Verde (Matcha)** | `--green: #1b664a` | `#14503a` / `#15543c` | `#e7f4ee` | `#a7d3bf` | `#2b8a65` | Entradas/rendas, galhos das cerejas, meta dentro do limite, saldo livre e parceiro 1 |
| **Vermelho (Cereja)** | `--red: #ae2335` | `#8e1b2a` / `#921b2b` | `#fcebed` | `#e6b3b9` | `#ce4254` | Gastos/saídas, déficit, alerta de orçamento acima do teto, itens "Cortar" e cerejas |

Proibido no tema: violeta/lavanda, gradientes arco-íris, halos/glows e glassmorphism (`R-10`, `R-13`).

### 3.3 Verificação de Contraste WCAG 2.x (`R-25`)
Todos os pares foram calculados pela fórmula de luminância relativa WCAG 2.x:

| Par (texto / fundo) | Ratio | Veredito |
|---|---|---|
| `--ink` (`#2a191c`) sobre `--surface` (`#fffcfb`) | `16,40:1` | PASS AA/AAA |
| `--ink` (`#2a191c`) sobre `--bg-canvas` (`#faf0ec`) | `14,94:1` | PASS AA/AAA |
| `--ink` (`#2a191c`) sobre pico aquarela blush (`#f8dae1`) | `12,84:1` | PASS AA/AAA |
| `--ink` (`#2a191c`) sobre pico aquarela sage (`#e3ede3`) | `13,94:1` | PASS AA/AAA |
| `--ink-muted` (`#63464b`) sobre `--surface` (`#fffcfb`) | `8,20:1` | PASS AA/AAA |
| `--ink-muted` (`#63464b`) sobre pico blush (`#f8dae1`) | `6,42:1` | PASS AA |
| `#ffffff` sobre `--rose` (`#b5305e`) | `5,92:1` | PASS AA |
| `#ffffff` sobre `--green` (`#1b664a`) | `6,89:1` | PASS AA |
| `#ffffff` sobre `--red` (`#ae2335`) | `6,79:1` | PASS AA |
| `--rose` (`#b5305e`) sobre `--bg-canvas` (`#faf0ec`) | `5,28:1` | PASS AA |
| `--rose` (`#b5305e`) sobre pico blush (`#f8dae1`) | `4,54:1` | PASS AA |
| `--green-dark` (`#15543c`) sobre `--green-tint` (`#e7f4ee`) | `7,85:1` | PASS AA |
| `--red-dark` (`#921b2b`) sobre `--red-tint` (`#fcebed`) | `7,56:1` | PASS AA |
| `--green-flow` / `--red-flow` / `--rose-flow` sobre branco | `4,26` / `4,63` / `3,73:1` | PASS não-texto (`>=3:1`) |
| Focus ring (`#b5305e`) sobre `--bg-canvas` | `5,54:1` | PASS não-texto (`>=3:1`) |

## 4. Atmosfera de Fundo e Identidade de Cerejas (`R-04`, `R-07`, `R-22`)
A camada de fundo foi desenhada com **custo zero de JavaScript/GPU** em `static/app.css` e `templates/base.html`:
- **Papel pontilhado (bullet journal):** `radial-gradient(rgba(174, 35, 53, 0.115) 1.05px, transparent 1.15px)` em `26px x 26px`, justificado diretamente pela referência de caderninho enviada pelo usuário (`R-07`).
- **Lavagens botânicas em aquarela:** gradientes radiais muito suaves em rosa blush e verde matcha nos cantos, preservando contraste `AA` mesmo nos picos.
- **Linha de margem de caderno:** dupla linha vertical sutil (`body::before`) visível apenas acima de `1120px`.
- **Galhos botânicos de cereja (`.paper-art`):** dois vetores SVG planos leves nos cantos superior direito e inferior esquerdo (`pointer-events: none`, `aria-hidden="true"`, opacidade `0.30` desktop / `0.18` mobile).
- **Motivo repetido (`.cherry-sway`):** par autoral de cerejas em SVG inline (`#ae2335` + `#b5305e` + caule `#1b664a` + folha `#2b8a65`) usado como marca no header, favicon, selo no Resumo do casal, título/estado vazio de Objetivos e cabeçalho do modal de metas.

## 5. Tipografia (`R-06`)
| Família | Token | Uso | Motivo |
|---|---|---|---|
| **Kalam** (`400`, `700`) | `--font-display` | Wordmark, mês, títulos de seção, títulos de macrocategorias, nomes de metas, cabeçalhos de `<dialog>`, rótulo do bloco de rascunho e a frase `a gente organiza juntinho, um mês de cada vez` | Evoca escrita à caneta em caderno de casal (diretamente baseada na referência visual do usuário). |
| **DM Sans** (`400` a `700`) | `--font-sans` | Todo valor monetário, percentual, total do hub, labels, botões, inputs, tabelas, calendário e textos corridos | Alta legibilidade em densidade de operação; sempre com `font-variant-numeric: tabular-nums` (`.tabular`) para alinhamento numérico impecável. |

Evita intencionalmente fontes padrão de template e mantém `DM Sans` nos números grandes para que a leitura financeira seja rápida e sem distorção inclinada.

## 6. Sistema de Raios, Elevação e Espaçamento (`R-11`, `R-12`)
- **Raios deliberados:**
  - `--radius-lg: 16px` apenas no **Resumo do casal** (`.hub-card`) e em `<dialog>`.
  - `--radius-md: 12px` em nós do canvas, cards de macrocategoria, objetivos, recibos de bolso, caderno e calendário.
  - `--radius-sm: 8px` em botões, inputs, callouts e chips de alerta.
  - `--radius-pill: 999px` apenas no seletor de casal, barra de status, filtros, indicador de hoje e trilhas de progresso.
- **Elevação contida:**
  - `--shadow-hub` destaca o único ponto focal central do Canvas.
  - `--shadow-dialog` destaca apenas modais abertos.
  - Cartões secundários usam sombra sutilíssima (`0 4px 14px -10px`) para parecer folhas sobre o papel pontilhado sem flutuar em excesso.
- **Container e ritmo:** `.page-shell` centralizado (`max-width: 1360px`), padding lateral fluido `clamp(0.875rem, 2.2vw, 1.75rem)`, seções separadas por `border-top: 1px solid var(--border)` e `scroll-margin-top: 72px` para navegação suave por âncoras.

## 7. Anatomia dos Componentes

1. **Topbar sticky (`.topbar`)**: marca de cerejas + `Nossas Finanças` + pill editável do casal (`Você e Namorada`) + seletor de mês (`< Mês Ano >` + botão `Hoje` quando fora do mês atual) + âncoras reais (`Canvas`, `Categorias`, `Objetivos`, `Caderno`, `Calendário`) + CTA único `--rose` (`+ Lançar`). Sem blur.
2. **Canvas de 3 colunas (`.canvas-stage`)**:
   - Coluna esquerda: nós de renda por pessoa (`p1` matcha, `p2` rosa, `couple` se existir), checkbox de recebido, clique abre edição, `%` da casa e botão `+ Adicionar renda`.
   - Trilhas SVG esquerda/direita (`.flow-svg-slot`): curvas cúbicas proporcionais (`2.5px` a `20px`). Tracejadas suaves (`#cdb4b2`) quando vazias.
   - Hub central (`.hub-card`): total de entradas com `data-hub-total`, barra proporcional entre parceiros, resumo `Gastos planejados` x `Para objetivos`, callout `Livre após objetivos` / `Falta no mês`, seletor rápido de regra (`Proporc.` / `50/50` / `Manual`) e atalho para a conta passo a passo.
   - Coluna direita: botão `Metas %`, faixa de orçamento planejado (quando existe), acordeões `<details class="cat-node">` por categoria (com selo da macrocategoria, marcador vertical da meta `%`, ajuste inline de `%` e lista de lançamentos), nó **Objetivos do mês** e nó **Livre após objetivos**.
3. **Cartões passo a passo (`.pocket-grid`)**: dois recibos em grade `1fr 1fr` (topo verde para `p1`, topo rosa para `p2`, borda vermelha se negativo), linhas `+`, `-`, linha tracejada de total e frase traduzida em português claro.
4. **Categorias e Macrocategorias (`.catmgr-wrap`)**: barra geral de `%` distribuídos em macros, formulários inline expansíveis (`+ Nova macrocategoria` / `+ Nova categoria`), cards de macro com edição inline/exclusão segura e área `Categorias sem macrocategoria` com `<select>` de agrupamento imediato.
5. **Objetivos (`.goals-grid`)**: barra de distribuição da sobra, cards com trilha dupla (verde = guardado, rosa translúcido = previsto neste mês), estimativa de prazo, formulário inline de aporte mensal e botão `Marcar guardado`.
6. **Caderno livre (`.notes-layout`)**: folha de checklist (`Cortar` em vermelho, `Revisar` em rosa, `Ideia` em verde) com faixa de economia potencial (sem alterar o saldo oficial) + bloco pautado em `repeating-linear-gradient` com fonte `Kalam`.
7. **Calendário mensal (`.calendar-layout`)**: chips numéricos compactos no desktop (`+R$` verde / `-R$` vermelho) que viram **bolinhas semânticas** no celular (`<640px`), painel do dia selecionado (`#day-panel`) e lista de próximos pendentes.
8. **Dialogs nativos (`<dialog class="app-dialog">`)**: foco automático no primeiro campo, fechamento por `Escape` ou clique no backdrop, erros `422` exibidos logo abaixo do campo inválido e confirmações de exclusão inline (sem `window.confirm`).

## 8. Estados Obrigatórios (`R-27`, `C-4`)
- **Vazio:** todo bloco (renda P1, renda P2, gastos, macrocategorias, categorias sem macro, objetivos, caderno, dia do calendário, pendentes e filtro sem resultado) explica por que está vazio e oferece o botão direto para agir.
- **Carregamento:** `#global-indicator` exibe ícone + texto visível `"Atualizando..."` durante requisições HTMX.
- **Erro:** banner `#global-error` para falhas de rede/HTTP + mensagens inline por campo em `422` + mensagens claras (`cat_error`, `notes_error`) dentro das seções inline.
- **Cor nunca sozinha:** todo status combina cor + texto/ícone (`cabe mais R$ ...`, `passou R$ ...`, `Sobra no mês`, `Falta no mês`, `Cortar`, `Revisar`, `Ideia`, `Recebido`/`Pago`).

## 9. Responsividade em 3 Estágios (`R-03`)
| Faixa | Layout do Canvas | Categorias / Recibos / Caderno | Calendário | Navegação |
|---|---|---|---|---|
| **Desktop (`>= 1080px`)** | 3 colunas + 2 faixas SVG Bézier vivas | 2 colunas de recibos; grids fluidos; caderno `1.45fr / 1fr` | `1.6fr / 1fr` com chips `+R$`/`-R$` | Topbar completa; linha de margem acima de `1120px` |
| **Tablet (`640px` a `1079px`)** | Hub em largura total no topo; Rendas e Destinos em 2 colunas; SVG oculto | Recibos e caderno adaptam de 2 para 1 coluna em `720px`/`900px` | Empilhado com painel lateral em 2 colunas | Topbar compacta |
| **Mobile (`< 640px`, até `320px`)** | Tudo em coluna única (`Hub -> Rendas -> Destinos`) | Tudo em 1 coluna, sem `overflow-x` | Bolinhas verde/vermelho nas células; painel do dia logo abaixo | Barra inferior fixa (`Canvas`, `Metas`, `Agenda`, `+ Lançar`) com `env(safe-area-inset-bottom)` e `padding-bottom: 74px`; alvos `>= 44px` |

## 10. Coreografia GSAP (`R-19`, dial `MOTION 2`)
Carregado localmente em `static/vendor/` (`gsap.min.js` + `ScrollTrigger.min.js`, zero CDN externa) com guarda automática: se ausente ou com `prefers-reduced-motion: reduce`, nada fica oculto nem travado.
- **Entrada inicial (uma única vez):** marca de cerejas (`back.out(1.7)`), colunas do canvas (`y: 12 -> 0`), desenho das curvas SVG (`strokeDashoffset`, `0.48s`) e varredura `scaleX: 0 -> 1` das barras.
- **ScrollTrigger (`once: true`):** revelação sutil de `#objetivos` e `#calendario` ao rolar.
- **Feedback contextual:** abertura rápida do `<dialog>` (`0.18s`), transição leve do `#day-panel` (`0.16s`), contagem numérica do total do Hub quando muda (`0.34s`) e balanço elástico das cerejas `.cherry-sway` **somente no `mouseenter`** (zero loops infinitos).
- **Ações rotineiras:** sem re-executar animações pesadas em toggles, filtros ou ajustes rápidos.

## 11. Checklist de Conformidade `antislop`
- **R-02 (Copy):** zero travessões no app e na documentação; verbos específicos (`Salvar lançamento`, `Salvar aporte`, `Anotar`, `Criar macro`, `Exportar CSV`).
- **R-04 / R-22 (Ícones/Ilustrações):** apenas SVGs inline coerentes com traço `1.75 a 2.5px` e arte autoral de cerejas; zero emojis decorativos.
- **R-17 / R-18 / R-36 / R-38 (Verdade):** zero estatísticas, depoimentos ou claims inventados; `macro_categories` inicia vazio e `financas.db` respeita os dados reais do casal.
- **R-24 / R-26 (Navegação e controles):** toda âncora e botão executa uma ação real.
- **R-32 (Teclado):** skip link, `:focus-visible` `2.5px solid var(--rose)`, ordem lógica de `Tab` e `<dialog>` com `Escape`.
- **R-33 (Fonte direta):** todo estilo escrito diretamente em `static/app.css`, zero scripts de patch.
- **R-35 (Verificação):** backend, rotas, matemática, migrações e contraste verificados por `tests/` (`50` testes executados contra `core.config.DB_PATH` temporário, incluindo `test_perf_concurrency.py`).

## 12. Extensões Nosso Caderninho (`static/vida.css`)
- **Shell de 6 folhas:** barra superior enxuta com abas em estilo divisória de caderno (`Hoje`, `Finanças`, `Compras`, `Casa`, `Planos`, `Agenda`) e barra inferior fixa no mobile (`< 640px`, alvos `>= 44px`).
- **Papel personalizável (`data-paper`):** `dots` (pontilhado creme-rosa padrão), `lined` (pautado horizontal sutil) e `plain` (papel liso).
- **4 paletas de destaque WCAG AA (`data-accent`):** `cherry` (padrão), `matcha`, `peony` e `warm`, todas validadas automaticamente em `>= 4.5:1` por `tests/test_perf_concurrency.py`.
- **Tema escuro Luminária (`html[data-theme="lamp"]`):** superfícies quentes noturnas sem preto puro e sem blur/glassmorphism, com `--red: #eb7180` (`4.96:1` sobre `--red-tint`), ícones de sol/lua sincronizados e cobertura das 4 paletas de destaque.
- **Densidade compacta (`body.density-compact`) e `@media print`:** alternância rápida no cabeçalho e impressão limpa sem barras de navegação.
- **Ícones PWA locais (`static/icons/`):** `icon-192.png`, `icon-512.png` e `icon-maskable-512.png` gerados localmente com Pillow (duas cerejas minimalistas sobre creme-rosa `#f9f2f0`).
- **Ilustrações SVG determinísticas:** **Pomar dos sonhos** em `#objetivos` (5 estágios do broto matcha ao galho carregado), projeção de fluxo `30/90/180/365d`, Sankey SVG e heatmap de 365 dias, todos 100% inline e offline.
