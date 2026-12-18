"""Migração 20261115_150000_studio_rounds: SQL offline (Postgres/SQLite), execução real em SQLite e cabeça única."""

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
from alembic.script import ScriptDirectory

from app.config import get_settings
from app.models import AuroraStudioRound

BACKEND_DIR = Path(__file__).resolve().parents[1]
BASE = "20261115_140000_morning_metrics"
CURRENT = "20261115_150000_studio_rounds"
TABLE = "aurora_studio_rounds"
PG_URL = "postgresql+asyncpg://u:p@localhost:5432/db"
SQLITE_URL = "sqlite+aiosqlite:///:memory:"


def _config() -> Config:
    cfg = Config(output_buffer=StringIO())
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    return cfg


def _render(monkeypatch: pytest.MonkeyPatch, url: str, *, down: bool = False) -> str:
    monkeypatch.setattr(get_settings(), "database_url", url)
    cfg = _config()
    if down:
        command.downgrade(cfg, f"{CURRENT}:{BASE}", sql=True)
    else:
        command.upgrade(cfg, f"{BASE}:{CURRENT}", sql=True)
    return cfg.output_buffer.getvalue()


def _load(revision: str):
    path = BACKEND_DIR / "migrations" / "versions" / f"{revision}.py"
    spec = importlib.util.spec_from_file_location(f"migration_{revision}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_cabeca_unica_encadeada_na_anterior_e_id_curto():
    script = ScriptDirectory.from_config(_config())
    assert len(script.get_heads()) == 1  # migrações posteriores encadeiam nesta; a cabeça é checada nelas
    assert script.get_revision(CURRENT).down_revision == BASE
    assert len(CURRENT) <= 32


def test_upgrade_postgres_cria_tabela_com_jsonb_e_cascade(monkeypatch):
    sql = _render(monkeypatch, PG_URL)
    assert f"CREATE TABLE {TABLE}" in sql
    assert "findings JSONB NOT NULL" in sql and "reviewers JSONB NOT NULL" in sql
    assert "REFERENCES aurora_sessions (id) ON DELETE CASCADE" in sql
    assert "uq_aurora_studio_rounds_no UNIQUE (session_id, round_no)" in sql


def test_downgrade_postgres_remove_tabela_e_indices(monkeypatch):
    sql = _render(monkeypatch, PG_URL, down=True)
    assert f"DROP TABLE {TABLE}" in sql
    assert "DROP INDEX ix_aurora_studio_rounds_session_id" in sql


@pytest.mark.parametrize("down", [False, True])
def test_sqlite_renderiza_sem_tipos_so_do_postgres(monkeypatch, down):
    sql = _render(monkeypatch, SQLITE_URL, down=down)
    assert TABLE in sql and "JSONB" not in sql


def test_upgrade_e_downgrade_reais_no_sqlite_batem_com_o_modelo():
    migration = _load(CURRENT)
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE aurora_sessions (id VARCHAR PRIMARY KEY)"))
        with Operations.context(MigrationContext.configure(conn)):
            migration.upgrade()
        columns = {c["name"]: c for c in sa.inspect(conn).get_columns(TABLE)}
        assert set(columns) == {c.name for c in AuroraStudioRound.__table__.columns}
        assert columns["session_id"]["nullable"] is False and columns["prompt_text"]["nullable"] is True
        with Operations.context(MigrationContext.configure(conn)):
            migration.downgrade()
        assert TABLE not in sa.inspect(conn).get_table_names()
