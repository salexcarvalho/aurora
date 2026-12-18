# Skill: API Review

Review REST API endpoints for design, correctness, and Aurora conventions.

## Trigger

When asked to review an API endpoint or router file.

## Steps

1. Read router file
2. Check each endpoint against rules below
3. Verify schema files match router signatures
4. Verify router registered in `main.py`
5. Produce structured output

## Rules

| Concern | Rule |
|---------|------|
| Auth | Every endpoint has `require_permission()` or explicit public annotation |
| HTTP methods | GET=read, POST=create, PUT/PATCH=update, DELETE=remove |
| Status codes | 201 create, 200 update/get, 204 delete, 400 client error, 401 unauth, 403 forbidden, 404 not found |
| Lists | Paginated — `limit`/`offset` params, never unbounded |
| SSE | Naming: `/api/<resource>/stream`, uses `sse-starlette` |
| Schemas | Request and response schemas in `backend/app/schemas/` |
| Registration | Router in `backend/app/main.py` with correct prefix |
| Error handling | `HTTPException` raised at router, not in service |

## Output Format

```
Verdict: PASS | FAIL | NEEDS_REVIEW

Issues:
- [CRITICAL/HIGH/MEDIUM/LOW] [endpoint] — [issue] — [fix]

Confirmed Good:
- [endpoint] — [what's correct]
```
