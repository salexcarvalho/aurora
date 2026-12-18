"""Aurora V4: telegram_state (offset do getUpdates, sessão por chat, cursor de alertas)

Revision ID: 20261114_150000_telegram
Revises: 20261114_120000_merge_v2_v3
Create Date: 2026-11-14

Rollback: `alembic downgrade 20261114_120000_merge_v2_v3` remove telegram_state. Nenhuma tabela existente é alterada.
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20261114_150000_telegram"
down_revision = "20261114_120000_merge_v2_v3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "telegram_state",
        sa.Column("key", sa.String(length=120), nullable=False),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("key"),
    )


def downgrade() -> None:
    op.drop_table("telegram_state")
