# CONVENTIONS.md

> Regras operacionais fixas do projeto **Nossas Finanças** (GSD Python-Native + Transparência + Anti-Slop).

## 1. Fluxo GSD (Phase Loop)
Toda feature relevante ou mudança estrutural segue as 4 fases:
1. **Discuss:** Alinhar requisitos, regras de negócio e escopo com o usuário (sem escrever código).
2. **Plan:** Atualizar `.planning/STATE.md` e `.planning/ROADMAP.md`, produzir plano claro (`implementation_plan.md` em tarefas complexas) e aguardar aprovação explícita.
3. **Execute:** Implementar em blocos atômicos, mantendo `task.md` ou passos atualizados e commitando em Git com mensagens semânticas (`feat:`, `fix:`, `docs:`, `perf:`).
4. **Verify:** Rodar sintaxe, suíte `tests/test_app.py`, checar integridade do `financas.db`, manter servidor local em `http://127.0.0.1:8000` e atualizar `.planning/STATE.md`.

## 2. Stack Estrita (Zero Node.js)
- **Proibido:** Node.js, NPM, Yarn, Bun, `package.json`, bundlers JS, React, Next.js, Vue, Svelte, Angular.
- **Permitido:** Python (`fastapi`, `uvicorn`, `jinja2`, `python-multipart`), SQLite nativo, HTMX/Alpine.js/GSAP vendorizados localmente em `static/vendor/`, fontes locais em `static/vendor/fonts.css`, CSS nativo (`static/app.css`) e, se necessário no futuro, Tailwind Standalone CLI.

## 3. Banco de Dados e Dados Reais
- `financas.db` **nunca** deve ser commitado no Git (protegido em `.gitignore`).
- Alterações de esquema devem ser sempre **idempotentes e não destrutivas** (`CREATE TABLE IF NOT EXISTS`, checagem de colunas via `PRAGMA table_info(...)` antes de `ALTER TABLE`, `INSERT OR IGNORE`).
- Testes automatizados devem usar sempre um **diretório temporário** (`tempfile.TemporaryDirectory`) sobrescrevendo `core.config.DB_PATH`, nunca escrevendo dados falsos no banco real do casal.
- Não imprimir valores ou nomes privados do `financas.db` real em logs ou documentação pública.

## 4. Qualidade de Interface (`antislop` + `impeccable`)
- **Zero travessão** em texto de UI e documentação.
- **Zero emojis decorativos** na interface: usar exclusivamente os SVGs vetoriais inline no traço do projeto (incluindo o par de cerejas).
- **Zero dados ou métricas inventadas:** estados vazios devem ser honestos e oferecer o botão direto para preencher.
- **Acessibilidade obrigatória:** contraste WCAG AA >= `4.5:1` em texto normal, foco `:focus-visible` visível, `<dialog>` fechável por `Escape`, alvos de toque >= `44px` no mobile, zero `overflow-x` até `320px`.
- **Formulários HTMX:** erros de validação retornam HTTP `422` com `HX-Retarget: #dialog-content` e `HX-Reswap: innerHTML`; botões `DELETE` dentro de `<form>` devem sempre levar `hx-params="none"`.

## 5. Performance
- Ler geometria DOM em lote antes de escrever SVG via `DocumentFragment`.
- Não re-executar animações longas de entrada em ações rotineiras (checkbox, filtro, troca de dia).
- Não adicionar runtime CSS-in-JS ou `MutationObserver` pesados no navegador.
- Manter `GZipMiddleware` e `Cache-Control` ativos em `/static/`.

## 6. Padrão de Documentação
- Ao adicionar nova rota ou tabela, atualizar `ARCHITECTURE.md` e `.planning/STATE.md`.
- Ao mudar paleta, tipografia, componentes ou motion, atualizar `DESIGN.md`.
- Ao concluir um milestone, registrar commit e status em `.planning/ROADMAP.md`.
