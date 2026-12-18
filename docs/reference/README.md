# Aurora Command Center

Projeto base em Markdown para criar uma **interface web local multiagentes**, inspirada no conceito de **Aurora** e na arquitetura de execução por etapas do **Jork**.

Este projeto é pessoal, local e independente.

Ele não faz parte do Magnet AI, InfraVision, ARS Digital ou qualquer outro sistema existente.

## Objetivo

Criar uma central web local onde o usuário possa iniciar um briefing diário com o Aurora e visualizar agentes especializados, cada um com nome, cor, função, status e relatório.

Exemplo de uso:

```txt
Usuário: Olá Aurora, o que temos hoje?

Aurora:
Iniciando Conselho Diário.

Bússola:
Resumo estratégico.

Atlas:
Projetos e pendências.

Pilar:
Arquitetura e engenharia.

Crivo:
Testes e riscos.

Farol:
Marketing e inteligência comercial.

Eco:
Redes sociais e conteúdo.

Aurora:
Consolidação final com prioridades do dia.
```

## Estrutura principal

```txt
aurora-command-center/
  README.md
  CODEX_MASTER_PROMPT.md
  CLAUDE_CODE_MASTER_PROMPT.md
  IMPLEMENTATION_PLAN.md
  PRODUCT_SPEC.md
  ARCHITECTURE.md
  UI_CONCEPT.md
  AGENTS.md
  AGENT_ROSTER.md
  WORKFLOWS.md
  TOOL_USE_ENGINE.md
  SECURITY.md
  ROADMAP.md
  nucleus/
  agents/
  workflows/
  docs/
  configs/
  memory/
  projects/
  tasks/
  reports/
```

## Stack sugerida

Frontend:

```txt
React
TypeScript
Vite
Tailwind CSS
Framer Motion
Lucide React
shadcn/ui opcional
```

Backend local:

```txt
Node.js
Fastify ou Express
SQLite
Prisma opcional
```

Engine de agentes:

```txt
Orquestrador local
Tool-use loop
Execução por etapas
Verificação por etapa
Memória local em Markdown/JSON
```

## Primeira versão

A primeira versão deve entregar:

- interface web local;
- cards dos agentes;
- timeline do briefing;
- 16 agentes com nomes originais;
- projetos iniciais;
- tarefas iniciais;
- relatório diário;
- geração de prompt para Codex/Claude Code;
- regras de segurança;
- estrutura preparada para integrações futuras.
