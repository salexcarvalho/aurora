#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
. .venv/bin/activate

# Cria .env na raiz a partir do exemplo se não existir
if [ ! -f ../.env ]; then
  cp ../.env.example ../.env
  echo "Criado .env a partir de .env.example (sem ANTHROPIC_API_KEY → modo degradado)"
fi

# Gera migration inicial se ainda não houver nenhuma
if [ -z "$(ls -A migrations/versions/*.py 2>/dev/null)" ]; then
  alembic revision --autogenerate -m "init"
fi

alembic upgrade head
python -m app.seed.seed
echo "=== contagem ==="
python - <<'PY'
import asyncio
from sqlalchemy import select, func
from app.db import SessionLocal
from app.models import Agent, Project, Task
async def main():
    async with SessionLocal() as s:
        for m in (Agent, Project, Task):
            n = (await s.execute(select(func.count()).select_from(m))).scalar()
            print(f"{m.__name__}: {n}")
asyncio.run(main())
PY
