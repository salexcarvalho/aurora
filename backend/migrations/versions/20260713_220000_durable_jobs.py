"""add durable briefing jobs and automation execution ledger

Revision ID: 20260713_220000
Revises: 20260713_180000
Create Date: 2026-07-13
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260713_220000"
down_revision = "20260713_180000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "briefings", sa.Column("mode", sa.String(length=20), nullable=False, server_default="full")
    )
    op.add_column("briefings", sa.Column("target_agent_id", sa.String(), nullable=True))
    op.add_column(
        "briefings", sa.Column("history_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'"))
    )
    op.add_column(
        "briefings", sa.Column("plan_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'"))
    )
    op.add_column(
        "briefings", sa.Column("checkpoint", sa.String(length=40), nullable=False, server_default="queued")
    )
    op.add_column(
        "briefings", sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0")
    )
    op.add_column("briefings", sa.Column("lease_owner", sa.String(length=80), nullable=True))
    op.add_column(
        "briefings", sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("briefings", sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "briefings", sa.Column("last_event_sequence", sa.Integer(), nullable=False, server_default="0")
    )
    op.add_column("briefings", sa.Column("error_type", sa.String(length=120), nullable=True))
    op.create_index(op.f("ix_briefings_status"), "briefings", ["status"])
    op.create_index(op.f("ix_briefings_lease_owner"), "briefings", ["lease_owner"])
    op.create_index(
        op.f("ix_briefings_lease_expires_at"), "briefings", ["lease_expires_at"]
    )

    op.create_table(
        "briefing_events",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("briefing_id", sa.String(), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(length=40), nullable=False),
        sa.Column("payload_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["briefing_id"], ["briefings.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("briefing_id", "sequence", name="uq_briefing_events_sequence"),
    )
    op.create_index(
        op.f("ix_briefing_events_briefing_id"), "briefing_events", ["briefing_id"]
    )

    op.create_table(
        "automation_executions",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("user_id", sa.String(), nullable=True),
        sa.Column("agent_id", sa.String(), nullable=True),
        sa.Column("idempotency_key", sa.String(length=120), nullable=True),
        sa.Column("request_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("tool_id", sa.String(length=120), nullable=False),
        sa.Column("status", sa.String(length=40), nullable=False),
        sa.Column(
            "params_metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")
        ),
        sa.Column("result_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("error_type", sa.String(length=120), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["agent_id"], ["agents.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id", "idempotency_key", name="uq_automation_executions_user_key"
        ),
    )
    op.create_index(
        op.f("ix_automation_executions_user_id"), "automation_executions", ["user_id"]
    )
    op.create_index(
        op.f("ix_automation_executions_tool_id"), "automation_executions", ["tool_id"]
    )
    op.create_index(
        op.f("ix_automation_executions_status"), "automation_executions", ["status"]
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_automation_executions_status"), table_name="automation_executions")
    op.drop_index(op.f("ix_automation_executions_tool_id"), table_name="automation_executions")
    op.drop_index(op.f("ix_automation_executions_user_id"), table_name="automation_executions")
    op.drop_table("automation_executions")
    op.drop_index(op.f("ix_briefing_events_briefing_id"), table_name="briefing_events")
    op.drop_table("briefing_events")
    op.drop_index(op.f("ix_briefings_lease_expires_at"), table_name="briefings")
    op.drop_index(op.f("ix_briefings_lease_owner"), table_name="briefings")
    op.drop_index(op.f("ix_briefings_status"), table_name="briefings")
    op.drop_column("briefings", "error_type")
    op.drop_column("briefings", "last_event_sequence")
    op.drop_column("briefings", "heartbeat_at")
    op.drop_column("briefings", "lease_expires_at")
    op.drop_column("briefings", "lease_owner")
    op.drop_column("briefings", "attempt_count")
    op.drop_column("briefings", "checkpoint")
    op.drop_column("briefings", "plan_json")
    op.drop_column("briefings", "history_json")
    op.drop_column("briefings", "target_agent_id")
    op.drop_column("briefings", "mode")
