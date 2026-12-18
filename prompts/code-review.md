# Prompt: Code Review

Use this prompt when reviewing a code change in Aurora.

---

Review the following code change in the Aurora project.

**Context:**
- FastAPI async backend (Python 3.12), React 18 + TypeScript frontend
- All DB access via `AsyncSession` (SQLAlchemy async)
- LLM calls only via `backend/app/services/llm.py`
- Auth: JWT + RBAC via `require_permission()` dependency
- Pydantic v2: use `model_validate(obj, from_attributes=True)` for ORM
- Test setup: pytest with `asyncio_mode = "auto"`, aiosqlite in-memory

**Code to review:**
```
{PASTE_DIFF_OR_CODE_HERE}
```

**Check for:**
1. Async correctness — no sync DB/IO calls inside `async def`
2. Auth/permissions — every endpoint has `require_permission()`
3. LLM access — only via `llm.py`, never direct HTTP
4. Pydantic v2 patterns — no `.from_orm()`, no `orm_mode`
5. Error handling — `HTTPException` at router, not in services
6. No secrets, API keys, or credentials in code
7. Tests exist or updated for changed behavior
8. No N+1 queries in DB access

**Output format:**
- Verdict: PASS | FAIL | NEEDS_REVIEW
- CRITICAL: [issues that must fix before merge]
- HIGH: [issues that should fix soon]
- MEDIUM: [improvements to consider]
- LOW: [minor notes]
