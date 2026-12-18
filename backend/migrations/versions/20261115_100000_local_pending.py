"""Agentes locais: local_action_pending (pedidos R2 aguardando aprovação por voz)

Revision ID: 20261115_100000_local_pending
Revises: 20261114_200000_events_append
Create Date: 2026-11-15

Rollback: `alembic downgrade -1` remove local_action_pending. Nenhuma tabela existente é alterada.
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20261115_100000_local_pending"
down_revision = "20261114_200000_events_append"
branch_labels = None
depends_on = None

TABLE = "local_action_pending"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("user_id", sa.String(), nullable=True),
        sa.Column("conversation_id", sa.String(length=64), nullable=True),
        sa.Column("agent", sa.String(length=40), nullable=False),
        sa.Column("verb", sa.String(length=60), nullable=False),
        sa.Column("params", sa.JSON().with_variant(postgresql.JSONB(), "postgresql"), nullable=False),
        sa.Column("preview", sa.Text(), nullable=False),
        sa.Column("preview_hash", sa.String(length=64), nullable=False),
        sa.Column("state", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_local_action_pending_user_id", TABLE, ["user_id"])
    op.create_index("ix_local_action_pending_state", TABLE, ["state"])


def downgrade() -> None:
    op.drop_index("ix_local_action_pending_state", table_name=TABLE)
    op.drop_index("ix_local_action_pending_user_id", table_name=TABLE)
    op.drop_table(TABLE)
