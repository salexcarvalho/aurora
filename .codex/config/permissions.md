# Codex Permissions

What Codex can and cannot do in the Aurora project.

## Allowed (No Confirmation Needed)

- Read any file in the repository
- Edit files in `backend/app/`, `frontend/src/`, `docs/`, `.ai/`, `prompts/`, `specs/`, `agents/`
- Create new files in any non-root directory (except `.env`)
- Run: `pytest`, `npm run test`, `npx tsc --noEmit`, `alembic history`, `alembic current`
- Run: `docker compose ps`, `docker compose logs`
- Create new Alembic migration files

## Requires User Confirmation

- Run `alembic upgrade head` or `alembic downgrade`
- Run `docker compose up`, `docker compose down`, `docker compose down -v`
- Delete any file
- Edit `docker-compose.yml`
- Edit `.env.example` (must ensure no real values added)
- Edit `backend/app/main.py` (router registration)
- Run any `git` commands (commit, push, reset)
- Install packages (pip, npm)

## Never Allowed

- Read, create, or edit `.env` file
- Output any real secret, password, or API key
- Run `rm -rf` without explicit per-instance approval
- Force push to any branch
- Edit existing Alembic migration files (migrations are append-only)
- Bypass security controls or authentication

## File Restrictions

| File | Permission |
|------|-----------|
| `.env` | NEVER touch |
| `.gitignore` | Read only |
| `backend/migrations/versions/` | Create new only, never edit existing |
| `docker-compose.yml` | Read only unless asked |
