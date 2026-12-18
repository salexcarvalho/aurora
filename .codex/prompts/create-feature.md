# Codex Prompt: Create Feature

---

Implement the following feature in Aurora.

**Spec:** `specs/features/{SPEC_FILE}.spec.md`

**Read first:**
1. The spec file above
2. Similar existing service/router for pattern reference
3. `.ai/conventions.md` for naming

**Implement in order:**
1. Alembic migration (if schema change)
2. Service function (`backend/app/services/`)
3. Router endpoint (`backend/app/routers/`)
4. Pydantic schemas (`backend/app/schemas/`)
5. Register router in `main.py` (if new)
6. Tests (`backend/tests/test_{module}.py`)
7. Frontend component/hook (if needed)

**Required patterns:**
- All handlers `async def`
- DB via `AsyncSession = Depends(get_db)`
- Auth via `Depends(require_permission("{resource}:{action}"))`
- LLM via `await call_llm(...)` from `llm.py`
- Response: `TaskResponse.model_validate(obj, from_attributes=True)`

**Done when:** `cd backend && pytest` passes, spec status = Implemented.
