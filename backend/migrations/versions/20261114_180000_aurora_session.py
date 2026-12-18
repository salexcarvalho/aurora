"""Aurora: sessão persistente orquestrada (Opus) com tarefas, handoffs e eventos append-only

Revision ID: 20261114_180000_aurora_session
Revises: 20261114_170000_merge_v5
Create Date: 2026-11-14

Rollback: `alembic downgrade -1` remove as 7 tabelas aurora_session*. Nenhuma tabela existente é alterada.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


revision = "20261114_180000_aurora_session"
down_revision = "20261114_170000_merge_v5"
branch_labels = None
depends_on = None

JSONType = sa.JSON().with_variant(JSONB(), "postgresql")
SESSION_FK = "aurora_sessions.id"
TASK_FK = "aurora_session_tasks.id"


def _session_fk() -> sa.Column:
    return sa.Column("session_id", sa.String(), sa.ForeignKey(SESSION_FK, ondelete="CASCADE"), nullable=False)


def _tables() -> list[str]:
    return [
        "aurora_session_events",
        "aurora_session_handoffs",
        "aurora_session_artifacts",
        "aurora_session_tasks",
        "aurora_session_decisions",
        "aurora_session_contexts",
        "aurora_sessions",
    ]


def upgrade() -> None:
    op.create_table(
        "aurora_sessions",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("project_id", sa.String(), nullable=True),
        sa.Column("orchestrator_model", sa.String(length=40), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="active", nullable=False),
        sa.Column("owner_user_id", sa.String(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_aurora_sessions_status", "aurora_sessions", ["status"])
    op.create_index("ix_aurora_sessions_owner_user_id", "aurora_sessions", ["owner_user_id"])

    op.create_table(
        "aurora_session_contexts",
        sa.Column("id", sa.String(), nullable=False),
        _session_fk(),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("active", sa.Boolean(), server_default="1", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_aurora_session_contexts_session_id", "aurora_session_contexts", ["session_id"])

    op.create_table(
        "aurora_session_decisions",
        sa.Column("id", sa.String(), nullable=False),
        _session_fk(),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("alternatives", JSONType, nullable=False),
        sa.Column("status", sa.String(length=20), server_default="proposed", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_aurora_session_decisions_session_id", "aurora_session_decisions", ["session_id"])

    op.create_table(
        "aurora_session_tasks",
        sa.Column("id", sa.String(), nullable=False),
        _session_fk(),
        sa.Column("objective", sa.Text(), nullable=False),
        sa.Column("minimal_context", sa.Text(), nullable=False),
        sa.Column("limits", JSONType, nullable=False),
        sa.Column("acceptance_criteria", JSONType, nullable=False),
        sa.Column("worktree", sa.String(length=300), nullable=True),
        sa.Column("executor_model", sa.String(length=40), nullable=False),
        sa.Column("risk", sa.String(length=10), server_default="medium", nullable=False),
        sa.Column("mechanical", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("sensitive_actions", JSONType, nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_aurora_session_tasks_session_id", "aurora_session_tasks", ["session_id"])
    op.create_index("ix_aurora_session_tasks_status", "aurora_session_tasks", ["status"])

    op.create_table(
        "aurora_session_artifacts",
        sa.Column("id", sa.String(), nullable=False),
        _session_fk(),
        sa.Column("task_id", sa.String(), sa.ForeignKey(TASK_FK, ondelete="SET NULL"), nullable=True),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("label", sa.String(length=200), nullable=False),
        sa.Column("uri", sa.String(length=1000), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_aurora_session_artifacts_session_id", "aurora_session_artifacts", ["session_id"])
    op.create_index("ix_aurora_session_artifacts_task_id", "aurora_session_artifacts", ["task_id"])

    op.create_table(
        "aurora_session_handoffs",
        sa.Column("id", sa.String(), nullable=False),
        _session_fk(),
        sa.Column("task_id", sa.String(), sa.ForeignKey(TASK_FK, ondelete="CASCADE"), nullable=False),
        sa.Column("from_role", sa.String(length=60), nullable=False),
        sa.Column("to_role", sa.String(length=60), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("artifacts", JSONType, nullable=False),
        sa.Column("next_steps", JSONType, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_aurora_session_handoffs_session_id", "aurora_session_handoffs", ["session_id"])
    op.create_index("ix_aurora_session_handoffs_task_id", "aurora_session_handoffs", ["task_id"])

    op.create_table(
        "aurora_session_events",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        _session_fk(),
        sa.Column("type", sa.String(length=60), nullable=False),
        sa.Column("payload", JSONType, nullable=False),
        sa.Column("actor", sa.String(length=80), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_aurora_session_events_session_id", "aurora_session_events", ["session_id"])
    op.create_index("ix_aurora_session_events_type", "aurora_session_events", ["type"])


def downgrade() -> None:
    for table in _tables():
        op.drop_table(table)
