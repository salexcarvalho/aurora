# AGENTS.md — Aurora Command Center

## Project Overview

**Name:** Aurora Command Center
**Type:** Local personal command center (not SaaS)
**Objective:** Daily briefing with 16 themed AI agents that analyze projects, tasks, sales, marketing, code, infra and security. Aurora consolidates top 3 daily priorities. Full voice operation supported.

**Main Stack:**
- Frontend: React 18 + Vite + TypeScript + Tailwind CSS + Framer Motion
- Backend: Python 3.12 + FastAPI + SQLAlchemy async + Alembic
- Database: PostgreSQL 16
- LLM: OpenRouter (default) / Anthropic Claude (optional)
- Voice: Kokoro local (pf_dora) with edge-tts (Microsoft) as fallback / Web Speech API (natural voices only)
- Container: Docker Compose (4 services: db, kokoro, backend, frontend)
- Auth: JWT + RBAC + HTTP-only refresh tokens

**16 Domain Agents:**
1. Aurora — Chief Orchestrator
2. Bússola — Strategy
3. Atlas — Projects
4. Pilar — Software Architecture
5. Crivo — Testing & QA
6. Farol — Marketing
7. Eco — Social Media
8. Cume — Career & Deliveries
9. Alicerce — Infrastructure & DevOps
10. Sentinela — Security
11. Vigia — Research & Trends
12. Acervo — Memory & Documentation
13. Lume — Innovation & UX
14. Sonda — Debug & Troubleshooting
15. Órbita — Communication & Follow-up
16. Engrenagem — Small Automations

**Modules:**
- `backend/app/routers/` — 14 API routers (agents, auth, automations, briefing, health, knowledge, memories, performance, projects, prompts, reports, tasks, tts)
- `backend/app/services/` — 15+ services (agent_runtime, chief_agent, memory_conclave, obsidian_kb, browser_automation, llm, briefing, etc.)
- `backend/migrations/` — Alembic migrations
- `frontend/src/` — React SPA
- `storage/` — reports (markdown), optional Obsidian vault

**Critical Areas:**
- `backend/app/services/chief_agent.py` — orchestrates agent chain
- `backend/app/services/agent_runtime.py` — LLM execution per agent
- `backend/app/services/briefing.py` — daily briefing flow (SSE streaming)
- `backend/app/services/auth.py` — JWT + RBAC enforcement
- `backend/app/services/security_guard.py` — input validation/guardrails
- `backend/app/services/memory_conclave.py` — inter-agent memory
- `backend/migrations/` — schema changes require rollback plan

---

## Universal Agent Rules

1. Analyze before modifying. Read `CLAUDE.md` and `.ai/context.md` first.
2. Never delete files without explicit authorization.
3. Never expose secrets, tokens, or credentials in any output.
4. Never alter production code without understanding impact.
5. Always validate commands against real project scripts.
6. Always preserve existing patterns (async SQLAlchemy, Pydantic v2, FastAPI DI).
7. Always record relevant decisions in `.ai/decisions.md`.
8. Always suggest tests when modifying logic.
9. Always evaluate security on endpoints, inputs, auth and permissions.
10. Always check impact on DB schema, API contracts, frontend and deploy.
11. LLM calls go through `backend/app/services/llm.py` — never bypass.
12. Agent identity defined in `backend/app/services/agent_identity.py` — never hard-code.
13. Browser/desktop automation is opt-in — default to safe fallback (503 + open-tab).

---

## How to Navigate This Project

```
aurora/
├── backend/app/
│   ├── routers/          API endpoints
│   ├── services/         Business logic & LLM integration
│   ├── models/           SQLAlchemy ORM models
│   ├── schemas/          Pydantic v2 schemas
│   └── seed/             DB seed (16 agents)
├── frontend/src/         React SPA
├── docs/
│   ├── adr/              Architecture Decision Records (6)
│   ├── reference/        Product specs, architecture, agent personas
│   └── specs/            Feature specifications
├── .ai/                  Shared neutral context for all agents
├── agents/               Specialized agent role definitions
├── specs/                Feature spec templates
├── prompts/              Reusable agent prompts
├── sessions/             Work session logs
└── results/              Validation & audit results
```

---

## Allowed Changes

- Add new routers/services following existing patterns
- Add Alembic migrations (with rollback)
- Add React components in `frontend/src/`
- Add tests in `backend/tests/` or `frontend/`
- Update `.env.example` (keys only, no values)
- Update documentation in `docs/`, `.ai/`, `specs/`
- Add agents to `agents/` or update `docs/reference/agents/`

## Restricted Changes (require confirmation)

- Schema migrations touching existing columns
- Changes to `backend/app/services/auth.py` or RBAC permissions
- Changes to `backend/app/services/security_guard.py`
- Changes to `backend/app/services/chief_agent.py` (affects all briefings)
- Changes to `docker-compose.yml` ports or volumes
- Changes to LLM provider routing (`backend/app/services/llm.py`)
- Any file that could expose secrets or break JWT auth

---

## Common Commands

```bash
# Docker (recommended)
docker compose up -d --build          # start all services
docker compose down                    # stop all
docker compose logs -f backend         # tail backend logs
docker compose logs -f frontend        # tail frontend logs
docker compose exec backend alembic current   # check migration state

# Backend (local dev)
cd backend
source ../.venv/bin/activate           # or python -m venv .venv
pip install -e ".[dev]"
uvicorn app.main:app --reload --port 8091

# Migrations
cd backend
alembic upgrade head                   # apply migrations
alembic revision --autogenerate -m "description"  # new migration

# Tests (backend)
cd backend
pytest                                 # all tests (no LLM)
pytest -m llm                          # LLM integration tests (requires API key)
pytest --cov=app --cov-report=term-missing

# Frontend
cd frontend
npm install
npm run dev                            # dev server (http://localhost:5173)
npm run build
npm run test                           # vitest run

# Seed DB
cd backend
python -m app.seed.seed
```

---

## Workflow

1. **Understand** — Read context, identify impacted files
2. **Plan** — Outline changes, assess risks
3. **Implement** — Small, traceable changes
4. **Validate** — Run tests, lint, check API contracts
5. **Document** — Update docs, decisions, specs as needed
6. **Report** — Record in `results/` if significant

---

## Required Final Checklist

- [ ] Code analyzed and understood
- [ ] Impact assessed (DB, API, frontend, deploy)
- [ ] Tests considered / written
- [ ] Security considered
- [ ] Documentation updated
- [ ] No secrets exposed
- [ ] No critical files removed
- [ ] Result documented
