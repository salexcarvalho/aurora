"""add instagram content intelligence

Revision ID: 20260719_120000
Revises: 20260714_190000
Create Date: 2026-07-19
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260719_120000"
down_revision = "20260714_190000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "instagram_research_workspaces",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("user_id", sa.String(), nullable=False),
        sa.Column("niche", sa.String(length=120), nullable=False),
        sa.Column("sub_niche", sa.String(length=120), nullable=True),
        sa.Column("own_handle", sa.String(length=64), nullable=False),
        sa.Column("objectives_json", sa.JSON(), nullable=False),
        sa.Column("win_signals_json", sa.JSON(), nullable=False),
        sa.Column("signal_weights_json", sa.JSON(), nullable=False),
        sa.Column("formats_json", sa.JSON(), nullable=False),
        sa.Column("research_frequency", sa.String(length=20), nullable=False),
        sa.Column("suspected_themes_json", sa.JSON(), nullable=False),
        sa.Column("collection_method", sa.String(length=20), nullable=False),
        sa.Column("comment_rate_threshold", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id"),
    )
    op.create_index(
        "ix_instagram_research_workspaces_user_id",
        "instagram_research_workspaces",
        ["user_id"],
        unique=True,
    )

    op.create_table(
        "instagram_research_profiles",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column("handle", sa.String(length=64), nullable=False),
        sa.Column("display_name", sa.String(length=120), nullable=True),
        sa.Column("followers", sa.Integer(), nullable=True),
        sa.Column("followers_source_url", sa.String(length=2000), nullable=True),
        sa.Column("followers_observed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_baseline", sa.Boolean(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["workspace_id"], ["instagram_research_workspaces.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("workspace_id", "handle", name="uq_instagram_workspace_handle"),
    )
    op.create_index(
        "ix_instagram_research_profiles_workspace_id",
        "instagram_research_profiles",
        ["workspace_id"],
    )
    op.create_index(
        "ix_instagram_research_profiles_active",
        "instagram_research_profiles",
        ["active"],
    )

    op.create_table(
        "instagram_research_posts",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column("profile_id", sa.String(), nullable=False),
        sa.Column("source_key", sa.String(length=64), nullable=False),
        sa.Column("external_id", sa.String(length=200), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("format", sa.String(length=20), nullable=False),
        sa.Column("caption_excerpt", sa.String(length=200), nullable=False),
        sa.Column("likes", sa.Integer(), nullable=True),
        sa.Column("comments", sa.Integer(), nullable=True),
        sa.Column("views", sa.Integer(), nullable=True),
        sa.Column("saves", sa.Integer(), nullable=True),
        sa.Column("shares", sa.Integer(), nullable=True),
        sa.Column("dms", sa.Integer(), nullable=True),
        sa.Column("followers_at_post", sa.Integer(), nullable=True),
        sa.Column("link", sa.String(length=2000), nullable=True),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("imported_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["workspace_id"], ["instagram_research_workspaces.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["profile_id"], ["instagram_research_profiles.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("profile_id", "source_key", name="uq_instagram_profile_source_key"),
    )
    op.create_index(
        "ix_instagram_research_posts_workspace_id",
        "instagram_research_posts",
        ["workspace_id"],
    )
    op.create_index(
        "ix_instagram_research_posts_profile_id",
        "instagram_research_posts",
        ["profile_id"],
    )
    op.create_index(
        "ix_instagram_research_posts_published_at",
        "instagram_research_posts",
        ["published_at"],
    )
    op.create_index(
        "ix_instagram_research_posts_format",
        "instagram_research_posts",
        ["format"],
    )

    op.create_table(
        "instagram_analysis_runs",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("workspace_id", sa.String(), nullable=False),
        sa.Column("user_id", sa.String(), nullable=False),
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=True),
        sa.Column("period_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("post_count", sa.Integer(), nullable=False),
        sa.Column("mature_post_count", sa.Integer(), nullable=False),
        sa.Column("report_json", sa.JSON(), nullable=False),
        sa.Column("report_markdown", sa.Text(), nullable=False),
        sa.Column("engine_version", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["workspace_id"], ["instagram_research_workspaces.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_instagram_analysis_runs_workspace_id",
        "instagram_analysis_runs",
        ["workspace_id"],
    )
    op.create_index(
        "ix_instagram_analysis_runs_user_id",
        "instagram_analysis_runs",
        ["user_id"],
    )
    op.create_index(
        "ix_instagram_analysis_runs_created_at",
        "instagram_analysis_runs",
        ["created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_instagram_analysis_runs_created_at", table_name="instagram_analysis_runs")
    op.drop_index("ix_instagram_analysis_runs_user_id", table_name="instagram_analysis_runs")
    op.drop_index("ix_instagram_analysis_runs_workspace_id", table_name="instagram_analysis_runs")
    op.drop_table("instagram_analysis_runs")
    op.drop_index("ix_instagram_research_posts_format", table_name="instagram_research_posts")
    op.drop_index("ix_instagram_research_posts_published_at", table_name="instagram_research_posts")
    op.drop_index("ix_instagram_research_posts_profile_id", table_name="instagram_research_posts")
    op.drop_index("ix_instagram_research_posts_workspace_id", table_name="instagram_research_posts")
    op.drop_table("instagram_research_posts")
    op.drop_index("ix_instagram_research_profiles_active", table_name="instagram_research_profiles")
    op.drop_index("ix_instagram_research_profiles_workspace_id", table_name="instagram_research_profiles")
    op.drop_table("instagram_research_profiles")
    op.drop_index(
        "ix_instagram_research_workspaces_user_id",
        table_name="instagram_research_workspaces",
    )
    op.drop_table("instagram_research_workspaces")
