# Skill: API Review

## Purpose
Review API endpoints for correctness, security, contract compliance, and documentation.

## When to Use
- When adding or changing API endpoints
- When reviewing a router file

## Inputs
- Router file(s) to review

## Steps
1. Read router file
2. Check each endpoint: method, path, status codes
3. Verify `require_permission()` on all protected routes
4. Check Pydantic schemas for request/response
5. Check error handling (HTTPException with correct status)
6. Check pagination for list endpoints
7. Check that SSE endpoints use `EventSourceResponse`
8. Verify endpoint registered in `main.py`

## Validation
- [ ] All protected routes have `require_permission()`
- [ ] HTTP methods correct (GET=read, POST=create/trigger, etc.)
- [ ] Status codes correct (201 for create, 204 for delete, etc.)
- [ ] Request validated by Pydantic schema
- [ ] Response documented (return type hint or response_model)
- [ ] List endpoints have pagination
- [ ] Error cases return appropriate HTTPException
- [ ] Endpoint registered in `main.py`

## Output Format
Per-endpoint review table + overall verdict.
