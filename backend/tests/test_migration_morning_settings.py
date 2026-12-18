"""Migração 20261115_120000_morning_settings: SQL offline (Postgres/SQLite), execução real em SQLite e cabeça única."""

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
from app.db import Base
from app.models import MorningBriefingAck, MorningSettings

BACKEND_DIR = Path(__file__).resolve().parents[1]
PREVIOUS = "20261115_100000_local_pending"
CURRENT = "20261115_120000_morning_settings"
METRICS = "20261115_140000_morning_metrics"
PG_URL = "postgresql+asyncpg://u:p@localhost:5432/db"
SQLITE_URL = "sqlite+aiosqlite:///:memory:"
TABLES = {"morning_settings": MorningSettings, "morning_briefing_acks": MorningBriefingAck}


def _config() -> Config:
    cfg = Config(output_buffer=StringIO())
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    return cfg


def _render(monkeypatch: pytest.MonkeyPatch, url: str, *, down: bool = False) -> str:
    monkeypatch.setattr(get_settings(), "database_url", url)
    cfg = _config()
    if down:
        command.downgrade(cfg, f"{CURRENT}:{PREVIOUS}", sql=True)
    else:
        command.upgrade(cfg, f"{PREVIOUS}:{CURRENT}", sql=True)
    return cfg.output_buffer.getvalue()


def _migration(revision: str = CURRENT):
    path = BACKEND_DIR / "migrations" / "versions" / f"{revision}.py"
    spec = importlib.util.spec_from_file_location(f"migration_{revision}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_cabeca_unica_e_encadeada_na_anterior():
    script = ScriptDirectory.from_config(_config())
    assert len(script.get_heads()) == 1
    assert script.get_revision(CURRENT).down_revision == PREVIOUS


def test_upgrade_postgres_cria_as_tabelas_com_jsonb_e_chave_composta(monkeypatch):
    sql = _render(monkeypatch, url=PG_URL)
    assert "CREATE TABLE morning_settings" in sql and "JSONB" in sql
    assert "CREATE TABLE morning_briefing_acks" in sql and "PRIMARY KEY (user_id, ack_date)" in sql
    assert "azure_pat_ciphertext TEXT" in sql


def test_downgrade_postgres_remove_as_tabelas(monkeypatch):
    sql = _render(monkeypatch, url=PG_URL, down=True)
    assert "DROP TABLE morning_briefing_acks" in sql and "DROP TABLE morning_settings" in sql


@pytest.mark.parametrize("down", [False, True])
def test_sqlite_renderiza_sem_tipos_so_do_postgres(monkeypatch, down):
    sql = _render(monkeypatch, url=SQLITE_URL, down=down)
    assert "morning_settings" in sql and "JSONB" not in sql


def test_upgrade_e_downgrade_reais_no_sqlite_batem_com_o_modelo():
    migration = _migration()
    metrics = _migration(METRICS)  # colunas acrescentadas depois; o modelo já as inclui
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE users (id VARCHAR PRIMARY KEY)"))
        with Operations.context(MigrationContext.configure(conn)):
            migration.upgrade()
            metrics.upgrade()
        inspector = sa.inspect(conn)
        for name, model in TABLES.items():
            columns = {col["name"]: col for col in inspector.get_columns(name)}
            expected = {col.name: col for col in model.__table__.columns}
            assert set(columns) == set(expected)
            assert {n for n, c in columns.items() if not c["nullable"]} == {
                n for n, c in expected.items() if not c.nullable
            }
            assert inspector.get_pk_constraint(name)["constrained_columns"] == [
                col.name for col in model.__table__.primary_key.columns
            ]
        with Operations.context(MigrationContext.configure(conn)):
            metrics.downgrade()
            migration.downgrade()
        assert not set(TABLES) & set(sa.inspect(conn).get_table_names())


def test_modelos_registrados_no_metadata():
    assert set(TABLES) <= set(Base.metadata.tables)
