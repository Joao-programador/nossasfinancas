# STATE.md

> Fonte única de verdade do fluxo GSD (`/gsd-python-workflow`) para o projeto **Nossas Finanças**.

## Status Atual
- **Fase GSD atual:** Phase 4 concluída (Verify / Hand-off) após conclusão de **M6 + M7** (`AVALIACAO.md` 100% atendido).
- **Milestones concluídos:** `M1` a `M7`.
- **Servidor local:** ativo em [http://127.0.0.1:8000](http://127.0.0.1:8000) (`python -m uvicorn app:app --host 127.0.0.1 --port 8000`).
- **Repositório GitHub:** `https://github.com/Joao-programador/nossasfinancas` (branch `main`).
- **Banco local (`financas.db`, ignorado pelo Git):** migrado com segurança para `PRAGMA user_version = 2` (`integrity_check: ok`, `foreign_key_check: []`), com backup automático pré-migração em `backups/`. Suporta `FINANCAS_DB_PATH` para mover fora do OneDrive.

## Stack Travada (100% Python, 100% Offline)
- **Backend:** Python 3.14 + FastAPI `0.141.1` + Uvicorn `0.52.3` + Jinja2 `3.1.6` + `python-multipart` `0.0.32`
- **Persistência:** SQLite local (`PRAGMA user_version = 2`), `WAL` automático fora do OneDrive e `DELETE` dentro do OneDrive
- **Frontend local (`static/vendor/`):** HTMX `2.0.4`, Alpine.js `3.14.8`, GSAP `3.12.7`, ScrollTrigger `3.12.7`, fontes `DM Sans` e `Kalam` (`.woff2` locais) + `manifest.webmanifest`
- **Estilização:** CSS puro em `static/app.css` com cache-busting SHA-256 (`?v=`)

## Verificações Executadas (29/12/2026)
- `python -m unittest discover -s tests -v`: **12/12 OK** (inclui zero travessões em todo o repositório).
- Teste de migração em cópia real pré-refatoração: contagens preservadas 100%, `user_version=2`, `integrity_check=ok`, `fk_errors=[]`, 15 rotas de leitura/modal/export em `200 OK`.
- Auditoria visual multi-viewport (`browser` subagent em `http://127.0.0.1:8000`): zero erros de console, zero requisições CDN externas, zero overflow em `1440px`, `1024px`, `820px`, `390px` e `320px`; polimento aplicado para topbar 1 linha desktop, quebra limpa em `320px`, alvos `>= 44px` em `.couple-trigger`/`.check-btn` e rota `/favicon.ico` (`204`).

## Notas Técnicas
- Em `320px`, o calendário de 7 colunas resulta geometricamente em `~40px` de largura por célula (`54px` de altura), mantendo zero overflow horizontal.
- Para tirar o banco de pasta sincronizada pelo OneDrive, basta definir `FINANCAS_DB_PATH` apontando para uma pasta local.
