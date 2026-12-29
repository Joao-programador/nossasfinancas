# ROADMAP.md

> Roadmap de milestones do projeto **Nosso Caderninho (Nossas Finanças)** sob o fluxo `/gsd-python-workflow`.

## Concluídos

### M1 a M7: Fundação, Finanças de Casal, Offline e Modularização
- **Status:** Concluídos (`b9d0b82` .. `ca053e6`)
- **Escopo entregue:** Canvas SVG Bézier, divisão do casal, metas `%` (`<= 100%`), macrocategorias, objetivos com prazo/trava, caderno livre, histórico 6/12m, calendário, vendorização offline em `static/vendor/`, CSRF/CSP e esquema SQLite `v2`.

### S0 (Onda 1): Auditoria Pós-`ca053e6` e Regressões
- **Status:** Concluído (`3f5b175`)
- **Escopo entregue:** migração atômica sem `executescript`, CSRF estrito por porta, `norm_text` em toda conexão, transações sem linhas fantasmas, `ROUND_HALF_UP`, `export.csv` multi-mês, preservação de `#free-notes-area`, mascaramento de tooltips no modo privacidade e `tests/test_audit_regressions.py`.

### S1 + S2 (Onda 2): Finanças de Casal `v3` e Shell Global
- **Status:** Concluído (`99e349b`)
- **Escopo entregue:** `undo_log` + toast Undo / `Ctrl+Z`, `settlements` (Pix de acerto), `month_closures` (fechamento/selo), `split_override_p1_pct`, `couple_income_policy`, Geladeira de 30 dias (`kind='wish'`), Quick Add (`q`), central de alertas locais, modo **Encontro do Café**, tema escuro **Luminária** (`lamp`), densidade compacta e `static/vida.css`.

### Schema `v4..v6` e Motor de Personalização
- **Status:** Concluído (`8d00ea3`)
- **Escopo entregue:** `core/customization.py`, `routers/customize.py`, `customize_modal.html`, listas livres sem `CHECK` rígido, papéis (`dots`/`lined`/`plain`), 4 paletas WCAG AA (`cherry`/`matcha`/`peony`/`warm`) e `BACKUP_TABLES` com `54` tabelas.

### S3 + S4 + S5 (Onda 3): As 5 Novas Folhas de Vida
- **Status:** Concluído (`75461e4`)
- **Escopo entregue:** **Hoje** (`/hoje`), **Compras** (`/compras`), **Casa** (`/casa`), **Planos** (`/planos` + detalhe de viagem) e **Agenda** (`/agenda` + check-in de domingo), pontes `P1..P5`, busca universal e `tests/test_life_modules.py`.

### S6 a S9 (Onda 4): Cartões, Fluxo, Importadores, Patrimônio, Anexos e Análises
- **Status:** Concluído (`8e4e0d6`)
- **Escopo entregue:** Cartões reais (melhor dia, limite comprometido, pagamento/parcial, antecipação), provisão sazonal, projeção 30/90/180/365d, `/entries/batch`, importadores OFX/CSV/PDF assistido com regras/dedup/rollback, contas/transferências neutras/dívidas Price-SAC/investimentos, anexos seguros (magic bytes, 5 MB, alertas de garantia), inteligência/anomalias/saúde/inflação/Pomar SVG, simulador "E se?" sem escrita no DB, Sankey, heatmap 365d, comparativo, retrospectiva e relatório HTML standalone offline.

### S10 (Onda 5): Segurança LAN/PIN, Backup Cifrado/Zip, PWA e Testes de Estresse
- **Status:** Concluído (`e4f6c53`)
- **Escopo entregue:** `FINANCAS_ALLOW_LAN=1` RFC1918, PIN local opcional (`scrypt` + HMAC cookie + `scripts/reset_pin.py`), backup `.nfbackup` AES-GCM + `.zip` com anexos + auto-backup diário + `quick_check` em `/health`, ícones PNG via Pillow, `static/sw.js` estritamente `/static/*`, auditoria WCAG AA (claro, `lamp` e 4 paletas) e `tests/test_perf_concurrency.py` (concorrência WAL, fuzzing, migração `v0/v2 -> v6`, benchmark 5.000 lançamentos).
