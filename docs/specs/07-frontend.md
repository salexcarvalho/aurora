# Spec 07 — Frontend (React)

Fonte: `docs/reference/UI_CONCEPT.md`, `IMPLEMENTATION_PLAN.md` (Fase 2). Stack no ADR 0005.

## Telas (React Router)

| Rota | Tela | Conteúdo |
|---|---|---|
| `/` | **Dashboard** | Saudação "Olá Usuário", data/hora, status geral, atalhos, resumo de projetos/tarefas, grid dos 16 agentes. |
| `/briefing` | **Daily Briefing** | CommandInput + botão "Iniciar Conselho Diário" + timeline SSE + consolidação. |
| `/agents` | **Agents** | Lista detalhada dos 16 agentes (cor, papel, responsabilidades). |
| `/projects` | **Projects** | Lista + CRUD (status, prioridade, próxima ação). |
| `/tasks` | **Tasks** | Lista + criar/concluir + filtros (projeto, prioridade). |
| `/reports` | **Reports** | Histórico de briefings + ReportViewer (Markdown). |
| `/prompt-builder` | **Prompt Builder** | Formulário → PromptPreview (Codex/Claude Code). |
| `/settings` | **Settings** | SecurityNotice (regras visíveis) + toggle de agentes. |

## Componentes

`AgentCard`, `AgentAvatar`, `BriefingTimeline`, `CommandInput`, `DashboardHeader`, `ProjectCard`, `TaskPanel`, `StatusBadge`, `PriorityBadge`, `ReportViewer`, `PromptPreview`, `SecurityNotice`.

### AgentCard
Campos: nome, avatar/ícone (Lucide), cor, status (`StatusBadge`), papel, resumo, ações sugeridas (com selo de bloqueio quando aplicável), botões "Detalhar" e "Criar tarefa".

### BriefingTimeline
Consome o SSE de `GET /api/briefing/{id}/stream`. Cada evento `agent` adiciona um `AgentCard` com **entrada animada** (Framer Motion). Estados (de `UI_CONCEPT.md`): `idle → running → agent-speaking → completed | error`. Status "pulsa" enquanto `running`. Ao receber `consolidation`, mostra o bloco final do Aurora (top 3).

## Cores por agente

`src/data/agentColors.ts`: mapa `color` → classes Tailwind (gradiente/borda/texto), traduzindo a tabela de `UI_CONCEPT.md`. Ex.: `red-gold → from-red-600 to-amber-400`, `green → emerald`, `black-violet → from-neutral-900 to-violet-700`.

## Estado de servidor

TanStack Query para `agents`, `projects`, `tasks`, `reports` (cache + invalidação no CRUD). SSE do briefing é gerenciado por hook próprio (`useBriefingStream`), não pelo Query.

## Estética

"Sala de comando futurista": dark mode, acentos neon por agente, tipografia técnica, grid responsivo. Animações: entrada sequencial dos cards, timeline progressiva, status pulsando.

## Testes (Vitest + Testing Library)

- `AgentCard` renderiza status/cor/ações e dispara "Criar tarefa".
- `BriefingTimeline` processa eventos SSE mockados em ordem.
- Formulários de Projects/Tasks validam e chamam a API (mock).
