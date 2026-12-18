# Spec 14 — LLM Performance

Objetivo: reduzir latência do Aurora preservando qualidade.

## Métricas

O serviço `backend/app/services/performance.py` mantém métricas recentes em memória e drena eventos pendentes para `performance_metrics` quando há sessão de banco ativa:

- tempo por agente, a partir de `briefing_messages.duration_ms`;
- tempo por ferramenta operacional;
- tempo por modelo;
- operação (`complete`, `describe_image`);
- tokens estimados de entrada/saída;
- tamanho de contexto enviado;
- cache hit/miss.
- percentis P50/P95/P99 por agente, modelo e ferramenta.

Endpoint:

- `GET /api/performance/report`
- `POST /api/performance/metrics/reset`

O reset limpa tanto os buffers em memória quanto a tabela persistida.

## Otimizações

- Cache exato no `llm.complete`.
- Orçamento de contexto no `DayContext.as_text`.
- Ordenação por prioridade antes de truncar projetos/tarefas/metas/memórias.
- Reuso do Chief Agent para reduzir agentes chamados em tarefas direcionadas.
- SSE por agente preservado para percepção de resposta incremental.

## Modelos

Configuração sugerida com OpenRouter:

```bash
OPENROUTER_CHIEF_MODEL=openai/gpt-5
OPENROUTER_AGENT_MODEL=openai/gpt-5-mini
OPENROUTER_CONSOLIDATION_MODEL=openai/gpt-5
```

O Aurora não troca automaticamente para modelo menor em consolidação ou resposta crítica. O ganho primário vem de roteamento, cache e redução de contexto.

## Comparativo

O relatório expõe:

- `before`: estado auditado antes desta instrumentação;
- `after`: recursos ativados após a mudança;
- `current`: métricas recentes em memória, métricas persistidas e eventos drenados nesta chamada.

Métricas ainda pendentes em memória podem ser perdidas em restart abrupto, mas eventos já drenados para `performance_metrics` sobrevivem ao processo.
