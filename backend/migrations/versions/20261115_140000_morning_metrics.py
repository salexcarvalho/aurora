"""Bom dia da Aurora: fontes de métricas de negócio e token GitHub (somente leitura) em morning_settings

Revision ID: 20261115_140000_morning_metrics
Revises: 20261115_120000_morning_settings
Create Date: 2026-11-15

Rollback: `alembic downgrade -1` remove as duas colunas novas. Nenhuma coluna existente é alterada.
`metrics_sources` guarda `[{id, name, base_url, enabled, token_ciphertext}]` (token cifrado no cofre, write-only);
`github_token_ciphertext` guarda o token GitHub somente leitura (Actions: read), também cifrado.
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20261115_140000_morning_metrics"
down_revision = "20261115_120000_morning_settings"
branch_labels = None
depends_on = None

TABLE = "morning_settings"
SOURCES = "metrics_sources"
GITHUB = "github_token_ciphertext"


def _json() -> sa.types.TypeEngine:
    return sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.add_column(TABLE, sa.Column(SOURCES, _json(), nullable=False, server_default=sa.text("'[]'")))
    op.add_column(TABLE, sa.Column(GITHUB, sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column(TABLE, GITHUB)
    op.drop_column(TABLE, SOURCES)
