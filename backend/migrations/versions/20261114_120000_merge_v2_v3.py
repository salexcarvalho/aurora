"""Merge dos heads da Aurora V2 (aurora_chat) e V3 (orca_runs)

Revision ID: 20261114_120000_merge_v2_v3
Revises: 20261114_100000, 20261114_110000_orca_runs
Create Date: 2026-11-14

Migration de merge: não altera schema. As duas ramificações partem de 20261113_170000
e são independentes (tabelas distintas).
"""

from __future__ import annotations

revision = "20261114_120000_merge_v2_v3"
down_revision = ("20261114_100000", "20261114_110000_orca_runs")
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Sem mudanças de schema."""


def downgrade() -> None:
    """Sem mudanças de schema."""
