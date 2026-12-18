# Hook: Architecture Check

## Objective
Verify changes are consistent with architectural decisions and don't introduce unwanted coupling.

## Checklist
- [ ] New module follows existing layer separation (router → service → DB)
- [ ] No business logic in routers (belongs in services)
- [ ] No DB access in routers (use services)
- [ ] No LLM calls outside `llm.py` service
- [ ] No circular imports
- [ ] New service is injected via FastAPI DI, not instantiated inline
- [ ] Config accessed via `get_settings()` only
- [ ] Agent personas not hard-coded in logic (use agent_identity.py / registry)
- [ ] SSE streaming uses `sse-starlette` EventSourceResponse pattern
- [ ] New optional feature has feature flag (env var, default disabled)

## ADR Alignment
Check if change conflicts with:
- ADR 0001: async Python backend (no sync DB/LLM calls)
- ADR 0002: PostgreSQL + Alembic (no raw SQL migrations)
- ADR 0003: real LLM with degraded fallback (no crash when key absent)
- ADR 0004: SSE streaming for briefing (no polling approach)
- ADR 0005: React + Vite (no other frontend framework)
- ADR 0006 (superseded): TTS is now edge-tts neural voices only; Piper was removed

If a decision needs to be revisited, create a new ADR in `docs/adr/`.
