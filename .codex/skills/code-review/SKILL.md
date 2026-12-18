# Skill: Code Review

Review code changes for correctness, security, and Aurora conventions.

## Trigger

When asked to review a PR, diff, or specific file change.

## Steps

1. Read changed files (use `get_review_context` MCP tool if available)
2. Check async correctness — all handlers `async def`, no sync DB calls
3. Check auth — every new endpoint has `require_permission()`
4. Check LLM isolation — all LLM calls via `llm.py`
5. Check Pydantic v2 — `model_validate()`, not `.from_orm()`
6. Check security — no secrets, no injection vectors
7. Check tests — behavior changes have test coverage
8. Check DB — no N+1 queries
9. Produce structured output

## Output Format

```
Verdict: PASS | FAIL | NEEDS_REVIEW

CRITICAL:
- [issue] at [file:line] — [fix required]

HIGH:
- [issue] at [file:line] — [recommendation]

MEDIUM:
- [note] at [file:line]

LOW:
- [minor note]

POSITIVES:
- [good pattern]
```

## Blocking Conditions (FAIL)

- Sync DB call in async handler
- Missing `require_permission()` on endpoint
- LLM call outside `llm.py`
- Hardcoded secret
- Missing migration for schema change
- Test deleted without replacement
