"""Aurora · núcleo orquestrador: planos, etapas e aprovações (somente planejamento)

Revision ID: 20261113_160000
Revises: 20261113_150000

Rollback: `alembic downgrade 20261113_150000` remove aurora_approvals, aurora_plan_steps
e aurora_plans. Nenhuma tabela existente é alterada.
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "20261113_160000"
down_revision = "20261113_150000"
branch_labels = None
depends_on = None

JSONType = sa.JSON().with_variant(JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "aurora_plans",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("request_id", sa.String(), nullable=False),
        sa.Column("requester_user_id", sa.String(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("request_text", sa.Text(), nullable=False),
        sa.Column("project_id", sa.String(), nullable=True),
        sa.Column("project_restricted", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("squad_id", sa.String(), nullable=True),
        sa.Column("human_fallback", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="pending_approval"),
        sa.Column("catalog_version", sa.String(length=60), nullable=False),
        sa.Column("selection_json", JSONType, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_aurora_plans_request_id", "aurora_plans", ["request_id"])
    op.create_table(
        "aurora_plan_steps",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("plan_id", sa.String(), sa.ForeignKey("aurora_plans.id", ondelete="CASCADE"), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("kind", sa.String(length=30), nullable=False),
        sa.Column("model", sa.String(length=40), nullable=True),
        sa.Column("squad_id", sa.String(), nullable=True),
        sa.Column("sensitive", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("requires_approval", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("action_type", sa.String(length=40), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="planned"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_aurora_plan_steps_plan_id", "aurora_plan_steps", ["plan_id"])
    op.create_table(
        "aurora_approvals",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("plan_id", sa.String(), sa.ForeignKey("aurora_plans.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column("requested_by", sa.String(), nullable=True),
        sa.Column("decided_by", sa.String(), nullable=True),
        sa.Column("decision_note", sa.Text(), nullable=True),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("audit_trail", JSONType, nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("plan_id", name="uq_aurora_approvals_plan_id"),
    )


def downgrade() -> None:
    op.drop_table("aurora_approvals")
    op.drop_index("ix_aurora_plan_steps_plan_id", table_name="aurora_plan_steps")
    op.drop_table("aurora_plan_steps")
    op.drop_index("ix_aurora_plans_request_id", table_name="aurora_plans")
    op.drop_table("aurora_plans")
