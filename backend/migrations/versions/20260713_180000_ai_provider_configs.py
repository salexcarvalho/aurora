"""add encrypted AI provider configuration

Revision ID: 20260713_180000
Revises: 20260610_170000
Create Date: 2026-07-13
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260713_180000"
down_revision = "20260610_170000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ai_provider_configs",
        sa.Column("provider", sa.String(length=40), nullable=False),
        sa.Column("display_name", sa.String(length=120), nullable=False),
        sa.Column("base_url", sa.String(length=500), nullable=False),
        sa.Column("api_key_ciphertext", sa.Text(), nullable=True),
        sa.Column("api_key_hint", sa.String(length=20), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_primary", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="100"),
        sa.Column("chief_model", sa.String(length=200), nullable=False),
        sa.Column("agent_model", sa.String(length=200), nullable=False),
        sa.Column("consolidation_model", sa.String(length=200), nullable=False),
        sa.Column("timeout_seconds", sa.Float(), nullable=False, server_default="60"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="2"),
        sa.Column("max_output_tokens", sa.Integer(), nullable=False, server_default="4096"),
        sa.Column("input_cost_per_million", sa.Float(), nullable=True),
        sa.Column("output_cost_per_million", sa.Float(), nullable=True),
        sa.Column("monthly_budget_usd", sa.Float(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("provider"),
    )
    op.create_index(
        op.f("ix_ai_provider_configs_enabled"),
        "ai_provider_configs",
        ["enabled"],
    )
    op.create_index(
        op.f("ix_ai_provider_configs_is_primary"),
        "ai_provider_configs",
        ["is_primary"],
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_ai_provider_configs_is_primary"), table_name="ai_provider_configs")
    op.drop_index(op.f("ix_ai_provider_configs_enabled"), table_name="ai_provider_configs")
    op.drop_table("ai_provider_configs")
