"""add safe user tool shortcuts

Revision ID: 20260714_190000
Revises: 20260714_160000
Create Date: 2026-07-14
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260714_190000"
down_revision = "20260714_160000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_tool_shortcuts",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("user_id", sa.String(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("normalized_name", sa.String(length=120), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("target", sa.String(length=2000), nullable=False),
        sa.Column("permission_code", sa.String(length=120), nullable=False, server_default="automations.*"),
        sa.Column("risk", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "normalized_name", name="uq_user_tool_shortcut_name"),
    )
    op.create_index(
        "ix_user_tool_shortcuts_user_id", "user_tool_shortcuts", ["user_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_user_tool_shortcuts_user_id", table_name="user_tool_shortcuts")
    op.drop_table("user_tool_shortcuts")
