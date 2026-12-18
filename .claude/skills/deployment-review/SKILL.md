# Skill: Deployment Review

## Purpose
Validate system readiness before Docker Compose deployment.

## When to Use
- Before `docker compose up --build` on a new machine
- After significant changes to backend, frontend, or Docker config

## Inputs
- Changes to be deployed

## Steps
1. Check `.env` has all required variables (compare with `.env.example`)
2. Check `docker-compose.yml` — ports, volumes, env var passing
3. Check `backend/Dockerfile` — Python version, dependencies, entrypoint
4. Check `frontend/Dockerfile` — Node version, build command
5. Check `backend/docker-entrypoint.sh` — migrations, seed, startup
6. Verify `storage/` directories exist and are writable
7. Check for pending migrations: `alembic history`
8. Verify `AUTH_JWT_SECRET` is set
9. Run `docker compose up -d --build` and check logs

## Validation
- [ ] `.env` has all keys from `.env.example`
- [ ] `AUTH_JWT_SECRET` set (non-empty)
- [ ] LLM provider key set (or degraded mode intentional)
- [ ] Docker build succeeds (no build errors)
- [ ] All 3 services healthy: db, backend, frontend
- [ ] `curl http://localhost:8091/api/health` returns 200
- [ ] `curl -I http://localhost:56173` returns 200
- [ ] No migration errors in backend startup logs

## Output Format
Deployment checklist with status per item + overall go/no-go.
