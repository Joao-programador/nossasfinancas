# ROADMAP.md

> Roadmap de milestones do projeto **Nossas Finanças** sob o fluxo `/gsd-python-workflow`.

## Concluídos

### M1: Fundação Single-Page e Canvas Visual
- **Status:** Concluído (`b9d0b82`)
- **Escopo entregue:**
  - Servidor FastAPI + Jinja2 + HTMX + SQLite local (`financas.db`).
  - Canvas visual de 3 colunas com curvas SVG Bézier proporcionais (Fontes de renda -> Resumo do casal -> Destinos de gasto + Sobra).
  - Regras de divisão do casal: Proporcional à renda, 50/50 e Percentual manual.
  - Calendário mensal (`Dom` a `Sáb`) com filtros, painel do dia selecionado, pendências, ajuste de dia 31 em meses curtos e exportação CSV UTF-8.

### M2: Objetivos, Tema Cerejas, Tipografia Caderninho, GSAP e Performance
- **Status:** Concluído (`b9d0b82`)
- **Escopo entregue:**
  - Seção `#objetivos` com meta total, valor acumulado, aporte mensal editável inline por mês, estimativa de prazo e snapshot mensal (evitando distorcer meses passados).
  - Identidade visual "Caderninho de Cerejas" (paleta verde matcha, rosa peônia e vermelho cereja sobre papel creme-rosa pontilhado com lavagens em aquarela e galhos botânicos SVG).
  - Pareamento tipográfico `Kalam` (títulos e escrita de caderno) + `DM Sans` (`tabular-nums` para valores e percentuais).
  - Coreografia GSAP + ScrollTrigger com respeito a `prefers-reduced-motion: reduce`.
  - Otimizações: remoção do Tailwind Play CDN runtime watcher, `GZipMiddleware`, `Cache-Control` para `/static/`, pragmas SQLite para OneDrive, leitura em lote/escrita via `DocumentFragment` nas curvas SVG e `hx-params="none"` nos botões `DELETE`.

### M3: Metas %, Conta Final no Bolso e Caderno de Cortes
- **Status:** Concluído (`b7f81d1`)
- **Escopo entregue:**
  - Modal `Metas %` com soma ao vivo em Alpine.js, bloqueio `422` acima de `100%`, marcador vertical nas barras e edição inline de `%` dentro de cada categoria do Canvas.
  - Cartões passo a passo `#sobra-individual` ("Quanto sobra no bolso de cada um?") somando gastos compartilhados + individuais + objetivos compartilhados + individuais.
  - Seção `#notas` ("Caderno de cortes e ideias") com checklist nominal (Cortar / Revisar / Ideia + economia potencial estimada sem alterar o saldo oficial) e bloco pautado livre salvo em `settings.free_notes`.

### M4: Seção de Categorias e Macrocategorias
- **Status:** Concluído (`a1ea1fd`)
- **Escopo entregue:**
  - Tabelas `macro_categories` e `categories` com sincronização segura (zero macrocategorias pré-criadas; usuário define e agrupa livremente).
  - Seção `#categorias` com barra de soma `%` das macros, cor semântica, opção `Incluir Objetivos`, barra real vs meta com marcador vertical, aviso quando metas das filhas passam do teto da macro, renomeio propagado para `entries` e exclusão segura com categoria de destino.
  - Selo discreto da macrocategoria nos cards do Canvas.

### M5: Adequação ao GSD e Documentação Ampla
- **Status:** Concluído
- **Escopo entregue:**
  - Estrutura `.planning/` (`STATE.md`, `ROADMAP.md`, `CONVENTIONS.md`).
  - Documentação completa na raiz: `README.md`, `PRODUCT.md`, `ARCHITECTURE.md` e ampliação profunda de `DESIGN.md`.

---

## Próximos Milestones Planejáveis

### M6: Auditoria Visual Multi-Viewport e Polimento
- **Objetivo:** Inspecionar visualmente o app real em `1440x900`, `1024x768`, `820x1180`, `390x844` e `320px`, fechando o item `R-35` do Delivery Gate `antislop`.
- **Itens candidatos:**
  - Revisar alinhamento dos galhos botânicos de cereja em telas menores e ultrawide.
  - Conferir overflow, contraste real renderizado e área de toque (`>= 44px`) no mobile.
  - Opcional: adicionar **Tailwind Standalone CLI** somente se houver necessidade real de utilitários extras (sem Node.js).

### M7: Continuidade, Backup e Visão Comparativa
- **Objetivo:** Facilitar planejamento de médio/longo prazo e segurança dos dados locais.
- **Itens candidatos:**
  - Exportação e importação de backup completo em JSON (além do CSV mensal).
  - Comparativo mês anterior vs mês atual (somente quando houver lançamentos reais nos dois meses).
  - Reordenação de macrocategorias na seção `#categorias`.
  - Filtros por macrocategoria no calendário e no Canvas.
