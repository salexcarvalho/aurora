"""Descoberta de projetos pelo disco: colunas de presença em `projects` e tabela `project_worktrees`

Revision ID: 20261118_100000_proj_discovery
Revises: 20261116_100000_proj_workspace
Create Date: 2026-11-18

Só aditiva (colunas anuláveis ou com default, tabela nova). Nada existente muda e não há backfill: o primeiro sync
preenche. `disk_status` (ativo | nao_encontrado; nulo = não rastreado) é de DISCO e não se confunde com `status`.

Rollback (`alembic downgrade -1`): antes de remover as colunas, apaga as linhas de `projects` com
`discovered_source = 'disco'` (criadas pelo scanner). As FKs de `tasks.project_id` e `agent_memories.project_id` são
SET NULL e `tasks.project_name` é texto, então nada de negócio se perde; os dois vínculos são zerados explicitamente
para não depender do comportamento do banco. Linhas vindas do YAML ou cadastradas à mão nunca são removidas.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261118_100000_proj_discovery"
down_revision = "20261116_100000_proj_workspace"
branch_labels = None
depends_on = None

PROJECTS = "projects"
WORKTREES = "project_worktrees"
IDX_DISK_STATUS = "ix_projects_disk_status"
IDX_LAST_COMMIT = "ix_projects_last_commit_at"
IDX_WORKTREE_PROJECT = "ix_project_worktrees_project_id"
UQ_PATH_CANONICAL = "uq_projects_path_canonical"
DISCOVERED = "disco"

NEW_COLUMNS = (
    "path_canonical",
    "host_project_id",
    "disk_status",
    "discovered_source",
    "first_seen_at",
    "last_seen_at",
    "missing_scans",
    "git_branch",
    "last_commit_at",
)


def upgrade() -> None:
    with op.batch_alter_table(PROJECTS) as batch:
        batch.add_column(sa.Column("path_canonical", sa.String(length=1024), nullable=True))
        batch.add_column(sa.Column("host_project_id", sa.String(length=24), nullable=True))
        batch.add_column(sa.Column("disk_status", sa.String(length=20), nullable=True))
        batch.add_column(sa.Column("discovered_source", sa.String(length=10), nullable=True))
        batch.add_column(sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("missing_scans", sa.Integer(), nullable=False, server_default="0"))
        batch.add_column(sa.Column("git_branch", sa.String(length=200), nullable=True))
        batch.add_column(sa.Column("last_commit_at", sa.DateTime(timezone=True), nullable=True))
        batch.create_unique_constraint(UQ_PATH_CANONICAL, ["path_canonical"])
    op.create_index(IDX_DISK_STATUS, PROJECTS, ["disk_status"])
    op.create_index(IDX_LAST_COMMIT, PROJECTS, ["last_commit_at"])

    op.create_table(
        WORKTREES,
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("project_id", sa.String(), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("path_canonical", sa.String(length=1024), nullable=False),
        sa.Column("branch", sa.String(length=200), nullable=True),
        sa.Column("disk_status", sa.String(length=20), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("path_canonical", name="uq_project_worktrees_path_canonical"),
    )
    op.create_index(IDX_WORKTREE_PROJECT, WORKTREES, ["project_id"])


def downgrade() -> None:
    op.drop_index(IDX_WORKTREE_PROJECT, table_name=WORKTREES)
    op.drop_table(WORKTREES)

    discovered = f"SELECT id FROM projects WHERE discovered_source = '{DISCOVERED}'"
    op.execute(f"UPDATE tasks SET project_id = NULL WHERE project_id IN ({discovered})")
    op.execute(f"UPDATE agent_memories SET project_id = NULL WHERE project_id IN ({discovered})")
    op.execute(f"DELETE FROM projects WHERE discovered_source = '{DISCOVERED}'")

    op.drop_index(IDX_LAST_COMMIT, table_name=PROJECTS)
    op.drop_index(IDX_DISK_STATUS, table_name=PROJECTS)
    with op.batch_alter_table(PROJECTS) as batch:
        batch.drop_constraint(UQ_PATH_CANONICAL, type_="unique")
        for column in reversed(NEW_COLUMNS):
            batch.drop_column(column)
