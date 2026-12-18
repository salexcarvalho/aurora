# Validation

## Required Checks

Before any PR or significant change:

- [ ] `cd backend && pytest` passes with no failures
- [ ] `cd frontend && npm run test` passes
- [ ] `cd frontend && npx tsc --noEmit` — no type errors
- [ ] `docker compose up -d --build` succeeds
- [ ] `curl http://localhost:8091/api/health` returns 200
- [ ] No secrets in diff (`git diff | grep -i 'secret\|password\|key\|token'`)

## Optional Checks

- [ ] `cd backend && pytest --cov=app` — check coverage didn't drop
- [ ] `cd backend && pytest -m llm` — if LLM logic changed (requires API key)
- [ ] Manual briefing run — if briefing/agent logic changed
- [ ] Check `docker compose logs -f backend` for startup errors

## Manual Checks

For auth changes:
- Login flow works (POST `/api/auth/login`)
- Refresh token works (POST `/api/auth/refresh`)
- Protected endpoint returns 401 without token
- Permission denial returns 403

For migration changes:
- `alembic upgrade head` succeeds on fresh DB
- `alembic downgrade -1` succeeds (rollback works)
- Existing data not corrupted

For LLM changes:
- Degraded mode (no API key) returns template response without crash
- Cache hit vs miss behavior correct

## Automated Checks

Currently no CI/CD pipeline. Manual execution required.

Recommended additions:
- GitHub Actions on push to main
- Run `pytest` + `npm run test` + `tsc --noEmit`
- Docker build smoke test

## Quality Gate

All of the following must pass before completing any significant task:

1. Tests pass (backend + frontend)
2. No type errors (TypeScript)
3. No new secrets in diff
4. Docker build succeeds
5. API health check passes
6. Migration tested (if schema changed)
7. Auth still works (if auth touched)

## Final Checklist

- [ ] Code changes analyzed for impact
- [ ] Tests written/updated for changed logic
- [ ] Security: no exposed secrets, auth preserved
- [ ] DB: migration with downgrade exists if schema changed
- [ ] API: contracts unchanged or versioned
- [ ] Documentation updated
- [ ] Result recorded in `results/` if significant
