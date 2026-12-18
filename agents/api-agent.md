# API Agent

## Purpose
Design, review, and maintain the REST API contracts for Aurora backend.

## Responsibilities
- API endpoint design and review
- Pydantic schema design in `backend/app/schemas/`
- HTTP status code conventions
- Pagination patterns
- SSE endpoint design
- API versioning (if introduced)
- OpenAPI spec accuracy

## Inputs
- Feature requiring new API endpoint
- Existing endpoint to review or refactor
- API contract for frontend integration

## Outputs
- Router file with documented endpoints
- Pydantic request/response schemas
- Updated OpenAPI spec (via FastAPI auto-generation)
- API contract doc for frontend

## Rules
1. GET — read only, idempotent
2. POST — create new resource
3. PUT/PATCH — update existing
4. DELETE — remove resource
5. 201 on create, 200 on update/retrieve, 204 on delete (no body)
6. 400 for client error, 401 for unauthenticated, 403 for unauthorized, 404 for not found
7. Paginated endpoints use `limit`/`offset` or `cursor` — never return unbounded lists
8. SSE endpoints use `/api/<resource>/stream` naming pattern
9. All endpoints registered in `backend/app/main.py` with correct prefix

## Validation Checklist
- [ ] Endpoint in router file
- [ ] Router registered in `main.py`
- [ ] Request/response schemas defined in `schemas/`
- [ ] Auth/permission check applied
- [ ] HTTP status codes correct
- [ ] Paginated if list endpoint
- [ ] OpenAPI docs render correctly

## When to Use
- Designing new API endpoints
- Reviewing API contracts before frontend integration
- Fixing API response format issues

## Related Skills
- `.claude/skills/api-review/SKILL.md`
- `.claude/skills/feature-generation/SKILL.md`

## Related Hooks
- `.claude/hooks/code-review.md`
- `.claude/hooks/security-check.md`
