# Spec 13 — Chief Agent

O Chief Agent é o Aurora como ponto único de entrada para o sistema multiagente. Nenhum especialista deve ser chamado diretamente pelo backend sem passar pelo plano do Chief.

## Ciclo Obrigatório

Antes de qualquer tarefa, o Chief executa:

1. recuperar memória;
2. identificar objetivo;
3. selecionar agentes;
4. distribuir tarefas e política de contexto;
5. consolidar respostas quando o objetivo exigir;
6. atualizar memória.

## Implementação

- `agent_identity.py`: aliases e resolução robusta de nomes.
- `chief_agent.py`: planejamento, task routing, priority management e conflict resolution.
- `briefing.py`: executor dos turnos selecionados pelo Chief.

## Roteamento

Prioridade de decisão:

1. `target_agent_id` explícito e disponível;
2. agente citado no comando por alias específico;
3. donos de tarefas abertas em pedidos de feedback/status;
4. todos os especialistas habilitados em briefing diário amplo.

Conflitos são registrados no plano, mas não derrubam a execução. Quando múltiplos agentes são citados, o Chief executa todos em ordem de prioridade calculada.

## Prioridade

Tarefas `high`, `medium` e `low` recebem pesos diferentes. Em rodadas de tarefas, agentes com tarefas mais críticas respondem primeiro. Em briefing amplo, a ordem estável do roster é preservada.

## Memória

Cada plano vira uma memória `chief_plan` com:

- objetivo detectado;
- agentes selecionados;
- conflitos;
- política de contexto;
- decisão de consolidação;
- comando original.

Essa memória também é exportada para o Obsidian pela integração de conhecimento.
