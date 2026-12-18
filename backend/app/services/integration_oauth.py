"""Fluxos OAuth vinculados ao usuário e renovação segura de tokens."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import AuditLog, IntegrationAccount, OAuthFlow, User
from app.services import integration_vault
from app.services.integration_connectors import (
    IntegrationProviderError,
    OAuthTokenBundle,
    new_pkce_pair,
    oauth_connector,
)

_settings = get_settings()
_COLORS = ("#38bdf8", "#a78bfa", "#34d399", "#f59e0b", "#fb7185")


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _state_hash(state: str) -> str:
    return hashlib.sha256(state.encode("utf-8")).hexdigest()


def _flow_context(flow: OAuthFlow) -> str:
    return f"oauth-flow:{flow.id}:{flow.provider}"


def _account_context(account: IntegrationAccount) -> str:
    return f"oauth-account:{account.id}:{account.provider}"


def _capabilities(provider: str, capability: str) -> list[str]:
    if capability == "both":
        return ["mail", "calendar"]
    return [capability]


async def start_oauth(
    session: AsyncSession,
    *,
    user: User,
    provider: str,
    capability: str,
) -> str:
    connector = oauth_connector(provider)
    if not connector.configured():
        raise IntegrationProviderError(
            "configuration",
            f"OAuth {provider} ainda não foi configurado no ambiente.",
        )
    redirect_uri = (_settings.google_redirect_uri if provider == "google" else _settings.microsoft_redirect_uri).strip()
    state = secrets.token_urlsafe(48)
    verifier, challenge = new_pkce_pair()
    flow = OAuthFlow(
        id=str(uuid.uuid4()),
        user_id=user.id,
        provider=provider,
        capability=capability,
        state_hash=_state_hash(state),
        code_verifier_ciphertext="pending",
        redirect_uri=redirect_uri,
        expires_at=now_utc() + timedelta(minutes=_settings.integration_oauth_state_minutes),
    )
    flow.code_verifier_ciphertext = integration_vault.encrypt_text(verifier, context=_flow_context(flow))
    session.add(flow)
    await session.commit()
    return connector.authorization_url(
        state=state,
        challenge=challenge,
        redirect_uri=redirect_uri,
        capability=capability,
    )


async def finish_oauth(
    session: AsyncSession,
    *,
    provider: str,
    state: str,
    code: str,
) -> IntegrationAccount:
    flow = (
        await session.execute(select(OAuthFlow).where(OAuthFlow.state_hash == _state_hash(state)).with_for_update())
    ).scalar_one_or_none()
    if not flow or flow.provider != provider:
        raise IntegrationProviderError("invalid_state", "Estado OAuth inválido.")
    if flow.consumed_at is not None:
        raise IntegrationProviderError("invalid_state", "Este estado OAuth já foi utilizado.")
    if _as_utc(flow.expires_at) <= now_utc():
        raise IntegrationProviderError("expired_state", "O login expirou; inicie a conexão novamente.")

    flow.consumed_at = now_utc()
    verifier = integration_vault.decrypt_text(flow.code_verifier_ciphertext, context=_flow_context(flow))
    await session.commit()

    connector = oauth_connector(provider)
    bundle = await connector.exchange_code(
        code=code,
        verifier=verifier,
        redirect_uri=flow.redirect_uri,
        capability=flow.capability,
    )
    profile = await connector.profile(bundle.access_token)
    account = (
        await session.execute(
            select(IntegrationAccount).where(
                IntegrationAccount.user_id == flow.user_id,
                IntegrationAccount.provider == provider,
                IntegrationAccount.external_account_id == profile.external_id,
            )
        )
    ).scalar_one_or_none()
    if account is None:
        count = len(
            (await session.execute(select(IntegrationAccount.id).where(IntegrationAccount.user_id == flow.user_id)))
            .scalars()
            .all()
        )
        account = IntegrationAccount(
            id=str(uuid.uuid4()),
            user_id=flow.user_id,
            provider=provider,
            external_account_id=profile.external_id,
            email=profile.email,
            display_name=profile.display_name,
            color=_COLORS[count % len(_COLORS)],
            capabilities_json=[],
            scopes_json=[],
            token_ciphertext="pending",
            sync_interval_minutes=(
                _settings.integration_calendar_sync_minutes
                if flow.capability == "calendar"
                else _settings.integration_email_sync_minutes
            ),
        )
        session.add(account)
    elif not bundle.refresh_token:
        previous = load_token_bundle(account)
        bundle = OAuthTokenBundle(
            bundle.access_token,
            previous.refresh_token,
            bundle.expires_at,
            bundle.scopes,
            bundle.token_type,
        )

    account.email = profile.email
    account.display_name = account.display_name or profile.display_name
    account.capabilities_json = sorted(
        set(account.capabilities_json or []) | set(_capabilities(provider, flow.capability))
    )
    if "calendar" in account.capabilities_json:
        account.sync_interval_minutes = min(
            account.sync_interval_minutes,
            _settings.integration_calendar_sync_minutes,
        )
    account.scopes_json = sorted(set(account.scopes_json or []) | set(bundle.scopes))
    account.token_ciphertext = integration_vault.encrypt_json(bundle.as_dict(), context=_account_context(account))
    account.token_expires_at = bundle.expires_at
    account.status = "connected"
    account.error_code = None
    account.error_message = None
    account.next_sync_at = now_utc()
    session.add(
        AuditLog(
            actor_user_id=flow.user_id,
            action="integrations.oauth.connected",
            resource=account.id,
            status="ok",
            metadata_json={
                "provider": provider,
                "capabilities": account.capabilities_json,
            },
        )
    )
    await session.commit()
    await session.refresh(account)
    return account


async def reject_oauth(
    session: AsyncSession,
    *,
    provider: str,
    state: str,
    error_code: str,
) -> None:
    """Consome também callbacks negados, impedindo replay e registrando a falha."""
    flow = (
        await session.execute(select(OAuthFlow).where(OAuthFlow.state_hash == _state_hash(state)).with_for_update())
    ).scalar_one_or_none()
    if not flow or flow.provider != provider or flow.consumed_at is not None:
        raise IntegrationProviderError("invalid_state", "Estado OAuth inválido.")
    if _as_utc(flow.expires_at) <= now_utc():
        raise IntegrationProviderError("expired_state", "O login expirou; inicie a conexão novamente.")
    flow.consumed_at = now_utc()
    session.add(
        AuditLog(
            actor_user_id=flow.user_id,
            action="integrations.oauth.denied",
            resource=provider,
            status="error",
            metadata_json={"provider": provider, "error_code": error_code[:80]},
        )
    )
    await session.commit()


def load_token_bundle(account: IntegrationAccount) -> OAuthTokenBundle:
    data = integration_vault.decrypt_json(account.token_ciphertext, context=_account_context(account))
    return OAuthTokenBundle.from_dict(data)


async def access_token(session: AsyncSession, account: IntegrationAccount) -> str:
    bundle = load_token_bundle(account)
    if _as_utc(bundle.expires_at) > now_utc() + timedelta(seconds=90):
        return bundle.access_token
    if not bundle.refresh_token:
        account.status = "reauth_required"
        account.error_code = "reauth_required"
        account.error_message = "A autorização expirou; conecte a conta novamente."
        await session.commit()
        raise IntegrationProviderError("reauth_required", account.error_message)
    try:
        refreshed = await oauth_connector(account.provider).refresh(
            bundle.refresh_token, account.scopes_json or bundle.scopes
        )
    except IntegrationProviderError as exc:
        if exc.code in {"reauth_required", "consent_required"}:
            account.status = exc.code
            account.error_code = exc.code
            account.error_message = exc.safe_message
            await session.commit()
        raise
    account.token_ciphertext = integration_vault.encrypt_json(refreshed.as_dict(), context=_account_context(account))
    account.token_expires_at = refreshed.expires_at
    account.scopes_json = refreshed.scopes
    await session.commit()
    return refreshed.access_token
