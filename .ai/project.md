# Project

## Name
Aurora Command Center

## Purpose
Personal daily command center: 16 themed AI agents perform morning briefing, analyzing projects, tasks, sales, marketing, code, infra and security. Aurora consolidates top 3 priorities. Voice operation supported.

## System Type
Local web application (not SaaS). Single user + optional family/team via RBAC. Runs entirely on Docker on personal machine.

## Main Stack
- Backend: Python 3.12 + FastAPI + SQLAlchemy async + Alembic
- Frontend: React 18 + Vite + TypeScript + Tailwind CSS + Framer Motion
- Database: PostgreSQL 16
- LLM: OpenRouter (default) / Anthropic Claude (fallback)
- Voice: Kokoro local (pf_dora) + edge-tts (Microsoft, fallback) / Web Speech API (natural voices only)
- Container: Docker Compose

## Secondary Stack
- pytest + pytest-asyncio (backend tests)
- vitest + Testing Library (frontend tests)
- nginx (frontend production server)
- Playwright (optional browser automation)
- Obsidian (optional knowledge base integration)

## Modules
| Module | Path | Responsibility |
|--------|------|----------------|
| Auth/RBAC | `backend/app/services/auth.py` | JWT, roles, permissions |
| Chief Agent | `backend/app/services/chief_agent.py` | Orchestrates 16 agents |
| Agent Runtime | `backend/app/services/agent_runtime.py` | LLM execution per agent |
| Briefing | `backend/app/services/briefing.py` | Daily briefing SSE flow |
| LLM Gateway | `backend/app/services/llm.py` | OpenRouter/Anthropic routing + cache |
| Memory | `backend/app/services/memory_conclave.py` | Inter-agent shared memory |
| Security Guard | `backend/app/services/security_guard.py` | Input validation |
| Agent Registry | `backend/app/services/agent_registry.py` | Agent definitions |
| Agent Identity | `backend/app/services/agent_identity.py` | Persona per agent |
| Prompt Builder | `backend/app/services/prompt_builder.py` | Context assembly |
| Report Generator | `backend/app/services/report_generator.py` | Markdown reports |
| Browser Automation | `backend/app/services/browser_automation.py` | Playwright (optional) |
| Desktop Automation | `backend/app/services/desktop_automation.py` | Native desktop (optional) |
| Obsidian KB | `backend/app/services/obsidian_kb.py` | Vault integration (optional) |
| TTS | `backend/app/services/tts_engine.py` | engine router: Kokoro (`tts_kokoro.py`) + edge-tts (`tts_edge.py`) fallback |
| Performance | `backend/app/services/performance.py` | System metrics |

## Users or Actors
- **Owner** — full RBAC access, runs briefing, manages agents and tasks
- **Family/Team** — restricted access (optional, RBAC-controlled)

## Business Context
Personal productivity system. Owner gets a structured daily briefing to prioritize work. No external users. No payment processing. No PII beyond owner credentials.

## Technical Context
- LLM costs incurred via OpenRouter or Anthropic API — cache enabled by default (TTL configurable)
- Kokoro is local/offline; edge-tts (fallback) is free but online — spoken text is sent to Microsoft
- Browser/desktop automation opt-in — disabled by default (safety)
- Obsidian integration optional — disabled by default
- All reports stored as markdown in `storage/reports/`

## Current Status
Backend fully implemented (16 agents, auth, briefing, memories, knowledge, automations, performance). Frontend SPA implemented. Docker Compose production-ready.

## Notes
- Decision Records: `docs/adr/` (6 ADRs)
- Product Spec: `docs/reference/PRODUCT_SPEC.md`
- Agent personas: `docs/reference/agents/` (16 files)
- Architecture: `docs/reference/ARCHITECTURE.md`
