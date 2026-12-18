"""Migração 20261114_200000_events_append: trigger append-only só em Postgres (SQL offline)."""

from io import StringIO
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

from app.config import get_settings

BACKEND_DIR = Path(__file__).resolve().parents[1]
PREVIOUS = "20261114_190000_session_exec"
CURRENT = "20261114_200000_events_append"
PG_URL = "postgresql+asyncpg://u:p@localhost:5432/db"
SQLITE_URL = "sqlite+aiosqlite:///:memory:"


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


def test_upgrade_postgres_cria_funcao_e_triggers(monkeypatch):
    sql = _render(monkeypatch, PG_URL)
    assert "CREATE OR REPLACE FUNCTION aurora_session_events_append_only()" in sql
    assert "RAISE EXCEPTION" in sql
    assert "BEFORE UPDATE OR DELETE ON aurora_session_events" in sql
    assert "FOR EACH ROW EXECUTE FUNCTION aurora_session_events_append_only()" in sql
    assert "BEFORE TRUNCATE ON aurora_session_events" in sql
    assert "FOR EACH STATEMENT EXECUTE FUNCTION aurora_session_events_append_only()" in sql


def test_downgrade_postgres_remove_triggers_e_funcao(monkeypatch):
    sql = _render(monkeypatch, PG_URL, down=True)
    assert "DROP TRIGGER IF EXISTS trg_aurora_session_events_no_truncate ON aurora_session_events" in sql
    assert "DROP TRIGGER IF EXISTS trg_aurora_session_events_no_mutation ON aurora_session_events" in sql
    assert "DROP FUNCTION IF EXISTS aurora_session_events_append_only()" in sql


@pytest.mark.parametrize("down", [False, True])
def test_sqlite_nao_gera_ddl_de_trigger(monkeypatch, down):
    sql = _render(monkeypatch, SQLITE_URL, down=down)
    assert "TRIGGER" not in sql
    assert "FUNCTION" not in sql
