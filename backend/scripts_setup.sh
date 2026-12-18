#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --quiet --upgrade pip
pip install --quiet -e '.[dev]'
echo "=== installed ==="
python -c "import fastapi, sqlalchemy, asyncpg, alembic, anthropic, sse_starlette; print('imports ok')"
