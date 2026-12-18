# CODEX.md — Aurora Command Center

## Project Context

Local personal command center with 16 themed AI agents. Daily briefing system with SSE streaming. React + Vite frontend, Python FastAPI async backend, PostgreSQL, JWT auth, Docker.

Read `AGENTS.md` and `.ai/context.md` before any task.

---

## Codex Operating Rules

1. Analyze existing patterns before generating code.
2. Follow async/await patterns throughout — no sync DB calls.
3. Use Pydantic v2 schemas for all request/response models.
4. Inject dependencies via FastAPI `Depends()`, not direct instantiation.
5. Never generate code that bypasses `require_permission()` auth check.
6. Never hard-code secrets, API keys, or credentials.
7. Follow existing folder structure — new services go in `backend/app/services/`.
8. New API endpoints go in `backend/app/routers/` and must be registered in `main.py`.
9. Generate tests for every new service or router.
10. Database changes require a new Alembic migration.

---

## Implementation Style

- **Python:** PEP 8, type hints everywhere, async def for all handlers and services
- **FastAPI:** router per domain, dependency injection, HTTPException for errors
- **SQLAlchemy:** use `AsyncSession`, `select()` with `.scalars()`, explicit commits
- **TypeScript:** strict mode, functional components, custom hooks for API calls
- **React:** React Query for server state, Framer Motion for animations
- **CSS:** Tailwind utility classes, responsive by default
- **Error messages:** user-facing messages in pt-BR (project language)

---

## Testing and Validation

```bash
# Backend
cd backend && pytest
cd backend && pytest --cov=app --cov-report=term-missing

# Frontend
cd frontend && npm run test
```

Every new service must have a corresponding test file in `backend/tests/`.
Coverage requirement: meaningful path coverage, not just imports.

---

## PR Review Rules

- All RBAC permission checks preserved
- No sync database calls in async context
- No secrets in diff
- Migration has downgrade() implemented
- Frontend components handle loading and error states
- New endpoints documented in docstring or OpenAPI schema

---

## Specs Usage

Before implementing a feature:
1. Create spec in `specs/features/<feature-name>.spec.md`
2. Define acceptance criteria
3. Identify DB, API and UI impact
4. Plan rollback if schema changes

---

## Output Requirements

- Return only the changed files
- No placeholder comments like `# TODO: implement`
- No dead code
- No commented-out blocks
- Tests included with implementation
- Migration included if schema changes
