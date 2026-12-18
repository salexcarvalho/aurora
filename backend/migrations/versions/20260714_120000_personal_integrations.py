"""add personal integrations, caches and daily digest

Revision ID: 20260714_120000
Revises: 20260713_220000
Create Date: 2026-07-14
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260714_120000"
down_revision = "20260713_220000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "oauth_flows",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("user_id", sa.String(), nullable=False),
        sa.Column("provider", sa.String(length=20), nullable=False),
        sa.Column("capability", sa.String(length=20), nullable=False),
        sa.Column("state_hash", sa.String(length=64), nullable=False),
        sa.Column("code_verifier_ciphertext", sa.Text(), nullable=False),
        sa.Column("redirect_uri", sa.String(length=500), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("state_hash"),
    )
    op.create_index(op.f("ix_oauth_flows_user_id"), "oauth_flows", ["user_id"])
    op.create_index(op.f("ix_oauth_flows_state_hash"), "oauth_flows", ["state_hash"], unique=True)
    op.create_index(op.f("ix_oauth_flows_expires_at"), "oauth_flows", ["expires_at"])

    op.create_table(
        "integration_accounts",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("user_id", sa.String(), nullable=False),
        sa.Column("provider", sa.String(length=20), nullable=False),
        sa.Column("external_account_id", sa.String(length=320), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("display_name", sa.String(length=160), nullable=False),
        sa.Column("color", sa.String(length=20), nullable=False),
        sa.Column("capabilities_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("scopes_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("token_ciphertext", sa.Text(), nullable=False),
        sa.Column("token_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=40), nullable=False, server_default="connected"),
        sa.Column("error_code", sa.String(length=80), nullable=True),
        sa.Column("error_message", sa.String(length=500), nullable=True),
        sa.Column("ai_triage_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("sync_interval_minutes", sa.Integer(), nullable=False, server_default="15"),
        sa.Column("last_sync_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_sync_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sync_lease_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "provider", "external_account_id", name="uq_integration_account_external"),
    )
    for column in ("user_id", "provider", "status", "next_sync_at", "sync_lease_until"):
        op.create_index(op.f(f"ix_integration_accounts_{column}"), "integration_accounts", [column])

    op.create_table(
        "email_messages",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("user_id", sa.String(), nullable=False),
        sa.Column("account_id", sa.String(), nullable=False),
        sa.Column("provider_message_id", sa.String(length=500), nullable=False),
        sa.Column("internet_message_id", sa.String(length=500), nullable=True),
        sa.Column("sender_name", sa.String(length=320), nullable=False, server_default=""),
        sa.Column("sender_address", sa.String(length=320), nullable=False, server_default=""),
        sa.Column("subject", sa.String(length=1000), nullable=False, server_default=""),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("snippet", sa.Text(), nullable=False, server_default=""),
        sa.Column("is_read", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("bucket", sa.String(length=20), nullable=True),
        sa.Column("summary", sa.String(length=500), nullable=True),
        sa.Column("triage_source", sa.String(length=20), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["account_id"], ["integration_accounts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("account_id", "provider_message_id", name="uq_email_account_message"),
    )
    for column in ("user_id", "account_id", "received_at", "bucket", "expires_at"):
        op.create_index(op.f(f"ix_email_messages_{column}"), "email_messages", [column])

    op.create_table(
        "calendar_events",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("user_id", sa.String(), nullable=False),
        sa.Column("account_id", sa.String(), nullable=False),
        sa.Column("provider_event_id", sa.String(length=500), nullable=False),
        sa.Column("calendar_id", sa.String(length=500), nullable=False, server_default="primary"),
        sa.Column("calendar_name", sa.String(length=300), nullable=False, server_default="Agenda"),
        sa.Column("calendar_color", sa.String(length=20), nullable=False, server_default="#38bdf8"),
        sa.Column("title", sa.String(length=1000), nullable=False),
        sa.Column("location", sa.String(length=1000), nullable=True),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("all_day", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("status", sa.String(length=40), nullable=False, server_default="confirmed"),
        sa.Column("web_url", sa.String(length=1000), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["account_id"], ["integration_accounts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("account_id", "provider_event_id", name="uq_calendar_account_event"),
    )
    for column in ("user_id", "account_id", "starts_at"):
        op.create_index(op.f(f"ix_calendar_events_{column}"), "calendar_events", [column])

    op.create_table(
        "news_topics",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("user_id", sa.String(), nullable=False),
        sa.Column("query", sa.String(length=200), nullable=False),
        sa.Column("display_name", sa.String(length=120), nullable=False),
        sa.Column("language", sa.String(length=16), nullable=False, server_default="pt-BR"),
        sa.Column("region", sa.String(length=8), nullable=False, server_default="BR"),
        sa.Column("color", sa.String(length=20), nullable=False, server_default="#a78bfa"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("max_headlines", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("refresh_interval_minutes", sa.Integer(), nullable=False, server_default="30"),
        sa.Column("last_sync_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_sync_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "query", name="uq_news_user_query"),
    )
    op.create_index(op.f("ix_news_topics_user_id"), "news_topics", ["user_id"])
    op.create_index(op.f("ix_news_topics_next_sync_at"), "news_topics", ["next_sync_at"])

    op.create_table(
        "news_items",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("topic_id", sa.String(), nullable=False),
        sa.Column("external_id", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=1000), nullable=False),
        sa.Column("source", sa.String(length=300), nullable=False, server_default=""),
        sa.Column("url", sa.String(length=2000), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["topic_id"], ["news_topics.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("topic_id", "external_id", name="uq_news_topic_item"),
    )
    op.create_index(op.f("ix_news_items_topic_id"), "news_items", ["topic_id"])

    op.create_table(
        "personal_settings",
        sa.Column("user_id", sa.String(), nullable=False),
        sa.Column("timezone", sa.String(length=80), nullable=False, server_default="America/Sao_Paulo"),
        sa.Column("weather_city", sa.String(length=160), nullable=True),
        sa.Column("weather_latitude", sa.Float(), nullable=True),
        sa.Column("weather_longitude", sa.Float(), nullable=True),
        sa.Column("digest_auto", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("digest_speak", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("digest_length", sa.String(length=20), nullable=False, server_default="short"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id"),
    )

    op.create_table(
        "daily_digests",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("user_id", sa.String(), nullable=False),
        sa.Column("digest_date", sa.Date(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("source", sa.String(length=20), nullable=False, server_default="local"),
        sa.Column("payload_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "digest_date", name="uq_digest_user_date"),
    )
    op.create_index(op.f("ix_daily_digests_user_id"), "daily_digests", ["user_id"])
    op.create_index(op.f("ix_daily_digests_digest_date"), "daily_digests", ["digest_date"])


def downgrade() -> None:
    op.drop_index(op.f("ix_daily_digests_digest_date"), table_name="daily_digests")
    op.drop_index(op.f("ix_daily_digests_user_id"), table_name="daily_digests")
    op.drop_table("daily_digests")
    op.drop_table("personal_settings")
    op.drop_index(op.f("ix_news_items_topic_id"), table_name="news_items")
    op.drop_table("news_items")
    op.drop_index(op.f("ix_news_topics_next_sync_at"), table_name="news_topics")
    op.drop_index(op.f("ix_news_topics_user_id"), table_name="news_topics")
    op.drop_table("news_topics")
    for column in ("starts_at", "account_id", "user_id"):
        op.drop_index(op.f(f"ix_calendar_events_{column}"), table_name="calendar_events")
    op.drop_table("calendar_events")
    for column in ("expires_at", "bucket", "received_at", "account_id", "user_id"):
        op.drop_index(op.f(f"ix_email_messages_{column}"), table_name="email_messages")
    op.drop_table("email_messages")
    for column in ("sync_lease_until", "next_sync_at", "status", "provider", "user_id"):
        op.drop_index(op.f(f"ix_integration_accounts_{column}"), table_name="integration_accounts")
    op.drop_table("integration_accounts")
    op.drop_index(op.f("ix_oauth_flows_expires_at"), table_name="oauth_flows")
    op.drop_index(op.f("ix_oauth_flows_state_hash"), table_name="oauth_flows")
    op.drop_index(op.f("ix_oauth_flows_user_id"), table_name="oauth_flows")
    op.drop_table("oauth_flows")
