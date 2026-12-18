"""Migração 20261118_100000_proj_discovery: colunas de presença em `projects` e tabela `project_worktrees` (AC22)."""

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
from app.models import Project, ProjectWorktree

BACKEND_DIR = Path(__file__).resolve().parents[1]
BASE = "20261116_100000_proj_workspace"
CURRENT = "20261118_100000_proj_discovery"
PG_URL = "postgresql+asyncpg://u:p@localhost:5432/db"
NEW_COLUMNS = {
    "path_canonical",
    "host_project_id",
    "disk_status",
    "discovered_source",
    "first_seen_at",
    "last_seen_at",
    "missing_scans",
    "git_branch",
    "last_commit_at",
}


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


def _run(conn, fn) -> None:
    with Operations.context(MigrationContext.configure(conn)):
        fn()


def _columns(conn, table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(conn).get_columns(table)}


def test_encadeada_na_anterior_e_id_curto():
    script = ScriptDirectory.from_config(_config())
    assert len(script.get_heads()) == 1
    assert script.get_revision(CURRENT).down_revision == BASE
    assert len(CURRENT) <= 32


def test_upgrade_postgres_so_adiciona(monkeypatch):
    up = _render(monkeypatch, down=False)
    for column in NEW_COLUMNS:
        assert f"ADD COLUMN {column} " in up
    assert "missing_scans INTEGER DEFAULT '0' NOT NULL" in up
    assert "CREATE TABLE project_worktrees" in up and "ON DELETE CASCADE" in up
    assert "CREATE INDEX ix_projects_disk_status ON projects (disk_status)" in up
    assert "CREATE INDEX ix_projects_last_commit_at ON projects (last_commit_at)" in up
    assert "UNIQUE (path_canonical)" in up and "uq_projects_path_canonical" in up
    for forbidden in ("DROP ", "DELETE FROM", "ALTER COLUMN"):
        assert forbidden not in up


def test_downgrade_postgres_apaga_so_descobertos_e_reverte_tudo(monkeypatch):
    down = _render(monkeypatch, down=True)
    assert "DELETE FROM projects WHERE discovered_source = 'disco'" in down
    assert "UPDATE tasks SET project_id = NULL" in down and "UPDATE agent_memories SET project_id = NULL" in down
    assert "DROP TABLE project_worktrees" in down
    assert down.index("DELETE FROM projects") < down.index("DROP COLUMN path_canonical")
    for column in NEW_COLUMNS:
        assert f"DROP COLUMN {column}" in down


def test_modelos_batem_com_a_migracao():
    assert NEW_COLUMNS <= set(Project.__table__.columns.keys())
    assert Project.__table__.columns["path_canonical"].unique is True
    assert Project.__table__.columns["missing_scans"].nullable is False
    assert {c.name for c in ProjectWorktree.__table__.columns} == {
        "id",
        "project_id",
        "path_canonical",
        "branch",
        "disk_status",
        "last_seen_at",
    }


def _legacy_schema(conn) -> None:
    conn.execute(sa.text("PRAGMA foreign_keys = ON"))
    conn.execute(sa.text("CREATE TABLE projects (id VARCHAR PRIMARY KEY, name VARCHAR NOT NULL UNIQUE)"))
    conn.execute(sa.text("CREATE TABLE tasks (id VARCHAR PRIMARY KEY, project_id VARCHAR, project_name VARCHAR)"))
    conn.execute(sa.text("CREATE TABLE agent_memories (id VARCHAR PRIMARY KEY, project_id VARCHAR)"))


def test_upgrade_e_downgrade_reais_com_dados_preservam_o_que_nao_e_descoberto():
    migration = _load()
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        _legacy_schema(conn)
        conn.execute(sa.text("INSERT INTO projects (id, name) VALUES ('yaml', 'Do YAML'), ('manual', 'Manual')"))
        conn.execute(sa.text("INSERT INTO tasks VALUES ('t1', 'yaml', 'Do YAML')"))

        _run(conn, migration.upgrade)
        assert NEW_COLUMNS <= _columns(conn, "projects")
        assert {"project_id", "path_canonical", "branch", "disk_status", "last_seen_at"} <= _columns(
            conn, "project_worktrees"
        )
        # Sem backfill: linhas antigas ficam com tudo nulo e missing_scans = 0.
        old = conn.execute(sa.text("SELECT disk_status, discovered_source, missing_scans FROM projects")).all()
        assert set(old) == {(None, None, 0)}

        conn.execute(
            sa.text(
                "INSERT INTO projects (id, name, discovered_source, disk_status, path_canonical) "
                "VALUES ('d1', 'Descoberto', 'disco', 'ativo', '/x/d1')"
            )
        )
        conn.execute(
            sa.text("INSERT INTO project_worktrees (id, project_id, path_canonical) VALUES ('w', 'yaml', '/x/w')")
        )
        conn.execute(sa.text("INSERT INTO tasks VALUES ('t2', 'd1', 'Descoberto')"))
        conn.execute(sa.text("INSERT INTO agent_memories VALUES ('m1', 'd1')"))
        with pytest.raises(sa.exc.IntegrityError):
            conn.execute(
                sa.text("INSERT INTO projects (id, name, path_canonical) VALUES ('d2', 'Outro', '/x/d1')")
            )

    with engine.begin() as conn:
        _run(conn, migration.downgrade)
        assert not NEW_COLUMNS & _columns(conn, "projects")
        assert "project_worktrees" not in sa.inspect(conn).get_table_names()
        assert {r[0] for r in conn.execute(sa.text("SELECT id FROM projects"))} == {"yaml", "manual"}
        tasks = {r[0]: (r[1], r[2]) for r in conn.execute(sa.text("SELECT id, project_id, project_name FROM tasks"))}
        assert tasks == {"t1": ("yaml", "Do YAML"), "t2": (None, "Descoberto")}  # texto preservado, vínculo zerado
        assert conn.execute(sa.text("SELECT project_id FROM agent_memories")).scalar_one() is None

    with engine.begin() as conn:  # reversível: sobe de novo sem erro
        _run(conn, migration.upgrade)
        assert NEW_COLUMNS <= _columns(conn, "projects")
