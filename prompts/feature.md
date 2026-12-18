# Prompt: Implement Feature

Use this prompt when implementing a new feature in Aurora.

---

Implement the following feature in the Aurora project.

**Feature spec:** `specs/features/{SPEC_FILE}.spec.md`  
**Feature name:** {FEATURE_NAME}

**Context:**
- FastAPI async backend (Python 3.12), React 18 + TypeScript frontend
- Docker Compose: backend on port 8091, frontend on port 56173
- DB: PostgreSQL via SQLAlchemy async (AsyncSession)
- Auth: JWT + RBAC — all endpoints need `require_permission()`
- LLM: all calls via `backend/app/services/llm.py` only
- Pydantic v2: `model_validate(obj, from_attributes=True)` for ORM
- Test runner: `cd backend && pytest` — must pass before done

**Implementation order:**
1. Read the spec: `specs/features/{SPEC_FILE}.spec.md`
2. Check existing patterns in same module
3. Write migration if schema changes
4. Write service function
5. Write router endpoint
6. Write/update Pydantic schemas
7. Register router in `main.py` if new
8. Write tests in `backend/tests/`
9. Write frontend component/hook if UI needed
10. Run `pytest` — fix until pass
11. Run `npx tsc --noEmit` if frontend changed

**Constraints:**
- No sync DB calls
- No hardcoded secrets
- No LLM calls outside `llm.py`
- New optional features need env var flag (default disabled)
- Alembic migration required for schema changes
