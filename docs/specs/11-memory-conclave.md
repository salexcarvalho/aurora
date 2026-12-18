# Spec 11 — Memory Conclave

O Memory Conclave é a arquitetura de memória dos agentes do Aurora. Ele fica em `backend/app/services/memory_conclave.py` e usa PostgreSQL via `agent_memories`, sem dependência de vector store nesta fase.

## Camadas

| Camada | Persistência | Origem | Uso |
|---|---:|---|---|
| `short_term` | não | histórico recente enviado pelo cliente | evitar repetição e manter continuidade da conversa atual |
| `working` | sim/virtual | tarefas/projetos abertos | foco operacional imediato |
| `long_term` | sim | eventos importantes, riscos, tarefas concluídas | continuidade entre dias |
| `project` | sim | criação/atualização de projetos e tarefas | lembrar estado por projeto |
| `user` | sim | memórias manuais ou futuras preferências inferidas | personalização do usuário |
| `agent` | sim | tarefas atribuídas e briefings úteis | contexto específico de cada agente |

## Recuperação

`retrieve_for_agent` recebe agente, comando, histórico e `DayContext`. A consulta combina:

- escopo global;
- memórias do agente ativo;
- memórias do usuário autenticado;
- memórias dos projetos visíveis no contexto filtrado;
- memória virtual de curto prazo;
- memória operacional virtual do turno.

O ranking usa peso por tipo, importância, similaridade textual leve, número de acessos e limite `AGENT_CONTEXT_MEMORY_LIMIT`. A seleção incrementa `access_count` e `last_accessed_at`.

## Formação Automática

- `record_task_memory`: cria/atualiza `agent`, `working`, `project` e `long_term` quando aplicável.
- `record_project_memory`: cria/atualiza `project`.
- `record_briefing_memory`: cria `agent`; para `Atenção`/`Crítico`, cria também `long_term`.

As rotas de tarefas/projetos e o briefing chamam esses mecanismos automaticamente.

## Compressão e Deduplicação

Cada memória recebe:

- `summary`: versão compacta determinística;
- `fingerprint`: hash normalizado para dedupe;
- `tokens_estimate`: estimativa local para orçamento de contexto;
- `compressed_count`: histórico de compactações/mesclas.

`POST /api/memories/conclave/compress` recalcula resumos, atualiza fingerprints, desativa duplicatas mantendo a memória de maior importância e remove do contexto memórias expiradas ou órfãs de tarefas/projetos/mensagens que não existem mais.

## Trade-off Atual

A recuperação usa scoring textual em PostgreSQL por simplicidade, velocidade e testabilidade. O contrato já separa `memory_type`, `scope`, `source_type`, `source_id` e `fingerprint`, então a próxima evolução pode trocar o scoring por embeddings/pgvector sem alterar o fluxo do briefing.
