"""memory conclave

Revision ID: 20260610_160000
Revises: 20260610_153000
Create Date: 2026-06-10 16:00:00.000000
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260610_160000"
down_revision = "20260610_153000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("briefings", sa.Column("user_id", sa.String(), nullable=True))
    op.create_index("ix_briefings_user_id", "briefings", ["user_id"])
    op.create_foreign_key(
        "fk_briefings_user_id_users",
        "briefings",
        "users",
        ["user_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.add_column("agent_memories", sa.Column("project_id", sa.String(), nullable=True))
    op.add_column("agent_memories", sa.Column("user_id", sa.String(), nullable=True))
    op.add_column("agent_memories", sa.Column("memory_type", sa.String(), nullable=False, server_default="agent"))
    op.add_column("agent_memories", sa.Column("summary", sa.Text(), nullable=True))
    op.add_column("agent_memories", sa.Column("source_type", sa.String(), nullable=True))
    op.add_column("agent_memories", sa.Column("source_id", sa.String(), nullable=True))
    op.add_column("agent_memories", sa.Column("fingerprint", sa.String(), nullable=True))
    op.add_column("agent_memories", sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")))
    op.add_column("agent_memories", sa.Column("tokens_estimate", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("agent_memories", sa.Column("access_count", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("agent_memories", sa.Column("compressed_count", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("agent_memories", sa.Column("last_accessed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("agent_memories", sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_agent_memories_project_id", "agent_memories", ["project_id"])
    op.create_index("ix_agent_memories_user_id", "agent_memories", ["user_id"])
    op.create_index("ix_agent_memories_memory_type", "agent_memories", ["memory_type"])
    op.create_index("ix_agent_memories_source_type", "agent_memories", ["source_type"])
    op.create_index("ix_agent_memories_source_id", "agent_memories", ["source_id"])
    op.create_index("ix_agent_memories_fingerprint", "agent_memories", ["fingerprint"])
    op.create_foreign_key(
        "fk_agent_memories_project_id_projects",
        "agent_memories",
        "projects",
        ["project_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_agent_memories_user_id_users",
        "agent_memories",
        "users",
        ["user_id"],
        ["id"],
        ondelete="CASCADE",
    )


def downgrade() -> None:
    op.drop_constraint("fk_agent_memories_user_id_users", "agent_memories", type_="foreignkey")
    op.drop_constraint("fk_agent_memories_project_id_projects", "agent_memories", type_="foreignkey")
    op.drop_index("ix_agent_memories_fingerprint", table_name="agent_memories")
    op.drop_index("ix_agent_memories_source_id", table_name="agent_memories")
    op.drop_index("ix_agent_memories_source_type", table_name="agent_memories")
    op.drop_index("ix_agent_memories_memory_type", table_name="agent_memories")
    op.drop_index("ix_agent_memories_user_id", table_name="agent_memories")
    op.drop_index("ix_agent_memories_project_id", table_name="agent_memories")
    for column in (
        "expires_at",
        "last_accessed_at",
        "compressed_count",
        "access_count",
        "tokens_estimate",
        "metadata_json",
        "fingerprint",
        "source_id",
        "source_type",
        "summary",
        "memory_type",
        "user_id",
        "project_id",
    ):
        op.drop_column("agent_memories", column)

    op.drop_constraint("fk_briefings_user_id_users", "briefings", type_="foreignkey")
    op.drop_index("ix_briefings_user_id", table_name="briefings")
    op.drop_column("briefings", "user_id")
