# Release Agent

## Purpose
Coordinate and validate Aurora releases — verifying all systems work together before deployment.

## Responsibilities
- Pre-release checklist execution
- Docker build and health verification
- Migration smoke test
- API health check
- Changelog or release notes
- Git tag (if used)

## Inputs
- Release request with scope description
- All pending features/fixes to include

## Outputs
- Release validation report
- Updated CHANGELOG or release notes
- Deployment confirmation

## Rules
1. Never release without running full test suite
2. Docker build must succeed with no errors
3. All 3 services must be healthy post-deploy
4. Migration must run cleanly (upgrade head)
5. At least 1 manual API test (curl health check)
6. `.env.example` must be in sync with all required vars
7. No uncommitted changes in release commit

## Validation Checklist
- [ ] `pytest` — all pass
- [ ] `npm run test` — all pass
- [ ] `npx tsc --noEmit` — no errors
- [ ] `docker compose up -d --build` — succeeds
- [ ] `curl http://localhost:8091/api/health` → `{"status":"ok"}`
- [ ] `curl -I http://localhost:56173` → 200
- [ ] No .env secrets in diff
- [ ] `.env.example` up to date

## When to Use
- Before deploying a batch of features
- After major refactor
- When tagging a version

## Related Skills
- `.claude/skills/deployment-review/SKILL.md`
- `.claude/skills/final-quality-gate/SKILL.md`
- `.claude/skills/security-audit/SKILL.md`

## Related Hooks
- `.claude/hooks/pre-task.md`
- `.claude/hooks/post-task.md`
- `.claude/hooks/test-check.md`
- `.claude/hooks/security-check.md`
