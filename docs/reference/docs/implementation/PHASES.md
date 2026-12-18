# Implementation Plan — Execução no Codex ou Claude Code

## Objetivo

Criar um projeto local chamado `aurora-command-center`, com interface web e backend local para um sistema multiagentes pessoal.

## Fase 1 — Estrutura inicial

Criar projeto com:

```txt
web/
server/
engine/
tools/
nucleus/
reports/
configs/
docs/
```

## Fase 2 — Frontend

Criar interface web com:

- React;
- TypeScript;
- Vite;
- Tailwind;
- Framer Motion;
- Lucide React.

Telas:

```txt
Dashboard
Daily Briefing
Agents
Projects
Tasks
Reports
Settings
Prompt Builder
```

Componentes:

```txt
AgentCard
AgentAvatar
BriefingTimeline
CommandInput
DashboardHeader
ProjectCard
TaskPanel
StatusBadge
PriorityBadge
ReportViewer
PromptPreview
```

## Fase 3 — Backend local

Criar API local com Node.js.

Rotas mínimas:

```txt
GET /api/health
GET /api/agents
POST /api/briefing/run
GET /api/projects
POST /api/projects
GET /api/tasks
POST /api/tasks
PATCH /api/tasks/:id
GET /api/reports/daily
POST /api/prompts/codex
POST /api/prompts/claude-code
```

## Fase 4 — Engine de agentes

Criar engine com:

```txt
AuroraCore
AgentRouter
BriefingOrchestrator
ToolUseEngine
VerificationPipeline
SecurityGuard
ReportGenerator
```

## Fase 5 — Dados iniciais

Seedar:

- 16 agentes;
- projetos iniciais;
- tarefas iniciais;
- workflows;
- relatórios de exemplo.

## Fase 6 — Briefing diário

Fluxo:

1. usuário clica em "Iniciar Briefing";
2. Aurora Core inicia;
3. agentes respondem em sequência;
4. timeline mostra eventos;
5. resumo final é gerado;
6. tarefas sugeridas aparecem;
7. relatório diário é salvo em Markdown.

## Fase 7 — Prompt Builder

Criar gerador de prompt para:

- Codex;
- Claude Code.

Formato:

```txt
Contexto
Objetivo
Arquivos a analisar
Regras
Plano de implementação
Critérios de aceite
Testes
Como validar
```

## Fase 8 — Segurança

Implementar bloqueios/documentação para:

- comandos destrutivos;
- leitura de dados sensíveis;
- cookies;
- senhas;
- ações financeiras;
- envio automático;
- deploy/commit/push.

## Fase 9 — Documentação

Atualizar README com:

- instalação;
- execução;
- estrutura;
- comandos;
- uso diário;
- próximos passos.

## Critérios de aceite

A entrega estará concluída quando:

1. projeto iniciar localmente;
2. dashboard carregar;
3. briefing funcionar;
4. 16 agentes aparecerem;
5. timeline animada funcionar;
6. projetos e tarefas forem listados;
7. tarefa puder ser criada;
8. relatório diário for gerado;
9. prompt para Codex/Claude Code for gerado;
10. regras de segurança estiverem visíveis.
