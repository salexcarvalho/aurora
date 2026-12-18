"""Aurora V5: approval_nonces (nonce de aprovação assinada, uso único persistido)

Revision ID: 20261114_160000_aprovacoes
Revises: 20261114_120000_merge_v2_v3
Create Date: 2026-11-14

Rollback: `alembic downgrade -1` remove approval_nonces. Nenhuma tabela existente é alterada.
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20261114_160000_aprovacoes"
down_revision = "20261114_120000_merge_v2_v3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "approval_nonces",
        sa.Column("nonce", sa.String(length=64), nullable=False),
        sa.Column("action", sa.String(length=80), nullable=False),
        sa.Column("payload_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("nonce"),
    )
    op.create_index("ix_approval_nonces_action", "approval_nonces", ["action"])
    op.create_index("ix_approval_nonces_expires_at", "approval_nonces", ["expires_at"])


def downgrade() -> None:
    op.drop_index("ix_approval_nonces_expires_at", table_name="approval_nonces")
    op.drop_index("ix_approval_nonces_action", table_name="approval_nonces")
    op.drop_table("approval_nonces")
