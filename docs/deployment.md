# Deployment Guide

How to deploy Aurora locally with Docker Compose.

## Architecture

```
docker-compose.yml
├── db          — postgres:16, port 5432, volume: pgdata
├── backend     — Python/FastAPI, port 8091, builds from backend/Dockerfile
└── frontend    — nginx + React SPA, port 56173, builds from frontend/Dockerfile
```

## Deploy / Update

```bash
# Full rebuild (after code changes)
docker compose down
docker compose up -d --build

# Restart without rebuild (env change only)
docker compose down
docker compose up -d

# Check status
docker compose ps
docker compose logs backend --tail=50
docker compose logs frontend --tail=20
```

## Health Verification

```bash
# Backend health
curl http://localhost:8091/api/health
# Expected: {"status":"ok"}

# Frontend
curl -I http://localhost:56173
# Expected: HTTP/1.1 200 OK

# Database connectivity (via backend)
curl http://localhost:8091/api/health
# If DB is down, backend returns 503
```

## Database Migrations

Migrations run automatically on backend container startup via `docker-entrypoint.sh`.

Manual migration:
```bash
# Inside container
docker compose exec backend alembic upgrade head

# Or via local alembic (with DB_URL set)
cd backend && alembic upgrade head
```

## Environment Variables

All variables defined in `.env` (not committed). See `.env.example` for keys.

```bash
# Copy template
cp .env.example .env

# Critical required variables
JWT_SECRET_KEY=<generate: python -c "import secrets; print(secrets.token_hex(32))">
DATABASE_URL=postgresql+asyncpg://jarvis:jarvis@db/jarvis
FRONTEND_ORIGIN=http://localhost:56173
```

## Volumes

| Volume | Purpose | Path in container |
|--------|---------|-------------------|
| `pgdata` | PostgreSQL data | `/var/lib/postgresql/data` |

## Logs

```bash
# Backend logs
docker compose logs backend -f

# All services
docker compose logs -f

# Last 100 lines backend
docker compose logs backend --tail=100
```

## Stopping

```bash
# Stop containers (preserve data)
docker compose down

# Stop and remove volumes (DESTROYS DATABASE)
docker compose down -v  # ⚠️ use only for full reset
```

## Troubleshooting

See `docs/troubleshooting.md`.
