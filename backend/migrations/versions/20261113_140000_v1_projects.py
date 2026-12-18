"""Aurora v1 · catálogo de projetos (path, aliases, remote, provider, comandos, risco)

Revision ID: 20261113_140000_v1_projects
Revises: 20261113_120000
Create Date: 2026-11-13

Rollback: `alembic downgrade 20261113_120000` remove as 10 colunas adicionadas a
`projects`. Todas são aditivas (nullable ou com server_default); nenhuma linha
existente é alterada nem removida.
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20261113_140000_v1_projects"
down_revision = "20261113_120000"
branch_labels = None
depends_on = None

JSON_TYPE = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")

NEW_COLUMNS = (
    "path",
    "aliases",
    "remote",
    "provider",
    "default_branch",
    "test_cmd",
    "lint_cmd",
    "risk",
    "orca_repo",
    "project_group",
)


def upgrade() -> None:
    op.add_column("projects", sa.Column("path", sa.String(), nullable=True))
    op.add_column("projects", sa.Column("aliases", JSON_TYPE, nullable=False, server_default="[]"))
    op.add_column("projects", sa.Column("remote", sa.String(), nullable=True))
    op.add_column("projects", sa.Column("provider", sa.String(length=20), nullable=True))
    op.add_column("projects", sa.Column("default_branch", sa.String(), nullable=True))
    op.add_column("projects", sa.Column("test_cmd", sa.Text(), nullable=True))
    op.add_column("projects", sa.Column("lint_cmd", sa.Text(), nullable=True))
    op.add_column("projects", sa.Column("risk", sa.String(length=20), nullable=False, server_default="normal"))
    op.add_column("projects", sa.Column("orca_repo", sa.String(), nullable=True))
    op.add_column("projects", sa.Column("project_group", sa.String(length=40), nullable=True))


def downgrade() -> None:
    for column in reversed(NEW_COLUMNS):
        op.drop_column("projects", column)
