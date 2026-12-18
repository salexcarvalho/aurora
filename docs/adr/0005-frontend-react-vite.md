# ADR 0005 — Frontend React + Vite + Tailwind

- **Status:** Aceito
- **Data:** 2026-06-10
- **Decisores:** Usuário

## Contexto

A spec (`docs/reference/README.md`, `IMPLEMENTATION_PLAN.md`) já define a stack de frontend, e o usuário confirmou **React**.

## Decisão

Frontend em **React 18 + TypeScript + Vite**, com:

- **Tailwind CSS** — estilização e o tema "sala de comando futurista" + cores por agente (`docs/reference/UI_CONCEPT.md`).
- **Framer Motion** — animações de entrada dos cards, timeline progressiva, status pulsando.
- **Lucide React** — ícones.
- **TanStack Query** — cache/estado de servidor para projetos, tarefas, reports (CRUD do MVP 2).
- **React Router** — navegação entre as 8 telas.
- Cliente de API em `src/lib/api.ts`; tipos espelhando os schemas do backend.

## Consequências

- App de página única servido em dev por `npm run dev` (Vite), consumindo a API FastAPI via CORS.
- Cores dos agentes centralizadas em `src/data/agentColors.ts` (mapa `color` → classes Tailwind), traduzindo a tabela de `UI_CONCEPT.md`.
- Testes com Vitest + Testing Library nos componentes-chave (AgentCard, BriefingTimeline, formulários de CRUD).

## Alternativas consideradas

- **Next.js:** descartado — não há necessidade de SSR/rotas server para um app local.
- **shadcn/ui:** opcional (citado na spec); pode ser adotado pontualmente, mas não é obrigatório no MVP.
