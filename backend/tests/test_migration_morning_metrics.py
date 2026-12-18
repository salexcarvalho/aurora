"""Migração 20261115_140000_morning_metrics: SQL offline (Postgres/SQLite), execução real em SQLite e cabeça única."""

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
from app.models import MorningSettings

BACKEND_DIR = Path(__file__).resolve().parents[1]
BASE = "20261115_120000_morning_settings"
CURRENT = "20261115_140000_morning_metrics"
PG_URL = "postgresql+asyncpg://u:p@localhost:5432/db"
SQLITE_URL = "sqlite+aiosqlite:///:memory:"
NEW_COLUMNS = {"metrics_sources", "github_token_ciphertext"}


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


def test_cabeca_unica_e_encadeada_na_anterior():
    script = ScriptDirectory.from_config(_config())
    assert len(script.get_heads()) == 1  # a cabeça avança com migrações novas; a ligação à anterior é fixa
    assert script.get_revision(CURRENT).down_revision == BASE


def test_upgrade_postgres_adiciona_colunas_com_jsonb(monkeypatch):
    sql = _render(monkeypatch, PG_URL)
    assert "ALTER TABLE morning_settings ADD COLUMN metrics_sources JSONB DEFAULT '[]' NOT NULL" in sql
    assert "ADD COLUMN github_token_ciphertext TEXT" in sql


def test_downgrade_postgres_remove_as_colunas(monkeypatch):
    sql = _render(monkeypatch, PG_URL, down=True)
    assert "DROP COLUMN github_token_ciphertext" in sql and "DROP COLUMN metrics_sources" in sql


@pytest.mark.parametrize("down", [False, True])
def test_sqlite_renderiza_sem_tipos_so_do_postgres(monkeypatch, down):
    sql = _render(monkeypatch, SQLITE_URL, down=down)
    assert "metrics_sources" in sql and "JSONB" not in sql


def test_upgrade_e_downgrade_reais_no_sqlite_batem_com_o_modelo():
    base, current = _load(BASE), _load(CURRENT)
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE users (id VARCHAR PRIMARY KEY)"))
        with Operations.context(MigrationContext.configure(conn)):
            base.upgrade()
            current.upgrade()
        columns = {c["name"]: c for c in sa.inspect(conn).get_columns("morning_settings")}
        assert set(columns) == {c.name for c in MorningSettings.__table__.columns}
        assert NEW_COLUMNS <= set(columns)
        assert columns["metrics_sources"]["nullable"] is False
        assert columns["github_token_ciphertext"]["nullable"] is True
        with Operations.context(MigrationContext.configure(conn)):
            current.downgrade()
        assert not NEW_COLUMNS & {c["name"] for c in sa.inspect(conn).get_columns("morning_settings")}
