"""agent runtime metrics

Revision ID: 20260610_153000
Revises: 20260610_150000
Create Date: 2026-06-10 15:30:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "20260610_153000"
down_revision = "20260610_150000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("briefing_messages", sa.Column("duration_ms", sa.Integer(), nullable=True))
    op.add_column("briefing_messages", sa.Column("error_type", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("briefing_messages", "error_type")
    op.drop_column("briefing_messages", "duration_ms")
