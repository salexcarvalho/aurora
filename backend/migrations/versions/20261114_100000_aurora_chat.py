"""Aurora V2 · conversas e mensagens (histórico multi-turno com resumo)

Revision ID: 20261114_100000
Revises: 20261113_170000

Rollback: `alembic downgrade 20261113_170000` remove aurora_messages e aurora_conversations.
Nenhuma tabela existente é alterada.
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "20261114_100000"
down_revision = "20261113_170000"
branch_labels = None
depends_on = None

JSONType = sa.JSON().with_variant(JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "aurora_conversations",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("session_id", sa.String(), nullable=False),
        sa.Column("user_id", sa.String(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("channel", sa.String(length=20), nullable=False, server_default="cockpit"),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("summarized_upto_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("session_id", name="uq_aurora_conversations_session_id"),
    )
    op.create_index("ix_aurora_conversations_user_id", "aurora_conversations", ["user_id"])
    op.create_table(
        "aurora_messages",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column(
            "conversation_id",
            sa.Integer(),
            sa.ForeignKey("aurora_conversations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("role", sa.String(length=10), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("tool_calls_json", JSONType, nullable=True),
        sa.Column("plan_id", sa.String(), nullable=True),
        sa.Column("tokens_est", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cost_usd", sa.Float(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_aurora_messages_conversation_id", "aurora_messages", ["conversation_id"])


def downgrade() -> None:
    op.drop_index("ix_aurora_messages_conversation_id", table_name="aurora_messages")
    op.drop_table("aurora_messages")
    op.drop_index("ix_aurora_conversations_user_id", table_name="aurora_conversations")
    op.drop_table("aurora_conversations")
