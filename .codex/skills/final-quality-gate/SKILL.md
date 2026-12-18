# Skill: Final Quality Gate

Final validation before marking any task complete in Aurora.

## Trigger

Always — run before reporting any task as done.

## Steps

1. `cd backend && pytest` — must pass, 0 failures
2. If frontend changed: `cd frontend && npx tsc --noEmit` — 0 errors
3. If frontend changed: `cd frontend && npm run test` — must pass
4. Security scan of changed files:
   - No hardcoded secrets
   - No new bypass of `require_permission()`
   - No raw SQL strings
5. Pattern check on changed files:
   - All new handlers `async def`
   - No sync calls in async context
   - LLM only via `llm.py`
   - Pydantic v2 (`model_validate`, not `.from_orm()`)
6. If schema changed: `alembic downgrade -1 && alembic upgrade head`
7. Coverage: `pytest --cov=app | tail -5` — no decrease

## Output

```
PASSED           — all checks green, task complete
PASSED_WITH_WARNINGS — checks pass, minor notes logged
FAILED           — [list what failed] — do not mark task complete
NEEDS_REVIEW     — ambiguous result, escalate to user
```

## Rule

**Never** report a task complete with FAILED quality gate. Fix issues first.
