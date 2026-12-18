"""Estúdio de Prompt v2: coluna projects.workspace (override do .code-workspace do VS Code)

Revision ID: 20261116_100000_proj_workspace
Revises: 20261115_150000_studio_rounds
Create Date: 2026-11-16

Campo opcional semeado de `config/projects.yaml` (chave `workspace`): caminho RELATIVO à raiz do projeto até o arquivo
`.code-workspace`. Quando preenchido, vence a detecção automática do host agent (D-07, v2).

Rollback: `alembic downgrade -1` remove só a coluna; nenhum outro dado é alterado (a detecção volta a valer).
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20261116_100000_proj_workspace"
down_revision = "20261115_150000_studio_rounds"
branch_labels = None
depends_on = None

TABLE = "projects"
COLUMN = "workspace"


def upgrade() -> None:
    op.add_column(TABLE, sa.Column(COLUMN, sa.String(length=300), nullable=True))


def downgrade() -> None:
    op.drop_column(TABLE, COLUMN)
