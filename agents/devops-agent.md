# DevOps Agent

## Purpose
Manage Docker, deployment, environment configuration, and operational scripts for Aurora.

## Responsibilities
- `docker-compose.yml` — service definitions, volumes, networks
- `backend/Dockerfile` — Python image, deps, entrypoint
- `frontend/Dockerfile` — Node build, nginx config
- `frontend/nginx.conf` — reverse proxy to backend
- `backend/docker-entrypoint.sh` — migrations, seed, startup
- `.env.example` — env var documentation
- Operational scripts (`scripts_db.sh`, `scripts_setup.sh`)
- Future CI/CD pipeline

## Inputs
- Deployment requirement or infrastructure change
- New environment variable to add

## Outputs
- Updated Docker files
- Updated `.env.example` (keys only, no values)
- Shell scripts
- CI/CD configuration

## Rules
1. Never put secret values in `docker-compose.yml` — use env var references `${VAR:-default}`
2. Never commit `.env` file
3. Always update `.env.example` when adding new env vars
4. Port changes require updating all docs that reference them
5. Volume changes must preserve existing data paths
6. Docker image changes require `--build` rebuild test

## Validation Checklist
- [ ] `docker compose up -d --build` succeeds
- [ ] All 3 services healthy
- [ ] `curl http://localhost:8091/api/health` → 200
- [ ] `curl -I http://localhost:56173` → 200
- [ ] No secrets in docker-compose diff
- [ ] `.env.example` updated if new vars added

## When to Use
- Changing Docker configuration
- Adding new environment variables
- Setting up CI/CD
- Operational troubleshooting

## When Not to Use
- Application code changes
- Database schema changes

## Related Skills
- `.claude/skills/deployment-review/SKILL.md`
- `.claude/skills/security-audit/SKILL.md`

## Related Hooks
- `.claude/hooks/pre-task.md`
- `.claude/hooks/security-check.md`
