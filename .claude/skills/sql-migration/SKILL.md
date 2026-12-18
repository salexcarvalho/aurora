# Skill: SQL Migration

## Purpose
Create and validate Alembic migrations safely for the Aurora PostgreSQL schema.

## When to Use
- When adding new tables or columns
- When modifying existing schema
- When reviewing a migration before applying

## Required Context
- Current migration state: `alembic current`
- Existing migrations in `backend/migrations/versions/`
- SQLAlchemy models in `backend/app/models/__init__.py`

## Inputs
- Description of schema change
- Whether existing data needs preserving/transforming

## Steps
1. Understand exact schema change needed
2. Update SQLAlchemy model in `models/__init__.py`
3. Generate migration: `alembic revision --autogenerate -m "description"`
4. Review generated migration — verify upgrade() and downgrade()
5. Add downgrade() if missing (never leave empty)
6. Check for data migration needs (backfill defaults)
7. Test upgrade on clean DB: `alembic upgrade head`
8. Test downgrade: `alembic downgrade -1`
9. Re-test upgrade to confirm idempotent

## Validation
- [ ] `alembic upgrade head` succeeds on fresh DB
- [ ] `alembic downgrade -1` succeeds without data loss
- [ ] Existing data preserved (no accidental truncation)
- [ ] New columns have defaults if adding to existing table
- [ ] Foreign keys have appropriate cascade settings
- [ ] Indexes added for FK columns and frequently queried columns

## Output Format
Migration file path + confirmation of upgrade/downgrade success.

## Safety Rules
- NEVER use `DROP COLUMN` on a live table without data backup plan
- NEVER remove migration files already applied to production
- Always implement `downgrade()` — empty downgrade is a risk
- Test on fresh DB before applying to data-bearing DB
