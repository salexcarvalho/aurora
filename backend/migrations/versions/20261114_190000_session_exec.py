"""Aurora: execução de tarefa da sessão orquestradora no Orca (orca_runs.session_task_id)

Revision ID: 20261114_190000_session_exec
Revises: 20261114_180000_aurora_session
Create Date: 2026-11-14

Rollback: `alembic downgrade -1` remove `session_task_id` e volta `plan_id` a NOT NULL. Antes do
downgrade, runs de tarefa da sessão (plan_id nulo) precisam ser removidos.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20261114_190000_session_exec"
down_revision = "20261114_180000_aurora_session"
branch_labels = None
depends_on = None

TABLE = "orca_runs"
FK_NAME = "fk_orca_runs_session_task_id_aurora_session_tasks"
INDEX_NAME = "ix_orca_runs_session_task_id"


def upgrade() -> None:
    op.alter_column(TABLE, "plan_id", existing_type=sa.String(), nullable=True)
    op.add_column(TABLE, sa.Column("session_task_id", sa.String(), nullable=True))
    op.create_foreign_key(FK_NAME, TABLE, "aurora_session_tasks", ["session_task_id"], ["id"], ondelete="SET NULL")
    op.create_index(INDEX_NAME, TABLE, ["session_task_id"])


def downgrade() -> None:
    op.drop_index(INDEX_NAME, table_name=TABLE)
    op.drop_constraint(FK_NAME, TABLE, type_="foreignkey")
    op.drop_column(TABLE, "session_task_id")
    op.alter_column(TABLE, "plan_id", existing_type=sa.String(), nullable=False)
