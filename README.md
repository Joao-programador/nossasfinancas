# Nosso Caderninho (Nossas Finanças)

Aplicativo web local e **100% offline** para um casal organizar a vida juntos em **6 folhas de caderno** (`Hoje`, `Finanças`, `Compras`, `Casa`, `Planos`, `Agenda`), preservando a identidade visual **Caderninho de Cerejas** (papel creme-rosa pontilhado, paleta matcha/peônia/cereja, tipografia `Kalam` + `DM Sans` vendorizada em `static/vendor/`).

Construído **100% em Python** (FastAPI + Jinja2 + HTMX + Alpine.js + GSAP + SQLite), **zero CDN externa, zero Node.js, zero build step JavaScript**.

## As 6 folhas do caderno

1. **Hoje (`/hoje`):** resumo do dia para o casal, vencimentos urgentes, tarefas e consertos prioritários, lembretes fixados, datas próximas, lista de mercado em aberto e atalhos rápidos (`q` para captura rápida, `t` para folha Hoje, `1..6` entre folhas).
2. **Finanças (`/financas`):**
   - **Mês (`/financas`):** Canvas SVG Bézier de fluxo, divisão mensalizada (`month_settings`), acerto rápido com registro de Pix (`settlements`), valor variável mensal (`actual_amount`), cartões/parcelas (`Nx`), macrocategorias, objetivos com prazo e **Pomar dos sonhos SVG**, caderno livre com **Geladeira de 30 dias** (`kind='wish'`), histórico SVG 6/12 meses, fechamento/selo do mês (`month_closures`), modo **Encontro do Café** (`/financas/encontro`) e calendário mensal.
   - **Cartões & Fluxo (`/financas/fluxo`):** limite comprometido e disponível, melhor dia de compra, pagamento total/parcial de fatura, antecipação de parcelas, provisão sazonal (IPVA, IPTU, 13º, viagens), tags, modelos rápidos, ações em lote (`/entries/batch`) e projeção de fluxo de caixa em `30/90/180/365` dias.
   - **Patrimônio (`/financas/patrimonio`):** contas bancárias com reconciliação, transferências neutras entre contas, dívidas/financiamentos com simulação Price/SAC e amortização, investimentos com snapshots e meta de alocação.
   - **Importar (`/financas/importar`):** parsers locais de **OFX** (SGML/XML), **CSV** (perfis Nubank, Inter, Itaú, Bradesco, Santander, C6 e genérico) e **PDF assistido** (`pypdf`, sempre com revisão humana), deduplicação por hash, detecção de parcelas `i/N`, regras aprendidas e rollback de lote.
   - **Análises & Memórias (`/financas/analises` e `/financas/retrospectiva`):** detecção de anomalias, score de saúde financeira, inflação pessoal, efeito cafezinho, simulador "E se?" (sem gravar no banco), Sankey SVG, heatmap de 365 dias, comparativo de dois meses e exportação de relatório HTML standalone offline (`/report/month.html`, `/report/year.html`).
3. **Compras (`/compras`):** lista de mercado por corredor com checkout direto para lançamento financeiro, lista "Precisamos" por grupo (roupas, casa, presentes, etc.), despensa com nível de estoque e tabela de medidas do casal.
4. **Casa (`/casa`):** tarefas recorrentes com rotação automática, fila de consertos (com conversão para gasto financeiro), planos de manutenção preventiva, cofre de dados da casa (Wi-Fi, contratos, documentos) e prestadores.
5. **Planos (`/planos`):** ideias de passeios (com agendamento na Agenda), viagens com roteiro dia a dia, checklist de mala e orçamento (`/planos/viagens/{id}`), receitas (enviando ingredientes ao mercado) e estante cultural do casal.
6. **Agenda (`/agenda`):** calendário unificado, datas importantes com contagem regressiva e conversão para presente em Compras, lembretes compartilhados e ritual de check-in de domingo.

## Personalização completa

Em qualquer folha, clique no botão de personalização (`/modal/customize`) para alterar e salvar no banco:
- **Identidade e rótulos:** título do app, subtítulo, rótulo do casal, nomes das 6 abas, sub-abas de Finanças e seções.
- **Listas editáveis:** corredores de mercado, cômodos da casa, grupos de compras, especialidades de prestadores e tipos de mídia.
- **Visual:** estilo de papel (`dots`, `lined`, `plain`), paleta de destaque WCAG AA (`cherry`, `matcha`, `peony`, `warm`), modo escuro **Luminária** (`lamp`) e densidade compacta/confortável.

## Segurança, backups e PWA offline

- **Middleware local (`core/security.py`):** validação de Host (loopback por padrão; rede local RFC1918 somente com `FINANCAS_ALLOW_LAN=1`), checagem estrita de `Origin`/porta e CSRF em mutações, CSP `'self'`, `nosniff`, `X-Frame-Options: DENY`.
- **PIN local opcional (`scrypt` + cookie HMAC-SHA256 `HttpOnly; SameSite=Strict`):** tela de bloqueio offline em `/lock`, troca/remoção exigindo PIN atual e script de recuperação CLI (`python scripts/reset_pin.py`).
- **Backups e anexos locais:** backup JSON (`/backup.json`), CSV sanitizado contra *formula injection* (`/export.csv`), backup completo com anexos em `.zip` (`/backup.zip`), backup cifrado `.nfbackup` com AES-GCM + PBKDF2 (`POST /backup/export-encrypted`), backup diário automático em `backups/` e `PRAGMA quick_check` em `/health`.
- **Anexos seguros (`/attachments`):** validação por extensão e *magic bytes* (PDF, PNG, JPG, WEBP até 5 MB), redimensionamento opcional via Pillow, proteção contra path traversal e alertas de garantia próxima do vencimento.
- **PWA offline (`static/sw.js` + `static/manifest.webmanifest` + `static/icons/*.png`):** Service Worker faz Cache-First apenas de ativos `/static/*`; todas as rotas HTML/API são estritamente Network-Only (zero dados financeiros em cache).

## Como rodar localmente

Requer **Python 3.11+** (testado em Python 3.14.7).

```powershell
# 1. Instalar dependências (versões pinadas)
pip install -r requirements.txt

# 2. (Opcional) Salvar o banco fora do OneDrive
$env:FINANCAS_DB_PATH = "$env:LOCALAPPDATA\NossasFinancas\financas.db"

# 3. (Opcional) Permitir acesso na rede local (use junto com PIN)
$env:FINANCAS_ALLOW_LAN = "1"

# 4. Subir o servidor local
python -m uvicorn app:app --host 127.0.0.1 --port 8000
```

Abra [http://127.0.0.1:8000](http://127.0.0.1:8000).

O banco SQLite é criado e migrado automaticamente para **`PRAGMA user_version = 6`** (`54` tabelas) com backup prévio automático em `backups/`.

## Testes automatizados

```powershell
python -m unittest discover -s tests -v
```

São **7 arquivos de teste / 50 testes** cobrindo unidade, regressões de auditoria, finanças de casal `v3`, módulos de vida, cartões/fluxo/importadores, patrimônio/anexos/análises, concorrência WAL, fuzzing de parsers, matriz de contraste WCAG AA, migrações `v0/v2 -> v6`, benchmark com 5.000 lançamentos e verificação de zero travessões (`U+2014`/`U+2013`). Todos rodam em bancos temporários (`tempfile.TemporaryDirectory`) sem tocar nos dados reais.

## Estrutura do projeto

```text
Nossas Finanças/
├── app.py                 # Entrada FastAPI (20 routers registrados)
├── core/                  # config.py, customization.py, security.py
├── repositories/          # 22 repositórios SQLite + migrations.py (v1..v6) + backup.py
├── services/              # 23 módulos (finanças, fluxo, importadores, patrimônio, inteligência, vida)
├── routers/               # 22 módulos (221 decorators @router.*) + web.py
├── templates/             # 54 templates Jinja2 (6 folhas, sub-abas Finanças, modais e macros)
├── static/                # app.css, vida.css, app.js, sw.js, manifest, icons/ e vendor/
├── scripts/reset_pin.py   # Recuperação CLI para PIN local
├── tests/                 # 7 arquivos unittest + TestClient (50 testes)
├── requirements.txt       # Dependências pinadas (inclui cryptography, pillow, pypdf)
├── IDEIAS_EVOLUCAO.md     # Diagnóstico pós-ca053e6 e catálogo de ideias
├── ARQUITETURA_NOSSO_CADERNINHO.md  # Blueprint arquitetural completo (S0..S10)
├── PRODUCT.md             # Visão de produto e regras de negócio
├── ARCHITECTURE.md        # Esquema SQLite v6, segurança e organização de módulos
└── DESIGN.md              # Sistema visual Caderninho de Cerejas + paletas + tema Luminária
```

## Repositório

[https://github.com/Joao-programador/nossasfinancas](https://github.com/Joao-programador/nossasfinancas)
