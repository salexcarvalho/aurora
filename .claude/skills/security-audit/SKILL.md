# Skill: Security Audit

## Purpose
Audit the codebase for security vulnerabilities with focus on Aurora-specific risks.

## When to Use
- Periodically or before a significant release
- When auth or input handling code changes
- When adding browser/desktop automation features

## Required Context
- `.ai/risks.md` for known risks
- `docs/reference/SECURITY.md` for threat model
- Full codebase access

## Inputs
- Scope: full audit / specific module / specific risk category

## Steps
1. Scan for hardcoded secrets (`grep -r 'password\|secret\|api_key' --include="*.py"`)
2. Check all endpoints for `require_permission()` presence
3. Verify `security_guard.py` covers all user input paths
4. Check JWT handling for timing attacks, proper expiry
5. Verify CORS is restricted (`FRONTEND_ORIGIN` env var, not `*`)
6. Check for SQL injection risk (SQLAlchemy parameterized? no raw SQL?)
7. Check error responses for info leakage
8. Check for sensitive data in logs
9. Check optional automation modules for sandboxing
10. Scan `docker-compose.yml` for exposed ports, hardcoded creds

## Validation
- [ ] No secrets in source code
- [ ] All endpoints authenticated/authorized
- [ ] All inputs validated before LLM or DB
- [ ] CORS not wildcard
- [ ] No raw SQL queries
- [ ] Error messages don't leak internals
- [ ] Sensitive data not logged

## Output Format
```
## Security Audit Report

### Critical Issues
- [description, file:line, remediation]

### High Issues
- ...

### Medium Issues
- ...

### Passed Checks
- ...

### Overall Risk: [Critical/High/Medium/Low]
```

## Safety Rules
- Document findings only — do not auto-fix security issues without review
- If critical issue found, report immediately before proceeding with any other work
