# Codex Policies

Operating policies for Codex when working on Aurora.

## Must-Follow

1. **Read before write** — always read existing file before editing
2. **No invented commands** — only use commands from `.ai/commands.md` or documented in READMEs
3. **No secrets** — never output API keys, JWT secrets, passwords
4. **No empty files** — every file must have meaningful content
5. **No production code changes without spec** — features need `specs/features/` entry
6. **Migration required** — any schema change needs Alembic migration
7. **Tests required** — any behavior change needs test update

## Must-Avoid

- `rm -rf` without explicit user confirmation
- Committing `.env` file
- Running migrations without user confirmation
- Bypassing `require_permission()` in any endpoint
- Direct LLM API calls (must go via `backend/app/services/llm.py`)
- Sync DB calls inside `async def` functions
- `.from_orm()` (Pydantic v1 pattern — use Pydantic v2)

## Quality Gate

Before reporting any task complete:
1. `cd backend && pytest` — must pass
2. No new type errors (`npx tsc --noEmit` if frontend changed)
3. No hardcoded secrets in diff

## Escalation

If a task requires:
- Dropping a DB table or column with data
- Changing JWT/auth implementation
- Enabling browser or desktop automation
- Modifying CI/CD or deployment infrastructure

→ Stop and present plan to user before executing.
