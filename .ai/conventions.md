# Conventions

## Naming

**Python:**
- Files: `snake_case.py`
- Classes: `PascalCase`
- Functions/methods: `snake_case`
- Constants: `UPPER_SNAKE_CASE`
- Private: `_prefixed`
- Pydantic models: noun + `Schema` or `Request`/`Response` suffix (e.g., `AgentSchema`, `BriefingRequest`)

**TypeScript/React:**
- Components: `PascalCase` (e.g., `AgentCard.tsx`)
- Hooks: `use` prefix (e.g., `useAgents.ts`)
- Utilities: `camelCase`
- Constants: `UPPER_SNAKE_CASE`
- Types/interfaces: `PascalCase`

**Database:**
- Tables: `snake_case` plural (e.g., `agents`, `user_roles`)
- Columns: `snake_case`
- FK columns: `<table_singular>_id`
- Migration files: `YYYYMMDD_HHMMSS_description.py`

## Folder Organization
- One router file per API domain in `backend/app/routers/`
- One service file per concern in `backend/app/services/`
- Test file mirrors service: `tests/test_<service>.py`
- Frontend pages in `frontend/src/pages/`
- Frontend components in `frontend/src/components/`
- Frontend hooks in `frontend/src/hooks/`

## Code Style

**Python:**
- `from __future__ import annotations` at top of files with forward refs
- Type hints on all function signatures
- `async def` for all handlers, DB calls, LLM calls
- `SessionLocal` injected via `Depends(get_db)` pattern
- `get_settings()` for config access (cached singleton)
- No bare `except:` — always specify exception type

**TypeScript:**
- Strict mode enabled (`tsconfig.json`)
- No `any` types without justification
- Prefer `interface` over `type` for object shapes
- Import order: external libs → internal modules → types

## Error Handling
- Backend: raise `HTTPException(status_code=..., detail="...")` at router level
- Services raise domain exceptions, routers catch and convert
- Frontend: React Query handles loading/error states per query
- LLM failures: degraded mode (template responses) when API key absent

## API Standards
- REST — resources as plural nouns
- GET for reads, POST for creates/triggers, PUT for full updates, PATCH for partial, DELETE for removal
- Status codes: 200 OK, 201 Created, 204 No Content, 400 Bad Request, 401 Unauthorized, 403 Forbidden, 404 Not Found, 422 Unprocessable Entity, 500 Internal Server Error
- All responses as JSON (except SSE streams)
- SSE streams use `text/event-stream` content type

## Frontend Standards
- Tailwind utility classes only (no custom CSS files)
- Responsive: `sm:` `md:` `lg:` breakpoints
- Framer Motion for enter/exit animations
- React Query for all API calls (no raw fetch in components)
- Error boundaries on page level

## Backend Standards
- SQLAlchemy async: `async with SessionLocal() as session:` or `Depends(get_db)`
- Always `await session.commit()` after writes
- Use `select(Model).where(...)` not legacy query API
- Pydantic v2: `model_validate(obj, from_attributes=True)` for ORM→schema conversion

## Database Standards
- Always add downgrade() to migrations
- No nullable FK columns unless justified
- Add indexes on FK columns and frequently queried columns
- Never DROP COLUMN in migration — deprecate first

## Testing Standards
- Async tests use `@pytest.mark.asyncio` (via `asyncio_mode = "auto"`)
- LLM tests marked `@pytest.mark.llm` — excluded from default run
- Use `aiosqlite` in-memory DB for tests (not real PostgreSQL)
- Test happy path + key error cases + permission checks

## Commit Standards
- Imperative mood: "Add agent memory limit", "Fix JWT expiry check"
- Scope prefix optional: `feat(briefing): add parallel agent execution`
- No "WIP" commits on main
- Migrations in separate commit from feature code

## Branch Standards
- `main` — production-ready
- `feat/<description>` — new features
- `fix/<description>` — bug fixes
- `chore/<description>` — maintenance

## Documentation Standards
- ADRs in `docs/adr/NNNN-title.md`
- Feature specs in `specs/features/<name>.spec.md`
- Code comments only for non-obvious WHY (not what)
- No docstrings on obvious methods
