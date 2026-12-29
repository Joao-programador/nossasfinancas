# STATE.md

> Fonte única de verdade do fluxo GSD (`/gsd-python-workflow`) para o projeto **Nossas Finanças**.

## Status Atual
- **Fase GSD atual:** Phase 4 concluída (Verify / Hand-off) -> pronto para **Phase 1 (Discuss)** do próximo milestone.
- **Milestone concluído:** `M5: Adequação ao GSD e documentação ampla`
- **Servidor local:** ativo em [http://127.0.0.1:8000](http://127.0.0.1:8000) (`uvicorn app:app --host 127.0.0.1 --port 8000`)
- **Repositório GitHub:** `https://github.com/Joao-programador/nossasfinancas` (branch `main`)
- **Último commit de código:** `a1ea1fd` (`feat: secao de categorias e macrocategorias com metas %`)
- **Banco local (`financas.db`, ignorado pelo Git):** saudável e íntegro (última contagem verificada: `15` lançamentos, `3` objetivos, `9` categorias gerenciáveis em "Sem macrocategoria", `0` macrocategorias, `0` notas).

## Stack Travada (Zero Node.js)
- **Backend:** Python 3.14 + FastAPI + Jinja2 + `python-multipart` + Uvicorn
- **Persistência:** SQLite local (`financas.db`) com migrações idempotentes em `db.init_db()`
- **Reatividade:** HTMX `2.0.4` (CDN) + Alpine.js `3.14.8` (CDN, apenas estado local de modais e formulários)
- **Animação:** GSAP `3.12.7` + ScrollTrigger (CDN, respeitando `prefers-reduced-motion: reduce`)
- **Estilização:** CSS puro otimizado em `static/app.css` (`~57 KB` bruto, `~8 KB` gzip)
  - *Nota técnica GSD:* O Tailwind Play CDN (`cdn.tailwindcss.com`) foi removido deliberadamente no `M2` por causar travamentos de `MutationObserver` a cada troca HTMX (nenhuma classe utilitária Tailwind estava em uso). Caso utilitários Tailwind sejam desejados no futuro, usar **Tailwind Standalone CLI** (compilado para `static/`, sem Node.js/NPM).

## Histórico de Commits Relevantes
- `b9d0b82` (`M1 + M2`): Canvas single-page, Objetivos com snapshot mensal, Calendário mensal, tema Caderninho de Cerejas, fonte `Kalam` + `DM Sans`, GSAP e otimizações de performance.
- `b7f81d1` (`M3`): Metas de `%` por categoria e para Objetivos, cartões passo a passo "Quanto sobra no bolso de cada um?" e Caderno livre de cortes e ideias.
- `a1ea1fd` (`M4`): Seção `#categorias` com macrocategorias (começando zeradas), metas `%` de macro, renomeio propagado para lançamentos e exclusão segura com destino.

## Verificações Conhecidas & Pendências Honestas
- **Suíte automatizada (`verify_app.py` via `TestClient`):** passando (`EM_DASH: CLEAN`, `ALL_NEW_TESTS_PASSED`), cobrindo `422` inline, cálculos proporcionais/50-50/manual, clamp de meses curtos, snapshot de objetivos, metas `%`, conta exata por bolso, caderno livre e ciclo de vida de macrocategorias/categorias.
- **Pendência visual (R-35):** o navegador embutido e o `chrome-devtools-mcp` sofreram timeout nesta sessão, então a auditoria visual por screenshot em `1440px`, `820px`, `390px` e `320px` ainda deve ser feita manualmente ou em um próximo ciclo com navegador responsivo.
- **Nenhuma dívida crítica de backend:** todas as 34 rotas respondem conforme esperado; `financas.db` permanece local e protegido pelo `.gitignore`.

## Próximo Passo Sugerido
Quando o usuário perguntar **"O que vem agora?"** ou pedir uma nova feature:
1. Ler `.planning/STATE.md` e `.planning/ROADMAP.md`.
2. Iniciar **Phase 1 (Discuss)** do próximo milestone desejado (ex.: `M6: Auditoria visual e responsivo`, `M7: Backup JSON / Relatório comparativo mensal` ou uma demanda nova do usuário).
3. Não alterar código antes de concluir `Discuss -> Plan` e receber aprovação explícita.
