# Prompt: Release Validation

Use this prompt before deploying a Aurora release.

---

Validate the Aurora project is ready for release.

**Release scope:** {SCOPE — features/fixes included}

**Pre-release checklist:**

### Tests
```bash
cd backend && pytest
cd frontend && npm run test
cd frontend && npx tsc --noEmit
```
Expected: all pass, no type errors.

### Docker Build
```bash
docker compose down
docker compose up -d --build
```
Expected: all 3 services start without errors.

### Health Checks
```bash
curl http://localhost:8091/api/health
curl -I http://localhost:56173
```
Expected: `{"status":"ok"}` and HTTP 200.

### Migration
```bash
cd backend && alembic upgrade head
```
Expected: applies cleanly with no errors.

### Security
- [ ] No `.env` file in git diff
- [ ] No secrets in `docker-compose.yml` diff
- [ ] `.env.example` includes all new env vars

### Final
- [ ] All acceptance criteria in relevant specs are checked off
- [ ] CHANGELOG or release notes updated (if maintained)

**Output:**
- READY TO RELEASE: [all checks pass]
- BLOCKED: [list what failed and what to fix]
