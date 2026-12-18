# Codex Prompt: Release Check

---

Validate Aurora is ready for release.

**Scope:** {RELEASE_SCOPE}

**Run these checks:**

```bash
# Tests
cd backend && pytest
cd frontend && npm run test
cd frontend && npx tsc --noEmit

# Docker
docker compose down
docker compose up -d --build

# Health
curl http://localhost:8091/api/health
curl -I http://localhost:56173

# Migration
docker compose exec backend alembic current
```

**Verify:**
- [ ] No `.env` in git diff
- [ ] No secrets in `docker-compose.yml` diff
- [ ] `.env.example` includes all new vars
- [ ] All spec acceptance criteria checked off

**Output:**
```
READY TO RELEASE — all checks pass
BLOCKED — [what failed and how to fix]
```
