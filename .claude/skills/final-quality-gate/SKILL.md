# Skill: Final Quality Gate

## Purpose
Execute comprehensive validation before marking any significant task as complete.

## When to Use
- Before closing a feature implementation
- Before recommending a merge
- After a series of fixes to verify overall system health

## Required Context
- Task description and acceptance criteria
- Access to run test commands

## Inputs
- Task or feature being completed

## Steps
1. Run `cd backend && pytest` — must pass
2. Run `cd frontend && npm run test` — must pass (if frontend touched)
3. Run `cd frontend && npx tsc --noEmit` — no type errors
4. Run `docker compose up -d --build` — must succeed
5. Check `curl http://localhost:8091/api/health` — must return 200
6. Check `git diff` for secrets or debug code
7. Verify all acceptance criteria from spec/task
8. Check documentation is updated
9. Verify migration tested if schema changed

## Validation Checklist
- [ ] Backend tests pass
- [ ] Frontend tests pass
- [ ] TypeScript compiles clean
- [ ] Docker build succeeds
- [ ] API health check passes
- [ ] No secrets in diff
- [ ] No debug prints/console.logs left
- [ ] Acceptance criteria met
- [ ] Documentation updated
- [ ] Migration tested (if applicable)
- [ ] Auth still works (if auth touched)
- [ ] Rollback strategy exists (if risky change)

## Output Format
```
## Final Quality Gate

Status: [PASSED | PASSED_WITH_WARNINGS | FAILED | NEEDS_REVIEW]

### Checks
- [x] Backend tests: N passed
- [x] Frontend tests: N passed
- [x] TypeScript: clean
- [x] Docker build: success
- [x] Health check: 200 OK
- [x] No secrets in diff

### Warnings (if any)
- ...

### Blocked (if FAILED)
- Reason: ...
- Fix required: ...
```
