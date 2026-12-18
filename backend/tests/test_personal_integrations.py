from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select

from app.models import EmailMessage, IntegrationAccount
from app.services import email_triage, personal_data


@pytest.mark.asyncio
async def test_personal_settings_and_empty_summary(client):
    settings = await client.get("/api/personal/settings")
    assert settings.status_code == 200
    assert settings.json()["digest_auto"] is True
    summary = await client.get("/api/personal/summary")
    assert summary.status_code == 200
    assert summary.json()["action_emails"] == 0


@pytest.mark.asyncio
async def test_digest_can_be_consulted_without_force(client):
    first = await client.get("/api/personal/digest")
    second = await client.get("/api/personal/digest")
    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["id"] == second.json()["id"]
    assert first.json()["source"] in {"ai", "local"}


@pytest.mark.asyncio
async def test_email_listing_is_scoped_and_resolvable(client, session_factory):
    async with session_factory() as session:
        user_id = (await session.execute(select(IntegrationAccount.user_id))).scalar_one_or_none()
        if not user_id:
            from app.models import User

            user_id = (await session.execute(select(User.id))).scalar_one()
        account = IntegrationAccount(
            id="mail-account",
            user_id=user_id,
            provider="google",
            external_account_id="mail-external",
            email="owner@example.com",
            display_name="Pessoal",
            capabilities_json=["mail"],
            scopes_json=[],
            token_ciphertext="encrypted-placeholder",
        )
        message = EmailMessage(
            id="message-1",
            user_id=user_id,
            account_id=account.id,
            provider_message_id="provider-1",
            sender_name="Cliente",
            sender_address="cliente@example.com",
            subject="Preciso da sua aprovação",
            received_at=datetime.now(timezone.utc),
            snippet="Pode aprovar até amanhã?",
            bucket="acao",
            summary="Cliente aguarda aprovação.",
            triage_source="local",
            expires_at=datetime.now(timezone.utc) + timedelta(days=7),
        )
        session.add_all([account, message])
        await session.commit()
    response = await client.get("/api/personal/emails?bucket=acao")
    assert response.status_code == 200
    assert response.json()[0]["subject"] == "Preciso da sua aprovação"
    resolved = await client.patch("/api/personal/emails/message-1", json={"resolved": True})
    assert resolved.status_code == 200
    assert resolved.json()["resolved_at"] is not None


@pytest.mark.asyncio
async def test_news_topic_does_not_fail_when_feed_is_offline(client):
    with patch.object(personal_data, "sync_news_topic", new=AsyncMock(side_effect=RuntimeError("offline"))):
        response = await client.post("/api/personal/news/topics", json={"query": "tecnologia"})
    assert response.status_code == 201
    assert response.json()["display_name"] == "tecnologia"


@pytest.mark.asyncio
async def test_local_triage_never_requires_llm(session_factory):
    async with session_factory() as session:
        account = IntegrationAccount(
            id="triage-account",
            user_id="user",
            provider="google",
            external_account_id="external",
            email="mail@example.com",
            display_name="Mail",
            capabilities_json=["mail"],
            scopes_json=[],
            token_ciphertext="placeholder",
            ai_triage_enabled=False,
        )
        message = EmailMessage(
            id="triage-message",
            user_id="user",
            account_id=account.id,
            provider_message_id="message",
            sender_address="cliente@example.com",
            subject="Prazo para aprovação",
            received_at=datetime.now(timezone.utc),
            snippet="Por favor responda até amanhã",
            expires_at=datetime.now(timezone.utc) + timedelta(days=7),
        )
        await email_triage.triage(session, account=account, messages=[message])
        assert message.bucket == "acao"
        assert message.triage_source == "local"
