"""Aurora V3: orca_runs (execuções de planos aprovados em worktrees do Orca)

Revision ID: 20261114_110000_orca_runs
Revises: 20261113_170000
Create Date: 2026-11-14

Rollback: `alembic downgrade 20261113_170000` remove orca_runs. Nenhuma tabela existente é alterada.
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20261114_110000_orca_runs"
down_revision = "20261113_170000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "orca_runs",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("plan_id", sa.String(), nullable=False),
        sa.Column("project_id", sa.String(), nullable=True),
        sa.Column("worktree_path", sa.String(), nullable=True),
        sa.Column("branch", sa.String(), nullable=False),
        sa.Column("state", sa.String(length=20), server_default="dispatched", nullable=False),
        sa.Column("last_snapshot", sa.JSON().with_variant(postgresql.JSONB(), "postgresql"), nullable=True),
        sa.Column("pr_url", sa.String(), nullable=True),
        sa.Column("alerted_state", sa.String(length=20), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["plan_id"], ["aurora_plans.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_orca_runs_plan_id", "orca_runs", ["plan_id"])
    op.create_index("ix_orca_runs_state", "orca_runs", ["state"])
    op.create_index("ix_orca_runs_created_at", "orca_runs", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_orca_runs_created_at", table_name="orca_runs")
    op.drop_index("ix_orca_runs_state", table_name="orca_runs")
    op.drop_index("ix_orca_runs_plan_id", table_name="orca_runs")
    op.drop_table("orca_runs")
