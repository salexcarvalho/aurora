"""add persistent squad workflows

Revision ID: 20260714_160000
Revises: 20260714_120000
Create Date: 2026-07-14
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260714_160000"
down_revision = "20260714_120000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "squad_runs",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("user_id", sa.String(), nullable=False),
        sa.Column("definition_id", sa.String(length=80), nullable=False),
        sa.Column("definition_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("objective", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=40), nullable=False, server_default="queued"),
        sa.Column("current_step", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_steps", sa.Integer(), nullable=False),
        sa.Column("max_output_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens_estimate", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("pending_checkpoint", sa.String(length=80), nullable=True),
        sa.Column("checkpoint_payload_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("last_event_sequence", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("lease_owner", sa.String(length=80), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_type", sa.String(length=120), nullable=True),
        sa.Column("error_message", sa.String(length=500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    for column in ("user_id", "definition_id", "status", "lease_owner", "lease_expires_at"):
        op.create_index(op.f(f"ix_squad_runs_{column}"), "squad_runs", [column])

    op.create_table(
        "squad_step_runs",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("run_id", sa.String(), nullable=False),
        sa.Column("step_id", sa.String(length=80), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("agent_id", sa.String(), nullable=True),
        sa.Column("status", sa.String(length=40), nullable=False, server_default="pending"),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("checkpoint_after", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approved_by_user_id", sa.String(), nullable=True),
        sa.Column("output_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("output_tokens_estimate", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_type", sa.String(length=120), nullable=True),
        sa.Column("error_message", sa.String(length=500), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["agent_id"], ["agents.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["approved_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["run_id"], ["squad_runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("run_id", "sequence", name="uq_squad_step_run_sequence"),
        sa.UniqueConstraint("run_id", "step_id", name="uq_squad_step_run_id"),
    )
    for column in ("run_id", "agent_id", "status"):
        op.create_index(op.f(f"ix_squad_step_runs_{column}"), "squad_step_runs", [column])

    op.create_table(
        "squad_artifacts",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("run_id", sa.String(), nullable=False),
        sa.Column("step_run_id", sa.String(), nullable=True),
        sa.Column("kind", sa.String(length=40), nullable=False, server_default="agent_output"),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["squad_runs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["step_run_id"], ["squad_step_runs.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("run_id", "name", "version", name="uq_squad_artifact_version"),
    )
    op.create_index(op.f("ix_squad_artifacts_run_id"), "squad_artifacts", ["run_id"])
    op.create_index(op.f("ix_squad_artifacts_step_run_id"), "squad_artifacts", ["step_run_id"])

    op.create_table(
        "squad_events",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("run_id", sa.String(), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(length=40), nullable=False),
        sa.Column("payload_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["squad_runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("run_id", "sequence", name="uq_squad_event_sequence"),
    )
    op.create_index(op.f("ix_squad_events_run_id"), "squad_events", ["run_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_squad_events_run_id"), table_name="squad_events")
    op.drop_table("squad_events")
    op.drop_index(op.f("ix_squad_artifacts_step_run_id"), table_name="squad_artifacts")
    op.drop_index(op.f("ix_squad_artifacts_run_id"), table_name="squad_artifacts")
    op.drop_table("squad_artifacts")
    for column in ("status", "agent_id", "run_id"):
        op.drop_index(op.f(f"ix_squad_step_runs_{column}"), table_name="squad_step_runs")
    op.drop_table("squad_step_runs")
    for column in ("lease_expires_at", "lease_owner", "status", "definition_id", "user_id"):
        op.drop_index(op.f(f"ix_squad_runs_{column}"), table_name="squad_runs")
    op.drop_table("squad_runs")
