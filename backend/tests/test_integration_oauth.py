from __future__ import annotations

from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import pytest

from app.models import IntegrationAccount, OAuthFlow
from app.services import auth, integration_oauth, integration_vault
from app.services.integration_connectors import (
    IntegrationProviderError,
    OAuthProfile,
    OAuthTokenBundle,
)


class FakeOAuthConnector:
    def configured(self):
        return True

    def authorization_url(self, **kwargs):
        return f"https://provider.test/auth?state={kwargs['state']}"

    async def exchange_code(self, **_kwargs):
        return OAuthTokenBundle(
            "access",
            "refresh",
            datetime.now(timezone.utc) + timedelta(hours=1),
            ["openid", "mail.read"],
        )

    async def profile(self, _access_token):
        return OAuthProfile("external-1", "owner@provider.test", "Conta Pessoal")

    async def refresh(self, refresh_token, scopes):
        return OAuthTokenBundle(
            "access-new",
            refresh_token,
            datetime.now(timezone.utc) + timedelta(hours=1),
            scopes,
        )


@pytest.mark.asyncio
async def test_oauth_state_is_single_use_and_creates_account(session_factory, monkeypatch):
    monkeypatch.setattr(integration_vault._settings, "integration_credential_master_key", "x" * 40)
    monkeypatch.setattr(integration_oauth._settings, "google_redirect_uri", "http://test/callback")
    monkeypatch.setattr(integration_oauth, "oauth_connector", lambda _provider: FakeOAuthConnector())
    async with session_factory() as session:
        user = await auth.create_owner(session, "oauth@example.com", "strong-password")
        authorization_url = await integration_oauth.start_oauth(
            session, user=user, provider="google", capability="mail"
        )
        state = parse_qs(urlparse(authorization_url).query)["state"][0]
        account = await integration_oauth.finish_oauth(
            session, provider="google", state=state, code="authorization-code"
        )
        assert account.email == "owner@provider.test"
        assert account.capabilities_json == ["mail"]
        assert integration_oauth.load_token_bundle(account).refresh_token == "refresh"
        with pytest.raises(IntegrationProviderError, match="já foi utilizado"):
            await integration_oauth.finish_oauth(session, provider="google", state=state, code="authorization-code")


@pytest.mark.asyncio
async def test_expired_oauth_state_is_rejected(session_factory, monkeypatch):
    monkeypatch.setattr(integration_vault._settings, "integration_credential_master_key", "x" * 40)
    async with session_factory() as session:
        user = await auth.create_owner(session, "expired@example.com", "strong-password")
        flow = OAuthFlow(
            user_id=user.id,
            provider="google",
            capability="mail",
            state_hash=integration_oauth._state_hash("expired-state"),
            code_verifier_ciphertext="invalid",
            redirect_uri="http://test/callback",
            expires_at=datetime.now(timezone.utc) - timedelta(minutes=1),
        )
        session.add(flow)
        await session.commit()
        with pytest.raises(IntegrationProviderError, match="expirou"):
            await integration_oauth.finish_oauth(session, provider="google", state="expired-state", code="code")


@pytest.mark.asyncio
async def test_denied_oauth_state_is_consumed_once(session_factory, monkeypatch):
    monkeypatch.setattr(integration_vault._settings, "integration_credential_master_key", "x" * 40)
    async with session_factory() as session:
        user = await auth.create_owner(session, "denied@example.com", "strong-password")
        flow = OAuthFlow(
            user_id=user.id,
            provider="microsoft",
            capability="mail",
            state_hash=integration_oauth._state_hash("denied-state"),
            code_verifier_ciphertext="unused",
            redirect_uri="http://test/callback",
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=10),
        )
        session.add(flow)
        await session.commit()
        await integration_oauth.reject_oauth(
            session,
            provider="microsoft",
            state="denied-state",
            error_code="consent_denied",
        )
        with pytest.raises(IntegrationProviderError, match="inválido"):
            await integration_oauth.reject_oauth(
                session,
                provider="microsoft",
                state="denied-state",
                error_code="consent_denied",
            )


@pytest.mark.asyncio
async def test_expired_access_token_is_refreshed(session_factory, monkeypatch):
    monkeypatch.setattr(integration_vault._settings, "integration_credential_master_key", "x" * 40)
    monkeypatch.setattr(integration_oauth, "oauth_connector", lambda _provider: FakeOAuthConnector())
    async with session_factory() as session:
        user = await auth.create_owner(session, "refresh@example.com", "strong-password")
        account = IntegrationAccount(
            id="account-refresh",
            user_id=user.id,
            provider="google",
            external_account_id="external-refresh",
            email="refresh@example.com",
            display_name="Refresh",
            capabilities_json=["mail"],
            scopes_json=["mail.read"],
            token_ciphertext="pending",
        )
        bundle = OAuthTokenBundle("old", "refresh", datetime.now(timezone.utc) - timedelta(minutes=1), ["mail.read"])
        account.token_ciphertext = integration_vault.encrypt_json(
            bundle.as_dict(), context="oauth-account:account-refresh:google"
        )
        session.add(account)
        await session.commit()
        assert await integration_oauth.access_token(session, account) == "access-new"
