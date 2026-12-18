# Codex Hook: Validation

Validation checks to run during and after Aurora tasks.

## Continuous (Run After Each File Change)

- Does the changed file maintain async patterns?
- Does the changed file avoid sync DB calls?
- Does the changed file use Pydantic v2?

## Per-Feature Validation

After implementing a feature:

```bash
# Backend
cd backend && pytest tests/test_<module>.py -v

# Full suite
cd backend && pytest

# Coverage
cd backend && pytest --cov=app --cov-report=term-missing
```

## Per-Migration Validation

After creating a migration:

```bash
cd backend && alembic upgrade head
cd backend && alembic downgrade -1
cd backend && alembic upgrade head
```

## Pre-Release Validation

Full checklist in `prompts/release.md`.

## Automated vs Manual

| Check | When | How |
|-------|------|-----|
| pytest | After any backend change | `cd backend && pytest` |
| tsc | After any frontend change | `cd frontend && npx tsc --noEmit` |
| vitest | After any frontend change | `cd frontend && npm run test` |
| Migration roundtrip | After any migration | `alembic downgrade -1 && alembic upgrade head` |
| Security scan | Before any commit | Manual review of diff |
| Docker health | Before release | `curl http://localhost:8091/api/health` |
