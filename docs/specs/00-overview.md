# Spec 00 — Visão Geral

## Propósito

Central de comando **web local** e de **uso pessoal** (Usuário) onde o **Aurora** inicia um *briefing diário* e **16 agentes temáticos** apresentam relatórios sobre projetos, tarefas, vendas, renovações, marketing, redes sociais, código, infra e segurança. Ao final, o Aurora consolida as **top 3 prioridades** do dia.

Não é SaaS. Não integra contas externas. Não executa ações destrutivas sem confirmação.

## Escopo (MVP 1 + 2)

Inclui:

- Dashboard "sala de comando" com saudação, status e atalhos.
- Briefing diário animado com 16 agentes respondendo em timeline (LLM real).
- Consolidação final (top 3) pelo Aurora.
- CRUD persistido de **projetos** e **tarefas** (PostgreSQL).
- **Histórico de briefings** e **relatórios** salvos (DB + `storage/reports/*.md`).
- **Prompt Builder** para Codex / Claude Code.
- Regras de **segurança visíveis** + SecurityGuard ativo (Sentinela).

Não inclui (futuro — `docs/reference/ROADMAP.md` MVP 3+):

- Login em contas externas, automação de navegador, scraping, coleta de senha/cookie.
- Git/Docker/CSV inspectors reais, screen reading/OCR, automações com envio automático.

## Stack (ver ADRs)

- **Frontend:** React 18, TS, Vite, Tailwind, Framer Motion, Lucide, TanStack Query, React Router.
- **Backend:** Python 3.12, FastAPI, Pydantic v2, SQLAlchemy async, Alembic.
- **DB:** PostgreSQL 16 (Docker Compose).
- **LLM:** OpenRouter por padrão — `openai/gpt-5` (Chief Agent e consolidação), `openai/gpt-5-mini` (agentes especialistas). Anthropic permanece como provider compatível via env.

## Glossário

| Termo | Significado |
|---|---|
| **Briefing** | Execução completa: 16 agentes + consolidação Aurora, gerando um relatório. |
| **Agente** | Persona especializada (ex.: Pilar = arquitetura) com system prompt próprio. |
| **Consolidação** | Resumo final do Aurora com as top 3 prioridades. |
| **SecurityGuard** | Componente (Sentinela) que bloqueia ações destrutivas/sensíveis. |
| **Modo degradado** | Engine sem chave do provider ativo: respostas template determinísticas. |
| **Nucleus** | Memória/identidade local (SELF, GOALS, etc.) — fonte de contexto e seed. |

## Critérios de aceite globais

1. Projeto roda local (`docker compose up` + backend + frontend).
2. Dashboard carrega com saudação e 16 agentes.
3. Briefing funciona: 16 agentes em sequência + consolidação.
4. Timeline animada funciona (SSE).
5. Projetos e tarefas listados, criados e concluídos (persistidos no Postgres).
6. Relatório diário gerado (DB + arquivo `.md`).
7. Prompt Codex/Claude Code gerado.
8. Regras de segurança visíveis; SecurityGuard bloqueia ação destrutiva.
9. Testes passam; cobertura ≥80%.
