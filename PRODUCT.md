# PRODUCT.md

## 1. Visão do Produto
**Nossas Finanças** é um caderno visual de planejamento financeiro mensal feito para um **casal** usar lado a lado em uma única página, 100% local e offline, sem planilhas confusas, sem jargão bancário e sem cadastro ou nuvem.

A pergunta central que o aplicativo responde em segundos é:
> *"Quanto entra para cada um de nós neste mês, para onde cada percentual e fatura estão indo, quem pagou o quê, quanto queremos guardar e, no fim das contas, quanto sobra livre no bolso de cada um?"*

## 2. Escopo Funcional (6 Seções em Página Única)

1. **Canvas de Fluxo (`#canvas`) + Conta no Bolso e Acerto Rápido (`#sobra-individual`):** rendas por parceiro e conjuntas, hub central com divisão mensalizada ou global, resumo de cartões, despesas agrupadas por categoria (filtráveis por macrocategoria), objetivos do mês, sobra livre, recibos passo a passo e acerto rápido entre os parceiros baseado em `paid_by`.
2. **Categorias e Macrocategorias (`#categorias`):** gestão completa com criação, edição, reordenação (`sort_order`), renomeio propagado, exclusão segura e limite de `100%` validado no servidor em todas as rotas.
3. **Objetivos do Casal (`#objetivos`):** metas de médio e longo prazo com barra dupla, estimativa de prazo, cálculo de ritmo necessário até `due_month`, override mensal com botão **Voltar ao padrão** e trava em meses já marcados como guardados.
4. **Caderno de Cortes e Ideias (`#notas`):** checklist independente (`Cortar`, `Revisar`, `Ideia`) com edição inline, confirmação ao excluir, conversão para gasto ou objetivo e bloco pautado livre protegido contra perda de rascunho.
5. **Evolução Mês a Mês (`#historico`):** gráfico de barras SVG inline de `6` ou `12` meses e comparativo de variação em `R$` e `%` com o mês anterior.
6. **Calendário Mensal (`#calendario`):** grade acessível `Dom` a `Sáb`, filtros combinados (tipo, responsável, macrocategoria, status, cartão e busca textual), painel lateral do dia filtrado e próximos pendentes.

## 3. Regras de Negócio Atualizadas

| Regra | Comportamento |
|---|---|
| **Formatos monetários (`Decimal`)** | Aceita `1.500`, `1.500,50`, `1,500.50`, `1500,50`, `1500.5`, `R$ 300,25`; rejeita notação científica (`1e3`), negativos e formatos inválidos. |
| **Valor variável por mês** | `entry_months.actual_amount` sobrepõe `entries.amount` apenas naquele mês, preservando meses passados e futuros. |
| **Cartão e parcelas (`Nx`)** | Compras com `installment_total >= 2` ativam recorrência e definem automaticamente `end_month = shift_month(start_month, N - 1)`, exibindo `i/N`. |
| **Divisão por mês** | `month_settings` guarda exceções de `split_mode`/`custom_p1_pct` para meses específicos; sem exceção, herda `settings`. |
| **Acerto rápido do casal** | Calcula a diferença entre o que cada parceiro efetivamente pagou em despesas compartilhadas (`owner='couple'`, `is_done=1`, `paid_by in ('p1','p2')`) e sua cota justa conforme a regra do mês. |
| **Recorrência e `end_month`** | Exclusão oferece `Só neste mês`, `Daqui para frente` (quando `start_month < month`) e `Excluir tudo`. Editar `end_month` em branco reabre a recorrência; `end_month < start_month` é bloqueado com `422`. |
| **Snapshot e trava de objetivos** | Ao marcar guardado em um mês, o aporte é congelado e bloqueado contra edição direta (`422`) até que o usuário desmarque. |
| **Metas `%` globais** | Fonte única em `categories.target_pct` + `settings.goals_target_pct`, com teto `<= 100%` validado em todas as rotas. Soma de `macro_categories.target_pct` também respeita `<= 100%`. |
| **Caderno livre** | 100% independente do saldo oficial; checklist e bloco pautado têm alvos HTMX separados. |
| **Backup e exportação** | JSON completo restaurável de forma transacional (com snapshot automático pré-restauração) e CSV UTF-8 BOM sanitizado contra *formula injection*. |

## 4. Fora de Escopo
- Autenticação multi-usuário ou sincronização em nuvem (foco local e privado).
- Integração bancária automática / Open Finance.
- Build step externo JavaScript.
