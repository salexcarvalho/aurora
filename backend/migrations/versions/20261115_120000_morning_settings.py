"""Bom dia da Aurora: morning_settings (rotina + Azure DevOps) e morning_briefing_acks

Revision ID: 20261115_120000_morning_settings
Revises: 20261115_100000_local_pending
Create Date: 2026-11-15

Rollback: `alembic downgrade -1` remove as duas tabelas. Nenhuma tabela existente é alterada.
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20261115_120000_morning_settings"
down_revision = "20261115_100000_local_pending"
branch_labels = None
depends_on = None

SETTINGS = "morning_settings"
ACKS = "morning_briefing_acks"


def _json() -> sa.types.TypeEngine:
    return sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        SETTINGS,
        sa.Column("user_id", sa.String(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("run_at", sa.String(length=5), nullable=False, server_default="07:10"),
        sa.Column("weekdays", _json(), nullable=False),
        sa.Column("speak_on_greeting", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("azure_organization", sa.String(length=120), nullable=True),
        sa.Column("azure_projects", _json(), nullable=False),
        sa.Column("azure_pat_ciphertext", sa.Text(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id"),
    )
    op.create_table(
        ACKS,
        sa.Column("user_id", sa.String(), nullable=False),
        sa.Column("ack_date", sa.Date(), nullable=False),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id", "ack_date"),
    )


def downgrade() -> None:
    op.drop_table(ACKS)
    op.drop_table(SETTINGS)
