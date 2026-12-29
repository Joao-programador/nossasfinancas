# PRODUCT.md

## 1. Visão do Produto
**Nosso Caderninho (Nossas Finanças)** é um sistema operacional pessoal para um **casal que mora junto**, 100% local, offline e acolhedor como um caderninho de papel. Ele evolui do planejamento financeiro mensal para cobrir o dia a dia compartilhado em 6 folhas organizadas sem poluir a tela principal: `Hoje`, `Finanças`, `Compras`, `Casa`, `Planos` e `Agenda`.

A pergunta central que o produto responde em segundos é:
> *"O que importa para nós hoje, como estão nossas contas e planos juntos, quem cuida de cada coisa e quanto sobra para os nossos sonhos?"*

## 2. Escopo Funcional (6 Folhas)

1. **Hoje (`/hoje`):** painel leve do dia com vencimentos urgentes, tarefas e consertos prioritários, lembretes fixados, datas próximas, resumo de mercado e Geladeira de 30 dias.
2. **Finanças (`/financas` + 4 sub-áreas):**
   - **Mês (`/financas`):** Canvas SVG Bézier, divisão mensalizada ou global, valor variável mensal (`actual_amount`), cartões/parcelas, macrocategorias, metas `%` unificadas (`<= 100%`), conta no bolso, acerto rápido + registro de Pix (`settlements`), objetivos com prazo e **Pomar dos sonhos SVG**, caderno livre com **Geladeira (30 dias)**, fechamento/selo do mês (`month_closures`), **Encontro do Café**, evolução SVG 6/12 meses e calendário mensal.
   - **Cartões & Fluxo (`/financas/fluxo`):** limite comprometido/disponível, melhor dia, pagamento total/parcial de fatura, antecipação de parcelas, eventos sazonais (provisão anual/12), tags, modelos rápidos, ações em lote e projeção de caixa em `30/90/180/365` dias.
   - **Patrimônio (`/financas/patrimonio`):** contas bancárias com reconciliação, transferências neutras entre contas, dívidas com simulação Price/SAC e amortização, investimentos com snapshots e meta de alocação.
   - **Importar (`/financas/importar`):** OFX (SGML/XML), CSV (Nubank, Inter, Itaú, Bradesco, Santander, C6 e genérico) e PDF assistido (`pypdf`), deduplicação por hash, parcelas `i/N`, regras aprendidas e rollback por lote.
   - **Análises & Memórias (`/financas/analises`, `/financas/retrospectiva`):** anomalias, score de saúde financeira, inflação pessoal, efeito cafezinho, simulador "E se?", Sankey SVG, heatmap de 365 dias, comparativo entre dois meses e relatório HTML standalone offline.
3. **Compras (`/compras`):** mercado por corredor com checkout para lançamento financeiro, lista "Precisamos", despensa e tabela de medidas do casal.
4. **Casa (`/casa`):** tarefas com rotação automática, consertos com vínculo financeiro, manutenção preventiva, cofre doméstico e prestadores.
5. **Planos (`/planos`):** ideias de passeios, viagens completas (roteiro, mala, orçamento), receitas (ingredientes -> mercado) e estante cultural.
6. **Agenda (`/agenda`):** calendário unificado, datas importantes com contagem regressiva e ponte para presentes, lembretes e check-in de domingo.

## 3. Personalização e Pontes entre Folhas
- **Personalização (`/modal/customize`):** título do app, subtítulo, rótulo do casal, nomes de todas as abas/sub-abas/seções, listas editáveis (corredores, cômodos, grupos de compras, especialidades, tipos de mídia), estilo de papel (`dots`/`lined`/`plain`) e paleta de destaque (`cherry`/`matcha`/`peony`/`warm`).
- **Pontes integradas:**
  - `P1`: checkout do mercado ou item de "Precisamos" abre lançamento financeiro pré-preenchido (`from_shopping_id`).
  - `P2`: conserto da casa abre lançamento financeiro pré-preenchido (`from_repair_id`).
  - `P3`: data importante gera ideia de presente em Compras.
  - `P4`: receita envia ingredientes diretamente para o mercado.
  - `P5`: ideia de passeio agenda evento na Agenda.
  - `P6`: anexos de nota fiscal/garantia alimentam alertas locais de vencimento.

## 4. Regras de Negócio Principais

| Regra | Comportamento |
|---|---|
| **Dinheiro exato (`Decimal`)** | Parsing BR/EN seguro (`parse_brl_amount`) com `ROUND_HALF_UP`; rejeita negativos, notação científica, `NaN` e `Inf`. |
| **Divisão do casal** | `proportional`, `equal` ou `custom`, global ou mensalizada (`month_settings`), com override opcional por lançamento (`split_override_p1_pct`) e política para renda conjunta (`couple_income_policy`). |
| **Metas `%` e objetivos** | `categories.target_pct` + `settings.goals_target_pct <= 100%` em todas as rotas. Objetivos marcados como guardados ficam travados (`422`) até desmarcar. |
| **Fechamento e Undo** | Meses fechados recebem selo imutável até reabertura explícita. Exclusões e marcações rápidas suportam toast Undo / `Ctrl+Z`. |
| **Privacidade e segurança** | 100% offline, PIN local opcional (`scrypt` + HMAC cookie), CSRF/Origin estrito, LAN liberada somente por `FINANCAS_ALLOW_LAN=1`, backup `.nfbackup` AES-GCM e `.zip` com anexos. |
| **Simulador sem efeitos colaterais** | `/simulator/run` calcula cenários em memória sem gravar no banco de dados. |

## 5. Fora de Escopo
- Sincronização em nuvem, contas multi-tenant ou telemetria externa.
- Open Finance / credenciais bancárias salvas no app.
- Build step JavaScript ou dependências Node.js.
