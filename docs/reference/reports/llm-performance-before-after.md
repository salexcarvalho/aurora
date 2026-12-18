# LLM Performance — Relatorio Antes/Depois

Data: 2026-06-11

## Objetivo

Reduzir latencia do Aurora sem reduzir a qualidade das respostas dos agentes.

## Baseline auditado

| Area | Antes |
| --- | --- |
| Tempo por agente | Existia parcialmente via `briefing_messages.duration_ms`, sem relatorio consolidado. |
| Tempo por ferramenta | Sem metrica central para ferramentas operacionais. |
| Tempo por modelo | Sem metrica por modelo/operacao no wrapper LLM. |
| Tokens | Sem estimativa de tokens por chamada. |
| Contexto enviado | `DayContext.as_text` reunia contexto sem orcamento central. |
| Cache | Ausente para chamadas LLM. |
| Streaming | SSE por agente ja existia. |
| Roteamento | Chief Agent ja reduzia agentes chamados quando havia alvo claro. |

## Depois da implementacao

| Area | Depois |
| --- | --- |
| Tempo por agente | `GET /api/performance/report` agrega tempos por agente a partir do historico de briefing. |
| Tempo por ferramenta | Ferramentas operacionais registram `tool_id`, duracao e status. |
| Tempo por modelo | `llm.complete` e `llm.describe_image` registram modelo, operacao, duracao e sucesso. |
| Tokens | Entrada/saida sao estimadas por chamada para comparar consumo relativo. |
| Contexto enviado | Projetos, tarefas, metas e memorias seguem limites configuraveis e prioridade antes de truncar. |
| Cache | Cache exato com TTL e LRU para prompts identicos. |
| Streaming | Mantido para nao prejudicar percepcao de velocidade. |
| Roteamento | Mantido no Chief Agent; tarefas direcionadas evitam acionar agentes sem responsabilidade. |

## Configuracao aplicada

```env
OPENROUTER_CHIEF_MODEL=openai/gpt-5
OPENROUTER_AGENT_MODEL=openai/gpt-5-mini
OPENROUTER_CONSOLIDATION_MODEL=openai/gpt-5
PROMPT_CONTEXT_PROJECT_LIMIT=8
PROMPT_CONTEXT_TASK_LIMIT=12
PROMPT_CONTEXT_GOAL_LIMIT=6
PROMPT_CONTEXT_MEMORY_LIMIT=8
PROMPT_CONTEXT_MAX_CHARS=9000
LLM_CACHE_ENABLED=true
LLM_CACHE_TTL_SECONDS=600
LLM_CACHE_MAX_ENTRIES=512
```

## Impacto esperado

| Otimizacao | Impacto esperado | Garantia de qualidade |
| --- | --- | --- |
| Cache exato | Reduz latencia em repeticoes identicas. | Nao reutiliza resposta para prompt diferente. |
| Orcamento de contexto | Reduz tokens e tempo de inferencia. | Prioridade preserva itens importantes antes do corte. |
| Metricas por modelo | Mostra onde GPT 5 ou GPT 5 Mini esta custando mais tempo. | Nao troca modelo automaticamente. |
| Metricas por ferramenta | Identifica gargalos externos sem mexer no prompt. | Apenas observa e registra execucoes. |
| Roteamento por Chief Agent | Evita chamadas redundantes a agentes sem tarefa. | Agente alvo continua respondendo quando solicitado. |

## Como medir

1. Reiniciar metricas: `POST /api/performance/metrics/reset`.
2. Executar fluxos reais: briefing diario, pergunta direcionada a agente e ferramenta operacional.
3. Consultar: `GET /api/performance/report`.
4. Comparar:
   - `current.llm.by_model[].avg_ms`
   - `current.llm.cache.hit_rate`
   - `current.llm.tokens.avg_context_chars`
   - `current.tools.by_tool[].avg_ms`
   - `current.agents[].avg_ms`

## Observacoes

As metricas atuais ficam em memoria e reiniciam junto com o backend. Para evolucao, o proximo passo e persistir eventos de performance em tabela propria e gerar series temporais por dia/projeto/agente.
