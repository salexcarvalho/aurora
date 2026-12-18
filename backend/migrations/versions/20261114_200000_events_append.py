"""Aurora: aurora_session_events append-only garantido no banco (trigger Postgres)

Revision ID: 20261114_200000_events_append
Revises: 20261114_190000_session_exec
Create Date: 2026-11-14

Antes só o ORM (listeners before_update/before_delete) bloqueava UPDATE/DELETE; SQL direto ainda
alterava a trilha. Em Postgres, a função plpgsql + triggers abaixo rejeitam UPDATE/DELETE (por linha,
inclusive DELETE em cascata vindo de aurora_sessions) e TRUNCATE (por statement). Em SQLite (usado só nos
testes, com o schema criado por `create_all`) a migração é no-op: o ORM segue como guarda lá.

Rollback: `alembic downgrade -1` remove os triggers e a função; a trilha volta a ser protegida só pelo ORM.
Manutenção excepcional (ex.: expurgo legal) exige `ALTER TABLE aurora_session_events DISABLE TRIGGER USER`
por um superusuário, de forma consciente e auditada.
"""

from __future__ import annotations

from alembic import op

revision = "20261114_200000_events_append"
down_revision = "20261114_190000_session_exec"
branch_labels = None
depends_on = None

TABLE = "aurora_session_events"
FUNCTION = "aurora_session_events_append_only"
ROW_TRIGGER = "trg_aurora_session_events_no_mutation"
TRUNCATE_TRIGGER = "trg_aurora_session_events_no_truncate"

CREATE_FUNCTION = f"""
CREATE OR REPLACE FUNCTION {FUNCTION}() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION USING
        MESSAGE = '{TABLE} é append-only - operação ' || TG_OP || ' não permitida',
        ERRCODE = 'restrict_violation';
END;
$$ LANGUAGE plpgsql
"""

CREATE_ROW_TRIGGER = f"""
CREATE TRIGGER {ROW_TRIGGER}
BEFORE UPDATE OR DELETE ON {TABLE}
FOR EACH ROW EXECUTE FUNCTION {FUNCTION}()
"""

CREATE_TRUNCATE_TRIGGER = f"""
CREATE TRIGGER {TRUNCATE_TRIGGER}
BEFORE TRUNCATE ON {TABLE}
FOR EACH STATEMENT EXECUTE FUNCTION {FUNCTION}()
"""


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    if not _is_postgres():
        return
    op.execute(CREATE_FUNCTION)
    op.execute(CREATE_ROW_TRIGGER)
    op.execute(CREATE_TRUNCATE_TRIGGER)


def downgrade() -> None:
    if not _is_postgres():
        return
    op.execute(f"DROP TRIGGER IF EXISTS {TRUNCATE_TRIGGER} ON {TABLE}")
    op.execute(f"DROP TRIGGER IF EXISTS {ROW_TRIGGER} ON {TABLE}")
    op.execute(f"DROP FUNCTION IF EXISTS {FUNCTION}()")
