# Codex Hook: Pre-Task

Run before starting any task in Aurora.

## Checklist

Before executing any task:

- [ ] Read `.codex/config/context.md` — project overview
- [ ] Read relevant agent role from `agents/` — scope rules
- [ ] Read relevant skill from `.codex/skills/` — execution process
- [ ] Run `cd backend && pytest` — confirm baseline (0 failures)
- [ ] Confirm `.env` not in scope (never touch)
- [ ] Confirm no migration will run without user confirmation

## Blocking Conditions

STOP and inform user if:

1. Task requires migration — confirm before running
2. Task requires `docker compose up/down` — confirm before running
3. Task requires deleting files — confirm before deleting
4. Baseline tests fail before task starts — report failure, don't proceed
5. Task is ambiguous — ask for clarification before proceeding

## Context Files to Load

| When | Read |
|------|------|
| Always | `.codex/config/context.md` |
| Backend task | `agents/backend-agent.md` |
| Frontend task | `agents/frontend-agent.md` |
| DB/migration | `agents/database-agent.md` |
| Security | `agents/security-agent.md` |
| New feature | `specs/features/<spec>.spec.md` |
