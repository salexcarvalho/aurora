"""Estúdio de Prompt: tabela aurora_studio_rounds (rodadas, versões do prompt e apontamentos)

Revision ID: 20261115_150000_studio_rounds
Revises: 20261115_140000_morning_metrics
Create Date: 2026-11-15

Rollback: `alembic downgrade -1` remove a tabela `aurora_studio_rounds` (e o índice/restrição dela). Nenhuma
tabela existente é alterada. O texto sensível (descrição editada, prompt, apontamentos) mora aqui e pode ser
anulado por retenção sem tocar na trilha append-only `aurora_session_events`.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


revision = "20261115_150000_studio_rounds"
down_revision = "20261115_140000_morning_metrics"
branch_labels = None
depends_on = None

TABLE = "aurora_studio_rounds"
JSONType = sa.JSON().with_variant(JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("session_id", sa.String(), sa.ForeignKey("aurora_sessions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("round_no", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("user_instruction", sa.Text(), nullable=True),
        sa.Column("base_prompt", sa.Text(), nullable=True),
        sa.Column("prompt_text", sa.Text(), nullable=True),
        sa.Column("prompt_hash", sa.String(length=64), nullable=True),
        sa.Column("findings", JSONType, nullable=False),
        sa.Column("reviewers", JSONType, nullable=False),
        sa.Column("skill_meta", JSONType, nullable=False),
        sa.Column("use_speckit", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("failure_kind", sa.String(length=20), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("approved_text", sa.Text(), nullable=True),
        sa.Column("approved_hash", sa.String(length=64), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("session_id", "round_no", name="uq_aurora_studio_rounds_no"),
    )
    op.create_index("ix_aurora_studio_rounds_session_id", TABLE, ["session_id"])
    op.create_index("ix_aurora_studio_rounds_status", TABLE, ["status"])


def downgrade() -> None:
    op.drop_index("ix_aurora_studio_rounds_status", table_name=TABLE)
    op.drop_index("ix_aurora_studio_rounds_session_id", table_name=TABLE)
    op.drop_table(TABLE)
