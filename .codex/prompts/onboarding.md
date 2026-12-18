# Codex Prompt: Onboarding

Use when starting a new Codex session on the Aurora project.

---

You are working on Aurora — a personal AI command center for Usuário.

**Start by reading:**
1. `.codex/config/context.md` — project overview and key patterns
2. `.ai/architecture.md` — full system architecture
3. `.ai/commands.md` — all real verified commands

**System overview:**
- FastAPI async backend (Python 3.12) on port 8091
- React 18 + TypeScript frontend on port 56173
- 16 themed AI agents orchestrated by chief agent
- PostgreSQL via SQLAlchemy async
- LLM via OpenRouter (or Anthropic) through `backend/app/services/llm.py`
- Docker Compose deployment

**Critical rules:**
- All DB access: `async def` + `AsyncSession`
- All LLM calls: via `llm.py` only
- All endpoints: `require_permission()` dependency
- Pydantic v2: `model_validate(obj, from_attributes=True)` not `.from_orm()`
- Before done: `cd backend && pytest` must pass

**Confirm you've loaded context by listing the 3 key architectural layers.**
