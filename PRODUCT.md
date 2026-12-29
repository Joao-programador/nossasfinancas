# PRODUCT.md

## 1. Visão do Produto
**Nossas Finanças** é um caderno visual de planejamento financeiro mensal feito para um **casal** usar lado a lado em uma única página, sem planilhas confusas, sem jargão bancário e sem cadastro ou nuvem.

A pergunta central que o aplicativo responde em segundos é:
> *"Quanto entra para cada um de nós neste mês, para onde cada percentual está indo, o que queremos cortar ou guardar e, no fim das contas, quanto sobra livre no bolso de cada um?"*

## 2. Público e Contexto de Uso
- **Quem usa:** um casal planejando finanças mensais juntos em casa (no notebook ou celular).
- **Momento de uso:** planejamento no início do mês, conferência rápida de vencimentos no calendário e conversas abertas sobre cortes e objetivos.
- **Tom:** acolhedor, simples, honesto e direto em português brasileiro. Evita frieza corporativa e evita matemática escondida.

## 3. Escopo Funcional (5 Módulos em Página Única)

### 3.1 Canvas de Fluxo (`#canvas`) + Conta no Bolso (`#sobra-individual`)
- Exibe todas as fontes de renda agrupadas por parceiro (`p1`, `p2` e opcionalmente `couple`).
- Centraliza os totais e a regra de divisão no card **Resumo do casal**.
- Lista os destinos agrupados por categoria de gasto, o nó de **Objetivos do mês** e o saldo **Livre após objetivos**.
- Exibe os dois cartões passo a passo **Quanto sobra no bolso de cada um?** com aritmética explícita (`+`, `-`, `=`) e frase-resumo em português simples.

### 3.2 Categorias e Macrocategorias (`#categorias`)
- Espaço dedicado para observar todas as categorias, renomear, editar, mover entre macrocategorias e excluir com segurança.
- Começa sem nenhuma macrocategoria pré-criada para que o casal monte os próprios agrupamentos.
- Permite definir o `%` desejado da renda em cada macrocategoria (e opcionalmente em categorias menores), além de marcar uma macrocategoria para incluir os aportes mensais de **Objetivos**.

### 3.3 Objetivos do Casal (`#objetivos`)
- Acompanha metas de médio e longo prazo com valor alvo, saldo acumulado, aporte mensal padrão e prazo opcional.
- Permite ajustar o valor que vai **apenas em um mês específico** diretamente no card.
- Estimativa de meses restantes e mês previsto de conclusão com base no ritmo mensal atual.

### 3.4 Caderno de Cortes e Ideias (`#notas`)
- Planejamento nominal livre para registrar gastos que o casal pretende **cortar**, **revisar** ou **ideias** futuras, mesmo que ainda não tenham sido lançados no mês.
- Mostra a economia potencial estimada dos itens em aberto como informação paralela, **sem contaminar o saldo oficial**.
- Inclui um bloco de rascunho livre pautado para combinados e lembretes.

### 3.5 Calendário Mensal (`#calendario`)
- Visualização `Dom` a `Sáb` com entradas e saídas por dia, filtros rápidos e destaque do dia atual.
- Painel lateral do dia selecionado com criação rápida de lançamentos já pré-preenchidos para aquele dia.
- Lista dos próximos lançamentos pendentes do mês.

## 4. Regras de Negócio

| Regra | Comportamento |
|---|---|
| **Formatos monetários** | Aceita entrada em formato brasileiro (`1.500,50`, `1500,50`, `1500`, `R$ 300,25`) e exibe sempre em `R$ 0.000,00`. |
| **Divisão do casal** | `Proporcional`: calcula `renda_p1 / (renda_p1 + renda_p2)` (se ambos forem `0`, assume `50% / 50%`). `50/50`: divide igual. `Manual`: usa `settings.custom_p1_pct` (0 a 100%). |
| **Gastos e objetivos no bolso** | Cada parceiro arca com sua fatia dos gastos do casal + seus gastos individuais + sua fatia dos objetivos do casal + seus objetivos individuais. |
| **Renda conjunta** | Se houver lançamentos com `owner='couple'` e `kind='income'`, eles somam no total da casa e aparecem em nota explícita abaixo dos cartões individuais para que a soma feche centavo por centavo. |
| **Recorrência mensal** | Lançamentos com `is_recurring=1` aparecem em todos os meses a partir de `start_month` até `end_month` (ou indefinidamente). Exclusão oferece: `Só neste mês`, `Daqui para frente` ou `Excluir tudo`. |
| **Meses curtos** | Um lançamento com `due_day=31` é exibido no último dia válido do mês (ex.: dia `28` em fevereiro de 2027), sem desaparecer do calendário. |
| **Snapshot de objetivos** | Ao marcar um objetivo como guardado em um mês, o valor efetivo daquele mês é congelado em `goal_months.planned_amount`. Mudar `monthly_planned` depois não altera meses já marcados. |
| **Metas % globais** | Percentuais desejados por categoria, por macrocategoria e para objetivos valem para todos os meses e são convertidos em `R$` conforme a renda total do mês visualizado. Soma acima de `100%` no modal de `Metas %` é bloqueada com HTTP `422`. |
| **Renomeio e exclusão de categoria** | Renomear uma categoria atualiza todos os `entries` associados. Excluir uma categoria com lançamentos exige escolher uma categoria de destino (`move_to`). |
| **Excluir macrocategoria** | Nunca apaga categorias nem lançamentos: as categorias filhas voltam automaticamente para **Sem macrocategoria** (`macro_id = NULL`). |
| **Caderno livre** | Itens do `#notas` e `free_notes` são 100% independentes do cálculo de receitas, despesas, objetivos e bolsos. |

## 5. Fora de Escopo (por enquanto)
- Autenticação, multi-usuário ou sincronização em nuvem (o app é local e privado em `financas.db`).
- Integração bancária automática / Open Finance.
- Aplicativo mobile nativo ou build JavaScript/Node.js.
- Previsões automáticas com IA ou recomendações financeiras externas.
