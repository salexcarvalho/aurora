# Spec 12 — Obsidian Knowledge Base

O Obsidian é o cérebro permanente do Aurora. Ele guarda conhecimento em Markdown humano e navegável, enquanto a Memory Conclave continua sendo o índice operacional para recuperação rápida durante briefing, chat e execução dos agentes.

## Vault

O vault padrão fica em `storage/obsidian` e é configurável por `OBSIDIAN_VAULT_DIR`. A estrutura é criada automaticamente:

- `Projects`
- `Clients`
- `Meetings`
- `Knowledge`
- `Automations`
- `Prompts`
- `Reports`
- `Agents`
- `Memories`

Cada nota recebe frontmatter com `jarvis_id`, `jarvis_type`, `title`, `updated_at` e metadados específicos quando existirem, como `agent_id`, `project_id`, `memory_id`, `report_id`, `tags`, `scope` e `memory_type`.

## Antiduplicação

A ponte de identidade é:

- `jarvis_id` no frontmatter para notas geradas ou controladas pelo Aurora.
- `metadata_json.obsidian_path` em `agent_memories` para manter a mesma nota ao exportar novamente.
- `source_type=obsidian` e `source_id=<path>` para memórias importadas do vault.

Com isso, uma memória importada de `Memories/` passa a atualizar a mesma nota em exportações futuras, sem criar uma segunda cópia.

## Capacidades dos agentes

Os agentes acessam o conhecimento via `/api/knowledge` com permissão `knowledge.*`:

- ler notas
- criar notas
- atualizar notas
- criar backlinks
- gerar resumos curtos
- sincronizar Memory Conclave, Obsidian, agentes, projetos e relatórios

## Sincronização

Eventos que exportam automaticamente para o vault:

- criação/edição de memórias
- criação/edição de tarefas
- criação/edição de projetos
- mensagens úteis do briefing
- relatórios gerados

O endpoint `POST /api/knowledge/vault/sync` executa uma sincronização completa:

1. importa notas de `Memories/` com `jarvis_type: memory` para a Memory Conclave;
2. exporta projetos, agentes, relatórios recentes e memórias ativas;
3. mantém backlinks e metadados suficientes para navegação no Obsidian.

## Busca e resumo

A busca combina filtros por pasta, agente e projeto com pontuação textual leve. Quando a consulta é um nome ou termo normalmente ignorado pelo scorer, o serviço usa fallback por substring normalizada para não perder notas como “Aurora”, “Bússola” ou “Eco”.

Resumos usam compressão local determinística, sem chamada obrigatória a LLM.
