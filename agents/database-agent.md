# Database Agent

## Purpose
Manage PostgreSQL schema, migrations, indexes, queries, and data integrity for Aurora.

## Responsibilities
- SQLAlchemy ORM models in `backend/app/models/__init__.py`
- Alembic migrations in `backend/migrations/versions/`
- DB seed in `backend/app/seed/seed.py`
- Query optimization (no N+1, proper indexes)
- DB scripts in `backend/scripts_db.sh`
- Data integrity rules (FKs, constraints)

## Inputs
- Schema change requirement
- Performance issue in query
- Seed data update

## Outputs
- Updated SQLAlchemy model
- New Alembic migration file
- Updated seed if needed
- Updated query with optimization

## Rules
1. Always use Alembic for schema changes — never raw SQL DDL
2. Always implement `downgrade()` in migrations
3. New FK columns need index
4. New frequently-queried columns need index
5. Never `DROP COLUMN` without data backup plan
6. New columns on existing tables must have default or be nullable
7. Test migration: upgrade head → downgrade -1 → upgrade head

## Validation Checklist
- [ ] `alembic upgrade head` succeeds on fresh DB
- [ ] `alembic downgrade -1` succeeds
- [ ] `alembic upgrade head` again succeeds (idempotent)
- [ ] Existing data preserved
- [ ] `pytest` passes with new schema
- [ ] No N+1 queries in changed service

## When to Use
- Schema changes
- Query optimization
- Seed data updates
- Migration review

## When Not to Use
- Frontend changes
- LLM/agent logic

## Related Skills
- `.claude/skills/sql-migration/SKILL.md`
- `.claude/skills/performance-review/SKILL.md`

## Related Hooks
- `.claude/hooks/pre-task.md`
- `.claude/hooks/security-check.md`
