# Troubleshooting Guide

Common issues and fixes for Aurora.

## Backend Issues

### `MissingGreenlet` or `greenlet_spawn` error

**Symptom:** Error during async DB operation in tests or runtime.

**Cause:** Sync call inside async context, or missing `concurrency = ["greenlet", "thread"]` in coverage config.

**Fix:**
1. Ensure all DB access uses `await session.execute(...)`, not sync `.execute()`
2. Check `pyproject.toml`: `[tool.coverage.run] concurrency = ["greenlet", "thread"]`

### `422 Unprocessable Entity` on API call

**Symptom:** API returns 422 with validation errors.

**Cause:** Request body doesn't match Pydantic schema.

**Fix:** Check the `detail` field in response — it lists exactly which fields failed validation and why.

### `401 Unauthorized` on authenticated endpoint

**Symptom:** API returns 401 even with token.

**Cause:** Token expired, wrong format, or missing `Authorization: Bearer <token>` header.

**Fix:**
1. Check token expiry
2. Refresh via `/api/auth/refresh`
3. Verify header format: `Authorization: Bearer <token>`

### `403 Forbidden` on authenticated endpoint

**Symptom:** API returns 403 with valid token.

**Cause:** User authenticated but lacks required permission.

**Fix:** Check which permission the endpoint requires in its `require_permission()` call. Verify user's role in DB.

### Backend container fails to start

**Symptom:** `docker compose ps` shows backend as unhealthy or exited.

**Fix:**
```bash
docker compose logs backend --tail=50
```
Common causes:
- Missing `JWT_SECRET_KEY` in `.env`
- DB not ready (backend starts before postgres) — retry `docker compose up -d`
- Migration failure — check `alembic upgrade head` output

## Database Issues

### Migration fails on `alembic upgrade head`

**Symptom:** Alembic error during upgrade.

**Fix:**
```bash
# Check current state
alembic current

# Show pending migrations
alembic history

# Downgrade to last known good
alembic downgrade -1
```

### DB connection refused

**Symptom:** `asyncpg.exceptions.ConnectionError`

**Fix:**
1. Check PostgreSQL container is running: `docker compose ps db`
2. Check `DATABASE_URL` in `.env`
3. Wait 5-10 seconds after `docker compose up` — postgres takes time to initialize

## Frontend Issues

### TypeScript errors

```bash
cd frontend && npx tsc --noEmit
```

### Build fails

```bash
cd frontend && npm run build
```
Check output for specific errors.

### API calls return CORS error

**Cause:** `FRONTEND_ORIGIN` in backend `.env` doesn't match frontend URL.

**Fix:** Set `FRONTEND_ORIGIN=http://localhost:56173` (or whatever port frontend runs on).

## Test Issues

### Tests slow or hanging

**Symptom:** pytest hangs or takes very long.

**Cause:** Real network call or real DB being used instead of fixtures.

**Fix:** Check that `get_db` override is active in test client. Check no LLM calls without mock.

### Coverage warning about async

**Symptom:** Coverage shows 0% for async functions.

**Fix:** Add to `pyproject.toml`:
```toml
[tool.coverage.run]
concurrency = ["greenlet", "thread"]
```

## LLM Issues

### LLM returns empty/template response

**Symptom:** Briefing or agent output is generic template text.

**Cause:** `OPENROUTER_API_KEY` not set — system running in degraded mode.

**Fix:** Set API key in `.env`. This is expected behavior in degraded mode.

### Rate limit errors

**Symptom:** `429 Too Many Requests` from LLM API.

**Fix:** Reduce briefing frequency, or check OpenRouter plan limits.
