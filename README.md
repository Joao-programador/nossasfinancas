# Nossas Finanças

Aplicativo web local em **página única** para um casal organizar finanças juntos em um visual de **caderninho de cerejas**: quanto cada um ganha por fonte de renda, para onde o dinheiro vai (com percentuais e macrocategorias), quanto sobra no bolso de cada um passo a passo, metas de objetivos, rascunho livre de cortes e calendário mensal de entradas e vencimentos.

Construído **100% em Python** (FastAPI + Jinja2 + HTMX + Alpine.js CDN + GSAP CDN + SQLite), **sem Node.js, sem NPM e sem build step JavaScript**, seguindo o fluxo `/gsd-python-workflow`.

## O que o app faz

1. **Canvas de fluxo do mês (`#canvas`)**
   - Mostra lado a lado as **fontes de renda** de cada pessoa (e conjuntas, se houver), o **Resumo do casal** no centro e os **destinos de gasto** + **Objetivos do mês** + **Livre após objetivos** à direita.
   - Conecta tudo com curvas **SVG Bézier** cuja espessura varia proporcionalmente ao valor em `R$`.
   - Permite alternar a divisão dos gastos e objetivos do casal entre **Proporcional à renda**, **50/50** ou **Percentual manual**.
   - Permite marcar entradas como recebidas e gastos como pagos direto no canvas.
   - Inclui o modal **`Metas %`** para alocar percentuais desejados por categoria e para objetivos, com soma ao vivo e marcador vertical nas barras.

2. **Conta final passo a passo (`#sobra-individual`)**
   - Dois cartões tipo recibo de caderno mostrando sem mistério: `+ Entra`, `- Contas do casal`, `- Gastos individuais`, `- Objetivos` e `= Sobra livre no bolso` de cada pessoa, com uma frase-resumo direta.

3. **Categorias e macrocategorias (`#categorias`)**
   - Começa sem macrocategorias pré-criadas para o casal definir os próprios grupos (ex.: Essenciais, Lazer, Futuro), cor (`verde`, `rosa` ou `vermelho`), **meta `%` da renda** e opção **`Incluir Objetivos`**.
   - Permite visualizar, criar, renomear (propagando automaticamente para lançamentos existentes), mover categorias entre macrocategorias e excluir com destino seguro para não perder gastos.
   - Avisa automaticamente quando a soma das metas das categorias filhas ultrapassa o teto da própria macrocategoria.

4. **Objetivos do casal (`#objetivos`)**
   - Meta total, valor já guardado, barra dupla (verde já acumulado + rosa previsto no mês), estimativa de prazo (`~X meses`), ajuste inline de quanto vai **neste mês** e botão **Marcar guardado** com snapshot por mês (alterar o aporte padrão depois não altera meses passados).

5. **Caderno de cortes e ideias (`#notas`)**
   - Área livre nominal para anotar gastos que vocês querem **Cortar**, **Revisar** ou **Ideias** (com economia estimada `R$/mês` opcional e responsável), sem afetar o saldo oficial do Canvas.
   - Bloco pautado de rascunho livre salvo localmente em `settings.free_notes`.

6. **Calendário mensal (`#calendario`)**
   - Grade `Dom` a `Sáb` com indicadores de entradas e gastos, filtros (`Todos`, `Entradas`, `Gastos`, `Casal` e nome de cada pessoa), painel lateral do dia selecionado com criação rápida, lista de próximos pendentes e ajuste automático do dia 31 em meses curtos.
   - Exportação mensal em **CSV UTF-8 (BOM)** pelo botão no rodapé.

## Como rodar localmente

Requer apenas **Python 3.11+** (testado em Python 3.14.7).

```powershell
# 1. Instalar dependências (caso ainda não estejam instaladas)
pip install -r requirements.txt

# 2. Subir o servidor local
python -m uvicorn app:app --host 127.0.0.1 --port 8000
```

Depois abra [http://127.0.0.1:8000](http://127.0.0.1:8000).

O banco SQLite `financas.db` é criado e migrado automaticamente na inicialização do servidor, apenas neste computador (ignorado pelo Git em `.gitignore`).

## Backup e dados

- **Exportar mês:** clique em `Exportar CSV` no rodapé da página para baixar entradas, gastos e objetivos do mês selecionado.
- **Backup completo:** copie o arquivo local `financas.db` para uma pasta segura.

## Estrutura do projeto

```text
Nossas Finanças/
├── .planning/                         # Artefatos do fluxo GSD
│   ├── STATE.md                       # Fase atual, servidor, commits e pendências
│   ├── ROADMAP.md                     # Milestones concluídos e futuros
│   └── CONVENTIONS.md                 # Regras de stack, DB, UI e performance
├── static/
│   ├── app.css                        # Design tokens, tema caderninho e responsividade
│   └── app.js                         # Curvas SVG em lote, GSAP e hooks HTMX
├── templates/
│   ├── base.html                      # Shell HTML, fontes, galhos de cereja e <dialog>
│   ├── index.html                     # Entrada da página única
│   └── partials/
│       ├── workspace.html             # Canvas, Hub, Pocket Cards e âncoras das seções
│       ├── categories_section.html    # Gestão de macrocategorias e categorias
│       ├── budgets_modal.html         # Modal de metas % por categoria e objetivos
│       ├── entry_modal.html           # Modal de criar/editar entrada ou gasto
│       ├── goal_modal.html            # Modal de criar/editar objetivo
│       ├── settings_modal.html        # Modal de nomes do casal e regra de divisão
│       ├── notes_section.html         # Caderno livre de cortes e bloco pautado
│       └── day_panel.html             # Painel lateral do dia selecionado no calendário
├── app.py                             # Rotas FastAPI, cálculos e filtros Jinja2
├── db.py                              # SQLite, pragmas, migrações e CRUD
├── requirements.txt                   # Dependências Python
├── DESIGN.md                          # Sistema visual completo (Caderninho de Cerejas)
├── PRODUCT.md                         # Visão de produto e regras de negócio
├── ARCHITECTURE.md                    # Arquitetura técnica, schema e catálogo de rotas
└── README.md                          # Este guia
```

## Mapa da documentação

- [PRODUCT.md](PRODUCT.md): público, propósito, fluxos e regras de negócio.
- [DESIGN.md](DESIGN.md): paleta, contraste WCAG, tipografia, componentes, motion e `antislop`.
- [ARCHITECTURE.md](ARCHITECTURE.md): diagramas, schema SQLite (9 tabelas), 34 rotas HTTP/HTMX e performance.
- [.planning/STATE.md](.planning/STATE.md) e [.planning/ROADMAP.md](.planning/ROADMAP.md): estado e evolução via `/gsd-python-workflow`.

## Repositório

[https://github.com/Joao-programador/nossasfinancas](https://github.com/Joao-programador/nossasfinancas)
