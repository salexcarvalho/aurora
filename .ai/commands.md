# Commands

## Install

```bash
# Python venv (backend)
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e "backend/.[dev]"

# Optional: browser automation
pip install -e "backend/.[automation]"
playwright install chromium

# Node (frontend)
cd frontend && npm install
```

## Development

```bash
# Docker (recommended — starts db + backend + frontend)
docker compose up -d --build

# Backend only (local)
cd backend
source ../.venv/bin/activate
uvicorn app.main:app --reload --port 8091

# Frontend only (local)
cd frontend
npm run dev   # → http://localhost:5173
```

## Build

```bash
# Frontend production build
cd frontend && npm run build

# Docker images
docker compose build
docker compose build backend   # rebuild backend only
docker compose build frontend  # rebuild frontend only
```

## Test

```bash
# Backend — all tests (no LLM calls)
cd backend && pytest

# Backend — with LLM integration tests (requires API key)
cd backend && pytest -m llm

# Backend — with coverage
cd backend && pytest --cov=app --cov-report=term-missing

# Backend — specific file
cd backend && pytest tests/test_briefing.py -v

# Frontend
cd frontend && npm run test          # run once
cd frontend && npm run test:watch    # watch mode
```

## Lint

```bash
# Backend (no linter configured — add ruff or flake8 if needed)
# TBD

# Frontend
cd frontend && npx tsc --noEmit    # type check only
```

## Format

```bash
# TBD — no formatter configured
# Recommended: add ruff format (backend) + prettier (frontend)
```

## Database

```bash
# Apply all migrations
cd backend && alembic upgrade head

# Check current migration
cd backend && alembic current

# Create new migration (auto-generate)
cd backend && alembic revision --autogenerate -m "description"

# Rollback one step
cd backend && alembic downgrade -1

# Run seed manually
cd backend && python -m app.seed.seed

# Scripts
cd backend && bash scripts_db.sh
cd backend && bash scripts_setup.sh
```

## Docker

```bash
# Start all services
docker compose up -d --build

# Stop all services
docker compose down

# Stop and remove volumes (DESTRUCTIVE — deletes DB data)
docker compose down -v

# Restart specific service
docker compose restart backend

# View logs
docker compose logs -f backend
docker compose logs -f frontend
docker compose logs -f db

# Status
docker compose ps

# Execute command in running container
docker compose exec backend alembic current
docker compose exec backend python -m app.seed.seed
docker compose exec db psql -U jarvis -d aurora
```

## Deploy

```bash
# Full rebuild and redeploy
docker compose up -d --build

# Rebuild only frontend (e.g., after UI changes)
docker compose up -d --build frontend

# Check migration state before deploy
docker compose exec backend alembic current
```

## Troubleshooting

```bash
# View all service logs
docker compose logs

# Check if DB is ready
docker compose exec db pg_isready -U jarvis -d jarvis

# Inspect container
docker compose exec backend bash

# Check API health
curl http://localhost:8091/api/health

# Check frontend
curl -I http://localhost:56173

# API docs
open http://localhost:8091/docs
```
