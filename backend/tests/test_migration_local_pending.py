"""Migração 20261115_100000_local_pending: SQL offline (Postgres/SQLite) e execução real em SQLite."""

from __future__ import annotations

import importlib.util
from io import StringIO
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations

from app.config import get_settings
from app.db import Base
from app.models import LocalActionPending

BACKEND_DIR = Path(__file__).resolve().parents[1]
PREVIOUS = "20261114_200000_events_append"
CURRENT = "20261115_100000_local_pending"
PG_URL = "postgresql+asyncpg://u:p@localhost:5432/db"
SQLITE_URL = "sqlite+aiosqlite:///:memory:"
TABLE = "local_action_pending"


def _render(monkeypatch: pytest.MonkeyPatch, url: str, *, down: bool = False) -> str:
    monkeypatch.setattr(get_settings(), "database_url", url)
    buffer = StringIO()
    cfg = Config(output_buffer=buffer)
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    if down:
        command.downgrade(cfg, f"{CURRENT}:{PREVIOUS}", sql=True)
    else:
        command.upgrade(cfg, f"{PREVIOUS}:{CURRENT}", sql=True)
    return buffer.getvalue()


def _migration():
    path = BACKEND_DIR / "migrations" / "versions" / f"{CURRENT}.py"
    spec = importlib.util.spec_from_file_location("local_pending_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_upgrade_postgres_creates_table_and_indexes(monkeypatch):
    sql = _render(monkeypatch, PG_URL)
    assert f"CREATE TABLE {TABLE}" in sql and "JSONB" in sql
    assert "ix_local_action_pending_user_id" in sql and "ix_local_action_pending_state" in sql


def test_downgrade_postgres_drops_table(monkeypatch):
    sql = _render(monkeypatch, PG_URL, down=True)
    assert f"DROP TABLE {TABLE}" in sql and "DROP INDEX ix_local_action_pending_state" in sql


@pytest.mark.parametrize("down", [False, True])
def test_sqlite_renders_without_postgres_only_types(monkeypatch, down):
    sql = _render(monkeypatch, SQLITE_URL, down=down)
    assert TABLE in sql and "JSONB" not in sql


def test_upgrade_and_downgrade_run_on_real_sqlite_and_match_the_model():
    migration = _migration()
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE users (id VARCHAR PRIMARY KEY)"))
        with Operations.context(MigrationContext.configure(conn)):
            migration.upgrade()
        inspector = sa.inspect(conn)
        columns = {col["name"]: col for col in inspector.get_columns(TABLE)}
        model_columns = {col.name: col for col in LocalActionPending.__table__.columns}
        assert set(columns) == set(model_columns)
        assert {name for name, col in columns.items() if not col["nullable"]} == {
            name for name, col in model_columns.items() if not col.nullable
        }
        assert {idx["name"] for idx in inspector.get_indexes(TABLE)} == {
            "ix_local_action_pending_user_id",
            "ix_local_action_pending_state",
        }
        with Operations.context(MigrationContext.configure(conn)):
            migration.downgrade()
        assert TABLE not in sa.inspect(conn).get_table_names()


def test_model_is_registered_in_metadata():
    assert TABLE in Base.metadata.tables
