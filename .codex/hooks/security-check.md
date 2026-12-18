# Codex Hook: Security Check

Security validation for Codex before and after changes in Aurora.

## Run Before Any Commit

Check changed files for:

### Secrets
```bash
# Detect potential secrets in diff
git diff --staged | grep -E "(password|secret|key|token)\s*=\s*['\"][^'\"]+" | grep -v "test\|example\|placeholder"
```

### Auth Bypass
```bash
# Check for new endpoints without require_permission
grep -n "@router\." <changed_files> | grep -v "require_permission\|/health\|/login\|/refresh"
```

### Raw SQL
```bash
# Check for raw SQL strings
grep -n "execute.*SELECT\|execute.*INSERT\|execute.*UPDATE\|execute.*DELETE" <changed_files>
```

## Checks

- [ ] No hardcoded secrets (API keys, JWT secrets, passwords)
- [ ] No new endpoint without `require_permission()` (or documented public)
- [ ] No raw SQL string concatenation
- [ ] No `eval()` of LLM output
- [ ] CORS setting not changed to `*`
- [ ] No `.env` file touched
- [ ] Error responses don't include stack traces or internal paths

## If Issue Found

STOP. Report finding with:
- File and line number
- What the issue is
- How to fix it

Do NOT proceed past a CRITICAL security issue.
