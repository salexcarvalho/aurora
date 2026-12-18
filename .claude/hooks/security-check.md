# Hook: Security Check

## Objective
Scan for security issues before completing any change.

## Checklist

### Secrets
- [ ] No API keys, tokens, passwords in diff
- [ ] No hardcoded credentials
- [ ] `.env` not in diff
- [ ] No secrets in log statements
- [ ] No sensitive data in error messages

### Auth & Permissions
- [ ] All new endpoints have `require_permission()` dependency
- [ ] Permission scope is minimal (not `*` unless justified)
- [ ] No auth bypass introduced
- [ ] JWT handling unchanged in `auth.py` unless intentional

### Input Validation
- [ ] All user inputs go through `security_guard.py` before LLM
- [ ] No raw user input passed to SQL queries
- [ ] No raw user input in shell commands (no injection risk)
- [ ] File uploads validated (if any)

### Data Exposure
- [ ] API responses don't include password hashes, JWT secrets, internal IDs unnecessarily
- [ ] Error responses don't reveal internal paths or stack traces
- [ ] No PII logged

### Infrastructure
- [ ] CORS origin not widened (still `FRONTEND_ORIGIN` env var)
- [ ] No new open ports without justification
- [ ] Docker volumes not exposing sensitive paths

## Blocking Conditions
STOP if any secrets found in diff. Remove and rotate before proceeding.
