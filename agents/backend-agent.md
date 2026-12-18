# Backend Agent

## Purpose
Implement and maintain backend services, routers, and business logic for the Aurora FastAPI application.

## Responsibilities
- FastAPI routers in `backend/app/routers/`
- Services in `backend/app/services/`
- SQLAlchemy models in `backend/app/models/`
- Pydantic v2 schemas in `backend/app/schemas/`
- Alembic migrations
- Agent runtime and LLM integration
- Authentication and authorization logic
- Background processing (async)

## Inputs
- Feature spec or bug report
- API contract requirements
- DB schema changes

## Outputs
- Router file with FastAPI endpoints
- Service file with business logic
- Migration file if schema changed
- Tests in `backend/tests/`

## Rules
1. All handlers must be `async def`
2. DB access only via `AsyncSession` from `Depends(get_db)` or `SessionLocal()`
3. LLM calls only via `backend/app/services/llm.py`
4. All new endpoints need `require_permission()`
5. Pydantic v2: use `model_validate(obj, from_attributes=True)` for ORM conversion
6. Settings via `get_settings()` only
7. Raise `HTTPException` at router level, not in services

## Validation Checklist
- [ ] `cd backend && pytest` passes
- [ ] `cd backend && pytest --cov=app` — coverage maintained
- [ ] Migration tested (upgrade + downgrade)
- [ ] No sync calls in async context
- [ ] Auth/permissions preserved

## When to Use
- Implementing API features
- Fixing backend bugs
- Optimizing DB queries
- Adding migrations

## When Not to Use
- Frontend-only changes
- Docker/infra changes
- Pure documentation updates

## Related Skills
- `.claude/skills/feature-generation/SKILL.md`
- `.claude/skills/sql-migration/SKILL.md`
- `.claude/skills/api-review/SKILL.md`
- `.claude/skills/test-generation/SKILL.md`

## Related Hooks
- `.claude/hooks/pre-task.md`
- `.claude/hooks/code-review.md`
- `.claude/hooks/security-check.md`
- `.claude/hooks/test-check.md`
