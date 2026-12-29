# STATE.md

> Fonte única de verdade do fluxo GSD (`/gsd-python-workflow`) para o projeto **Nosso Caderninho (Nossas Finanças)**.

## Status Atual
- **Evolução completa concluída (`S0` a `S10`):** o app evoluiu de planejador financeiro de página única para um sistema local de 6 folhas para a vida em casal (**Hoje**, **Finanças**, **Compras**, **Casa**, **Planos**, **Agenda**), com personalização ampla, finanças avançadas, segurança LAN/PIN, backup cifrado/zip e PWA offline.
- **Servidor local:** [http://127.0.0.1:8000](http://127.0.0.1:8000) (`python -m uvicorn app:app --host 127.0.0.1 --port 8000`).
- **Repositório GitHub:** `https://github.com/Joao-programador/nossasfinancas` (branch `main`).
- **Esquema SQLite:** `PRAGMA user_version = 6` (`54` tabelas). Banco real `financas.db` nunca foi lido ou exposto em testes; testes sempre rodam em `tempfile.TemporaryDirectory()`.

## Stack Travada (100% Python, 100% Offline)
- **Backend:** Python 3.14 + FastAPI `0.141.1` + Uvicorn `0.52.3` + Jinja2 `3.1.6` + `python-multipart` `0.0.32`
- **Recursos locais opcionais (pinados em `requirements.txt`):** `cryptography==50.0.1` (backup `.nfbackup`), `pillow==12.3.0` (ícones PNG e resize de anexos), `pypdf==6.16.2` (PDF assistido).
- **Persistência:** SQLite local (`v6`), `WAL` fora do OneDrive e `DELETE` dentro do OneDrive.
- **Frontend local (`static/vendor/`):** HTMX `2.0.4`, Alpine.js `3.14.8`, GSAP `3.12.7`, ScrollTrigger `3.12.7`, fontes `DM Sans` e `Kalam`, ícones PNG em `static/icons/`, `manifest.webmanifest` e Service Worker `static/sw.js` (somente `/static/*`).

## Verificações Executadas (29/12/2026)
- **Suíte completa:** `7` arquivos / `50` testes `unittest` + `TestClient`, incluindo concorrência WAL (6 threads), fuzzing de parsers, matriz WCAG AA (`>= 4.5:1` em claro, `lamp` e 4 paletas), migrações sintéticas `v0/v2 -> v6`, benchmark 5.000 lançamentos / 60 meses e zero travessões (`U+2014`/`U+2013`).
- **Correções descobertas durante testes:**
  - `app.py`: `cards.router` movido antes de `entries.router` para evitar sombreamento de `POST /entries/batch` por `POST /entries/{entry_id}`.
  - `services/alerts.py`: corrigida chave `category_spikes` retornada por `detect_anomalies`.
  - `services/importers/csv_profiles.py`: `io.StringIO(text, newline="")` + `try/except csv.Error` contra CSVs malformados/binários.
  - `static/vida.css`: `html[data-theme="lamp"] --red` ajustado para `#eb7180` (`4.96:1` sobre `--red-tint`).
- **Commits de entrega:** `3f5b175` (S0) -> `99e349b` (S1+S2) -> `8d00ea3` (schema v4-v6 + personalização) -> `75461e4` (Onda 3: 5 folhas de vida) -> `8e4e0d6` (Onda 4: S6-S9) -> `e4f6c53` (Onda 5: S10).

## Notas Técnicas
- Para mover o banco para fora do OneDrive, defina `FINANCAS_DB_PATH` (e opcionalmente `FINANCAS_ATTACHMENTS_DIR`).
- Para liberar acesso em rede local, defina `FINANCAS_ALLOW_LAN=1` e ative o bloqueio por PIN em `Backup / Restaurar`.
- Se o PIN for esquecido, execute `python scripts/reset_pin.py --yes`.
- Em benchmark de estresse com 5.000 lançamentos / 60 meses (`TestClient`), `/financas?month=2026-12` responde em média em **`123.40ms`** e `/hoje` em **`77.12ms`** (ambos `< 150ms`).
