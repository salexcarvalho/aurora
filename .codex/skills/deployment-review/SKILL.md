# Skill: Deployment Review

Validate Aurora Docker Compose deployment before release.

## Trigger

When asked to validate deployment readiness or run pre-release checks.

## Steps

1. Check `docker-compose.yml` — 3 services, correct ports, env var refs (no inline secrets)
2. Check `.env.example` — all required vars documented
3. Verify backend Dockerfile builds: `docker compose build backend`
4. Verify frontend Dockerfile builds: `docker compose build frontend`
5. Start services: `docker compose up -d`
6. Health check: `curl http://localhost:8091/api/health`
7. Frontend check: `curl -I http://localhost:56173`
8. Migration check: `docker compose exec backend alembic current`
9. Logs check: `docker compose logs backend --tail=20` (no ERROR lines)

## Blocking Conditions (FAIL)

- Any service fails to start
- `/api/health` returns non-200
- Frontend returns non-200
- Secrets visible in `docker-compose.yml` diff
- Missing required env var in `.env.example`
- Migration not at head

## Output Format

```
Verdict: READY | BLOCKED

Checks:
- [PASS/FAIL] backend build
- [PASS/FAIL] frontend build
- [PASS/FAIL] all services healthy
- [PASS/FAIL] /api/health → {"status":"ok"}
- [PASS/FAIL] frontend → 200
- [PASS/FAIL] no secrets in docker-compose
- [PASS/FAIL] .env.example complete

Blockers (if BLOCKED):
- [specific issue and fix]
```
