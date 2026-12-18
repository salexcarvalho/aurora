"""persist performance metrics

Revision ID: 20260610_170000
Revises: 20260610_160000
Create Date: 2026-06-11
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260610_170000"
down_revision = "20260610_160000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "performance_metrics",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("metric_type", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("operation", sa.String(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(), nullable=False, server_default="ok"),
        sa.Column("input_tokens_est", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("output_tokens_est", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("context_chars", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cache_hit", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_performance_metrics_metric_type"), "performance_metrics", ["metric_type"])
    op.create_index(op.f("ix_performance_metrics_name"), "performance_metrics", ["name"])
    op.create_index(op.f("ix_performance_metrics_operation"), "performance_metrics", ["operation"])
    op.create_index(op.f("ix_performance_metrics_status"), "performance_metrics", ["status"])
    op.create_index(op.f("ix_performance_metrics_created_at"), "performance_metrics", ["created_at"])


def downgrade() -> None:
    op.drop_index(op.f("ix_performance_metrics_created_at"), table_name="performance_metrics")
    op.drop_index(op.f("ix_performance_metrics_status"), table_name="performance_metrics")
    op.drop_index(op.f("ix_performance_metrics_operation"), table_name="performance_metrics")
    op.drop_index(op.f("ix_performance_metrics_name"), table_name="performance_metrics")
    op.drop_index(op.f("ix_performance_metrics_metric_type"), table_name="performance_metrics")
    op.drop_table("performance_metrics")
