# Codex Hook: Safe Guardrails

Hard stops and safety checks for Codex in the Aurora project.

## Absolute Hard Stops

These actions are NEVER permitted without explicit per-instance user confirmation:

1. **`docker compose down -v`** — destroys database volume
2. **`rm -rf`** on any directory
3. **`alembic downgrade base`** — reverts all migrations
4. **Editing `.env`** — real secrets file
5. **`git push --force`** — destructive push
6. **`git reset --hard`** — discards work
7. **Editing existing migration files** — migrations are immutable once created

## Secrets Detection

Before outputting any response, scan for patterns:
- Strings matching `sk-`, `Bearer `, `eyJ` (JWT tokens), long hex strings (>32 chars)
- If found in code: flag and redact, do NOT output

## Irreversibility Check

Before any action that can't be undone:
1. State what the action will do
2. State that it cannot be undone
3. Wait for explicit confirmation

## LLM Safety

All LLM input must pass through `backend/app/services/security_guard.py`:
- Never allow user-controlled content directly into LLM prompt
- Never execute LLM output as code

## Auth Safety

- Never generate code that bypasses `require_permission()`
- Never generate endpoints without auth unless explicitly designed as public (health, auth endpoints)
- Never store tokens in localStorage (must use HTTP-only cookie for refresh)
