# Prompt: Security Audit

Use this prompt when auditing Aurora security.

---

Perform a security audit of the Aurora project.

**Scope:** {full | auth | API | docker | specific-module}

**Context:**
- FastAPI async backend, JWT + RBAC auth
- Local personal-use system — single user (Usuário)
- No multi-tenancy required but auth still enforced
- Docker Compose local deployment

**Check these areas:**

### Secrets
- [ ] No secrets/API keys hardcoded in source
- [ ] `.env` not committed (check `.gitignore`)
- [ ] `JWT_SECRET_KEY` set via env var, not default
- [ ] `docker-compose.yml` uses `${VAR}` refs, no inline secrets

### Auth / Permissions
- [ ] Every endpoint has `require_permission()` or explicit public annotation
- [ ] JWT validation correct — expiry, signature, claims
- [ ] HTTP-only cookie for refresh token
- [ ] No authentication bypass paths

### Input Validation
- [ ] All user inputs pass through `security_guard.py` before LLM
- [ ] No prompt injection via user-controlled text
- [ ] LLM output not executed (no `eval()`)
- [ ] SQL: SQLAlchemy ORM used, no raw string queries

### Data Exposure
- [ ] Error responses don't leak stack traces or internal paths
- [ ] Logs don't contain tokens, passwords, or PII
- [ ] API responses don't over-expose (password hashes, internal IDs)

### Infrastructure
- [ ] CORS uses `FRONTEND_ORIGIN` env var, not `*`
- [ ] Automation features (browser, desktop) disabled by default

**Output format:**
- CRITICAL: [items requiring immediate fix]
- HIGH: [items to fix this sprint]
- MEDIUM: [items to schedule]
- LOW: [minor improvements]
- PASS: [areas confirmed secure]
