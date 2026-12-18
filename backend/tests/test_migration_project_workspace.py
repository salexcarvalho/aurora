"""Migração 20261116_100000_proj_workspace: coluna opcional `projects.workspace` (Estúdio v2, D-07)."""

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
from app.models import Project

BACKEND_DIR = Path(__file__).resolve().parents[1]
BASE = "20261115_150000_studio_rounds"
CURRENT = "20261116_100000_proj_workspace"
PG_URL = "postgresql+asyncpg://u:p@localhost:5432/db"


def _config() -> Config:
    cfg = Config(output_buffer=StringIO())
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    return cfg


def _render(monkeypatch: pytest.MonkeyPatch, *, down: bool) -> str:
    monkeypatch.setattr(get_settings(), "database_url", PG_URL)
    cfg = _config()
    if down:
        command.downgrade(cfg, f"{CURRENT}:{BASE}", sql=True)
    else:
        command.upgrade(cfg, f"{BASE}:{CURRENT}", sql=True)
    return cfg.output_buffer.getvalue()


def _load():
    path = BACKEND_DIR / "migrations" / "versions" / f"{CURRENT}.py"
    spec = importlib.util.spec_from_file_location(f"migration_{CURRENT}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_cabeca_unica_encadeada_na_anterior_e_id_curto():
    script = ScriptDirectory.from_config(_config())
    assert len(script.get_heads()) == 1  # a cabeça avança com migrações novas; a ligação à anterior é fixa
    assert script.get_revision(CURRENT).down_revision == BASE
    assert len(CURRENT) <= 32


def test_upgrade_e_downgrade_postgres_so_mexem_na_coluna(monkeypatch):
    up = _render(monkeypatch, down=False)
    assert "ALTER TABLE projects ADD COLUMN workspace VARCHAR(300)" in up
    down = _render(monkeypatch, down=True)
    assert "ALTER TABLE projects DROP COLUMN workspace" in down


def test_modelo_tem_a_coluna_nula_por_padrao():
    column = Project.__table__.columns["workspace"]
    assert column.nullable is True and column.type.length == 300


def test_upgrade_e_downgrade_reais_no_sqlite():
    migration = _load()
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE projects (id VARCHAR PRIMARY KEY)"))
        with Operations.context(MigrationContext.configure(conn)):
            migration.upgrade()
        assert "workspace" in {c["name"] for c in sa.inspect(conn).get_columns("projects")}
        with Operations.context(MigrationContext.configure(conn)):
            migration.downgrade()
        assert "workspace" not in {c["name"] for c in sa.inspect(conn).get_columns("projects")}
