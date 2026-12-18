# Architecture

## Overview
Three-tier local application: React SPA → FastAPI async backend → PostgreSQL. LLM calls routed through gateway service. SSE for real-time briefing streaming. JWT auth with RBAC.

## Layers
```
Browser (React SPA)
    ↓ HTTP/SSE (nginx proxy → :8091)
FastAPI (async handlers)
    ↓ SQLAlchemy async
PostgreSQL
    ↓ (optional)
OpenRouter / Anthropic API
    ↓ (optional)
kokoro (local TTS) → edge-tts (fallback, Microsoft neural voices, online)
```

## Folder Structure
```
backend/app/
├── main.py              FastAPI app, router registration, startup hooks
├── config.py            Pydantic-settings config (env vars)
├── db.py                AsyncSession factory (SessionLocal)
├── models/__init__.py   SQLAlchemy ORM models
├── schemas/__init__.py  Pydantic v2 schemas
├── routers/             One file per API domain
├── services/            Business logic, LLM integration, agent engine
└── seed/                DB seed (16 agents, sample data)
```

## Data Flow — Daily Briefing
1. Frontend calls `POST /api/briefing` with SSE enabled
2. `briefing.py` starts SSE stream, calls `chief_agent.py`
3. `chief_agent.py` fetches context (projects, tasks, memories) via `prompt_builder.py`
4. 16 agent coroutines launched in parallel via `agent_runtime.py`
5. Each agent calls `llm.py` → OpenRouter/Anthropic
6. Responses cached in `memory_conclave.py` (inter-agent shared memory)
7. Aurora consolidates top 3 priorities
8. SSE events streamed to frontend as each agent completes
9. Final report saved to `storage/reports/` via `report_generator.py`

## API Flow
- All routes prefixed `/api`
- Auth: `/api/auth/login`, `/api/auth/refresh`, `/api/auth/logout`
- Protected: `Depends(require_permission("domain.*"))`
- Health: `/api/health` (no auth)
- Docs: `http://localhost:8091/docs` (Swagger)

## Frontend Flow
- SPA at `http://localhost:56173`
- React Router for page navigation
- React Query for server state (agents, projects, tasks, briefings)
- Framer Motion for animations
- SSE consumer for briefing stream
- JWT stored in memory + HTTP-only refresh cookie

## Database
- PostgreSQL 16
- Managed by Alembic migrations in `backend/migrations/`
- Tables: users, roles, permissions, agents, projects, tasks, briefings, reports, memories, automations
- AsyncSession with explicit transactions

## Authentication
- Access token: JWT (short TTL, in-memory)
- Refresh token: HTTP-only cookie (long TTL)
- Bootstrap: `AUTH_BOOTSTRAP_EMAIL` + `AUTH_BOOTSTRAP_PASSWORD` env vars create owner on startup
- RBAC: permission strings like `"agents.*"`, `"tasks.write"`, `"reports.*"`

## Authorization
- FastAPI dependency `require_permission("scope")` on all protected routers
- Role → Permission mapping in `auth.py`
- `ensure_roles_and_permissions()` runs on startup to seed roles

## External Integrations
| Integration | Required | Config |
|-------------|----------|--------|
| OpenRouter | Yes (default LLM) | `OPENROUTER_API_KEY` |
| Anthropic | Optional | `ANTHROPIC_API_KEY` |
| Kokoro (local voice, container) | Yes (voice) | `AURORA_TTS_ENGINE`, `AURORA_TTS_KOKORO_URL`, `AURORA_TTS_KOKORO_VOICE` |
| edge-tts (fallback voice) | Fallback | `AURORA_TTS_VOICE`, `AURORA_TTS_TIMEOUT_SECONDS` |
| Playwright | Optional | `BROWSER_AUTOMATION_ENABLED=true` |
| Obsidian | Optional | `OBSIDIAN_ENABLED=true`, `OBSIDIAN_VAULT_DIR` |

## Background Jobs
- None currently — briefing is triggered by user request
- Agent parallel execution via `asyncio.gather()` in chief_agent

## File Storage
- Reports: `storage/reports/*.md` (mounted Docker volume)
- Obsidian vault: `storage/obsidian/` (optional, mounted)

## Deployment Architecture
- Docker Compose: 3 services (db, backend, frontend)
- nginx serves SPA and proxies `/api` → backend:8091
- PostgreSQL data persisted in named volume `jarvis_pgdata`
- No cloud deployment — local only by design

## Risks
- LLM API costs accumulate if briefing runs frequently — cache mitigates
- Browser/desktop automation requires headless display — disabled by default
- Obsidian vault sync not real-time — eventual consistency only
- No rate limiting on briefing endpoint — manual use only, not a concern

## Open Questions
- Frontend test coverage incomplete (vitest configured but limited tests)
- Obsidian KB sync strategy not fully defined
- Performance metrics collection scope TBD
