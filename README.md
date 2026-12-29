# Nossas Finanças

Aplicativo web local e **100% offline** em **página única** para um casal organizar finanças juntos em um visual de **caderninho de cerejas**: quanto cada um ganha, para onde o dinheiro vai (com metas `%`, macrocategorias e cartões), quem pagou o quê (Pix de acerto), quanto sobra no bolso de cada um passo a passo, objetivos com prazo, caderno livre de cortes, evolução mês a mês e calendário mensal.

Construído **100% em Python** (FastAPI + Jinja2 + HTMX + Alpine.js + GSAP + SQLite), **tudo vendorizado localmente em `static/vendor/`** (zero CDN obrigatório, zero Node.js, zero build step JavaScript).

## O que o app faz

1. **Canvas de fluxo do mês (`#canvas`)**
   - Fontes de renda por pessoa (e conjuntas), **Resumo do casal** no centro, **Resumo de cartões** (quando houver), **destinos de gasto** (com filtro por macrocategoria), **Objetivos do mês** e **Livre após objetivos**.
   - Curvas **SVG Bézier** proporcionais ao valor em `R$`.
   - Divisão **Proporcional**, **50/50** ou **Manual**, aplicável **apenas ao mês** (`month_settings`) ou como **padrão global**.
   - Suporte a **valor variável por mês** (`entry_months.actual_amount`), **cartão de crédito** e **parcelamento (`i/N`)** com encerramento automático.
   - Modal **`Metas %`** com soma ao vivo, agrupamento visual por macrocategoria e bloqueio `422` acima de `100%` em todas as rotas.

2. **Conta final passo a passo e acerto rápido (`#sobra-individual`)**
   - Recibos lado a lado (`+ Entra`, `- Contas do casal`, `- Gastos individuais`, `- Objetivos` e `= Sobra livre no bolso`).
   - Card **Acerto rápido das contas já pagas**, calculando quanto um parceiro transfere ao outro com base em `paid_by`.

3. **Categorias e macrocategorias (`#categorias`)**
   - Criação, edição, **reordenação (`sort_order`)**, renomeio propagado para lançamentos, exclusão segura com transferência e alerta quando filhas ultrapassam o teto da macro.
   - `categories.target_pct` é a fonte única de verdade (tabela legada `category_budgets` removida na migração `v1`).

4. **Objetivos do casal (`#objetivos`)**
   - Barra dupla (acumulado + previsto no mês), cálculo de **ritmo necessário para o prazo (`due_month`)**, ajuste inline mensal, botão **Voltar ao padrão** e trava contra alteração retroativa em meses já marcados como guardados.

5. **Caderno de cortes e ideias (`#notas`)**
   - Checklist independente (`Cortar`, `Revisar`, `Ideia`) com edição inline, confirmação antes de excluir e atalhos **Virar gasto** e **Virar objetivo**.
   - Bloco pautado livre isolado do checklist (nunca perde texto não salvo ao marcar itens) com indicador de alterações não salvas.

6. **Evolução mês a mês (`#historico`)**
   - Gráfico de barras SVG inline de **6 ou 12 meses** e comparativo percentual com o mês anterior.

7. **Calendário mensal (`#calendario`)**
   - Grade acessível (`role="grid"` / `row` / `gridcell`), filtros por tipo, responsável, status (`Pendentes`, `Pagos`, `Cartão`), macrocategoria e busca textual, além do painel lateral do dia e lista de próximos pendentes.

8. **Produtividade, privacidade e backup**
   - **Busca global (`/`)**, **Modo privacidade (`p`)** persistido em `localStorage`, **Seletor direto de mês/ano**, **Atalhos de teclado (`?`)** e navegação com URL persistida (`HX-Push-Url`).
   - **Backup completo JSON** com restauração validada e snapshot automático em `backups/` antes de restaurar ou migrar.
   - **CSV UTF-8 (BOM)** mensal ou completo, protegido contra *formula injection*.
   - **Manifest PWA local** (`static/manifest.webmanifest`).

## Como rodar localmente

Requer **Python 3.11+** (testado em Python 3.14.7).

```powershell
# 1. Instalar dependências (versões pinadas)
pip install -r requirements.txt

# 2. (Opcional) Salvar o banco fora do OneDrive
$env:FINANCAS_DB_PATH = "$env:LOCALAPPDATA\NossasFinancas\financas.db"

# 3. Subir o servidor local
python -m uvicorn app:app --host 127.0.0.1 --port 8000
```

Abra [http://127.0.0.1:8000](http://127.0.0.1:8000).

O banco SQLite `financas.db` é criado e migrado automaticamente (`PRAGMA user_version = 2`) com backup prévio automático em `backups/`.

## Testes automatizados

```powershell
python -m unittest discover -s tests -v
```

Os testes em `tests/test_app.py` rodam sempre sobre um banco temporário (`tempfile.TemporaryDirectory`) sem tocar nos dados reais.

## Estrutura do projeto

```text
Nossas Finanças/
├── core/                  # config.py (FINANCAS_DB_PATH, ASSET_VERSION) e security.py (CSRF, CSP, CSV)
├── repositories/          # connection.py, migrations.py (v1..v2), entries, goals, categories, notes, settings, backup
├── services/              # formatting.py (Decimal BRL parser) e finance.py (cálculos, acerto, histórico)
├── routers/               # pages, entries, settings, goals, budgets, notes, categories + web.py
├── templates/
│   ├── base.html          # Shell offline com /static/vendor/ e cache-busting ?v=
│   ├── index.html
│   ├── macros/ui.html     # cherry_icon, entry_row, pocket_card, category_row
│   └── partials/          # Modais e seções parciais HTMX
├── static/
│   ├── app.css            # Tokens, tema Caderninho de Cerejas, privacidade e responsivo
│   ├── app.js             # Curvas SVG, GSAP, estado de <details>, privacidade e atalhos
│   ├── manifest.webmanifest
│   └── vendor/            # HTMX, Alpine.js, GSAP, ScrollTrigger e fontes DM Sans / Kalam locais
├── tests/test_app.py      # Suíte unittest + TestClient (12 testes)
├── app.py                 # Entrada enxuta FastAPI (38 linhas)
├── db.py                  # Fachada de compatibilidade para import db
├── requirements.txt       # Dependências pinadas
├── AVALIACAO.md           # Checklist completo da avaliação e melhorias concluídas
├── PRODUCT.md             # Visão de produto e regras de negócio
├── ARCHITECTURE.md        # Esquema SQLite v2, rotas (46) e segurança
└── DESIGN.md              # Sistema visual completo
```

## Repositório

[https://github.com/Joao-programador/nossasfinancas](https://github.com/Joao-programador/nossasfinancas)
