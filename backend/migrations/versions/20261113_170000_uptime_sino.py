"""Aurora · L5/L7: disponibilidade (uptime_checks, uptime_incidents) e marca de leitura do sino

Revision ID: 20261113_170000
Revises: 20261113_160000
Create Date: 2026-11-13

Rollback: `alembic downgrade 20261113_160000` remove uptime_checks, uptime_incidents e
aurora_alert_seen. Nenhuma tabela existente é alterada.
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20261113_170000"
down_revision = "20261113_160000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "uptime_checks",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("target_id", sa.String(length=80), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ok", sa.Boolean(), nullable=False),
        sa.Column("status_code", sa.Integer(), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("error", sa.String(length=300), nullable=True),
        sa.Column("tls_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_uptime_checks_target_checked", "uptime_checks", ["target_id", "checked_at"])
    op.create_index("ix_uptime_checks_checked_at", "uptime_checks", ["checked_at"])

    op.create_table(
        "uptime_incidents",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("target_id", sa.String(length=80), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False, server_default="down"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_uptime_incidents_target_ended", "uptime_incidents", ["target_id", "ended_at"])

    op.create_table(
        "aurora_alert_seen",
        sa.Column("user_id", sa.String(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("seen_until", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("user_id"),
    )


def downgrade() -> None:
    op.drop_table("aurora_alert_seen")
    op.drop_index("ix_uptime_incidents_target_ended", table_name="uptime_incidents")
    op.drop_table("uptime_incidents")
    op.drop_index("ix_uptime_checks_checked_at", table_name="uptime_checks")
    op.drop_index("ix_uptime_checks_target_checked", table_name="uptime_checks")
    op.drop_table("uptime_checks")
