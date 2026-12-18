"""Aurora · L3: alertas meteorológicos do município (INMET e Defesa Civil/IDAP)

Revision ID: 20261113_150000
Revises: 20261113_140000_v1_projects
Create Date: 2026-11-13

Rollback: `alembic downgrade 20261113_140000_v1_projects` remove a tabela weather_alerts.
Nenhuma tabela existente é alterada.
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20261113_150000"
down_revision = "20261113_140000_v1_projects"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "weather_alerts",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("external_id", sa.String(length=160), nullable=False),
        sa.Column("event", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("severity", sa.String(length=80), nullable=False, server_default=""),
        sa.Column("color", sa.String(length=10), nullable=False, server_default="gray"),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("area", sa.Text(), nullable=False, server_default=""),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("instruction", sa.Text(), nullable=True),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("external_id", name="uq_weather_alerts_external_id"),
    )
    op.create_index("ix_weather_alerts_ends_at", "weather_alerts", ["ends_at"])


def downgrade() -> None:
    op.drop_index("ix_weather_alerts_ends_at", table_name="weather_alerts")
    op.drop_table("weather_alerts")
