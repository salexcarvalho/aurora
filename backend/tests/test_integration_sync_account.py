"""Cobertura de `sync_account` — caminhos de sucesso e de falha (Spec 18/21)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select

from app.models import CalendarEvent, EmailMessage, IntegrationAccount
from app.services import integration_sync
from app.services.integration_connectors import (
    CalendarRecord,
    EmailRecord,
    IntegrationProviderError,
)
from app.services.integration_vault import IntegrationVaultError


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _email(provider_message_id: str = "e1", *, subject: str = "Relatório") -> EmailRecord:
    return EmailRecord(
        provider_message_id=provider_message_id,
        internet_message_id=f"<{provider_message_id}@example.com>",
        sender_name="Alguém",
        sender_address="alguem@exemplo.com",
        subject=subject,
        received_at=_now(),
        snippet="conteúdo do e-mail",
        is_read=False,
    )


def _event(provider_event_id: str = "c1") -> CalendarRecord:
    return CalendarRecord(
        provider_event_id=provider_event_id,
        calendar_id="cal",
        calendar_name="Principal",
        calendar_color="blue",
        title="Reunião",
        location="Sala 1",
        starts_at=_now(),
        ends_at=_now() + timedelta(hours=1),
        all_day=False,
        status="confirmed",
        web_url="https://example.com/evento",
    )


async def _account(session, *, capabilities: list[str]) -> IntegrationAccount:
    account = IntegrationAccount(
        user_id="user-1",
        provider="google",
        external_account_id="ext-1",
        email="user@example.com",
        display_name="Conta",
        capabilities_json=capabilities,
        scopes_json=[],
        token_ciphertext="v1.cifrado",
        status="connected",
        sync_interval_minutes=15,
    )
    session.add(account)
    await session.commit()
    return account


def _patch_connectors(*, emails=None, events=None):
    """Substitui token, conectores e triagem por dublês controlados."""
    email_conn = AsyncMock()
    email_conn.list_messages = AsyncMock(return_value=emails or [])
    calendar_conn = AsyncMock()
    calendar_conn.list_events = AsyncMock(return_value=events or [])
    return (
        patch.object(integration_sync.integration_oauth, "access_token", AsyncMock(return_value="tok")),
        patch.object(integration_sync, "email_connector", lambda provider: email_conn),
        patch.object(integration_sync, "calendar_connector", lambda provider: calendar_conn),
        patch.object(integration_sync.email_triage, "triage", AsyncMock()),
        email_conn,
        calendar_conn,
    )


# ---------------------------------------------------------------------------
# Sucesso
# ---------------------------------------------------------------------------


async def test_sync_persists_new_emails_and_marks_connected(session_factory):
    async with session_factory() as session:
        account = await _account(session, capabilities=["mail"])
        token, mail, cal, triage, email_conn, _ = _patch_connectors(emails=[_email()])
        with token, mail, cal, triage:
            result = await integration_sync.sync_account(session, account)

        assert result["status"] == "connected"
        assert result["messages"] == 1
        stored = (await session.execute(select(EmailMessage))).scalars().all()
        assert len(stored) == 1
        assert stored[0].subject == "Relatório"
        assert stored[0].snippet == "conteúdo do e-mail"
        assert account.error_code is None
        assert account.sync_lease_until is None
        assert account.next_sync_at > _now()


async def test_sync_updates_existing_email_without_duplicating(session_factory):
    async with session_factory() as session:
        account = await _account(session, capabilities=["mail"])
        token, mail, cal, triage, _, _ = _patch_connectors(emails=[_email(subject="Antigo")])
        with token, mail, cal, triage:
            await integration_sync.sync_account(session, account)

        token, mail, cal, triage, _, _ = _patch_connectors(emails=[_email(subject="Atualizado")])
        with token, mail, cal, triage:
            result = await integration_sync.sync_account(session, account)

        stored = (await session.execute(select(EmailMessage))).scalars().all()
        assert len(stored) == 1
        assert stored[0].subject == "Atualizado"
        # Só conta como nova na primeira passada.
        assert result["messages"] == 0


async def test_sync_truncates_long_snippet_to_500(session_factory):
    async with session_factory() as session:
        account = await _account(session, capabilities=["mail"])
        record = _email()
        object.__setattr__(record, "snippet", "x" * 900)
        token, mail, cal, triage, _, _ = _patch_connectors(emails=[record])
        with token, mail, cal, triage:
            await integration_sync.sync_account(session, account)

        stored = (await session.execute(select(EmailMessage))).scalars().one()
        assert len(stored.snippet) == 500


async def test_sync_replaces_calendar_cache_for_the_account(session_factory):
    async with session_factory() as session:
        account = await _account(session, capabilities=["calendar"])
        token, mail, cal, triage, _, _ = _patch_connectors(events=[_event("c1"), _event("c2")])
        with token, mail, cal, triage:
            first = await integration_sync.sync_account(session, account)
        assert first["events"] == 2

        # A segunda sincronização substitui o cache inteiro daquela conta.
        token, mail, cal, triage, _, _ = _patch_connectors(events=[_event("c3")])
        with token, mail, cal, triage:
            second = await integration_sync.sync_account(session, account)

        stored = (await session.execute(select(CalendarEvent))).scalars().all()
        assert second["events"] == 1
        assert [event.provider_event_id for event in stored] == ["c3"]


async def test_sync_skips_capability_not_granted(session_factory):
    async with session_factory() as session:
        account = await _account(session, capabilities=["mail"])
        token, mail, cal, triage, email_conn, calendar_conn = _patch_connectors(emails=[_email()])
        with token, mail, cal, triage:
            await integration_sync.sync_account(session, account)

        email_conn.list_messages.assert_awaited_once()
        calendar_conn.list_events.assert_not_awaited()


async def test_sync_purges_expired_messages(session_factory):
    async with session_factory() as session:
        account = await _account(session, capabilities=["mail"])
        session.add(
            EmailMessage(
                user_id=account.user_id,
                account_id=account.id,
                provider_message_id="velha",
                received_at=_now() - timedelta(days=90),
                expires_at=_now() - timedelta(days=1),
            )
        )
        await session.commit()

        token, mail, cal, triage, _, _ = _patch_connectors(emails=[])
        with token, mail, cal, triage:
            await integration_sync.sync_account(session, account)

        remaining = (await session.execute(select(EmailMessage))).scalars().all()
        assert remaining == []


# ---------------------------------------------------------------------------
# Falhas
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "code,expected_status",
    [
        ("reauth_required", "reauth_required"),
        ("consent_required", "consent_required"),
        ("rate_limited", "rate_limited"),
        ("upstream_unavailable", "error"),
    ],
)
async def test_provider_error_maps_to_account_status(session_factory, code, expected_status):
    async with session_factory() as session:
        account = await _account(session, capabilities=["mail"])
        failing = AsyncMock(side_effect=IntegrationProviderError(code, "falhou", retryable=False))
        with (
            patch.object(integration_sync.integration_oauth, "access_token", failing),
        ):
            result = await integration_sync.sync_account(session, account)

        assert result["status"] == expected_status
        assert result["error_code"] == code
        assert account.error_message == "falhou"
        assert account.sync_lease_until is None


async def test_retryable_provider_error_backs_off_five_minutes(session_factory):
    async with session_factory() as session:
        account = await _account(session, capabilities=["mail"])
        failing = AsyncMock(side_effect=IntegrationProviderError("rate_limited", "devagar", retryable=True))
        with patch.object(integration_sync.integration_oauth, "access_token", failing):
            await integration_sync.sync_account(session, account)

        delta = account.next_sync_at - _now()
        assert timedelta(minutes=4) < delta <= timedelta(minutes=5)


async def test_non_retryable_provider_error_backs_off_sixty_minutes(session_factory):
    async with session_factory() as session:
        account = await _account(session, capabilities=["mail"])
        failing = AsyncMock(side_effect=IntegrationProviderError("reauth_required", "reconecte", retryable=False))
        with patch.object(integration_sync.integration_oauth, "access_token", failing):
            await integration_sync.sync_account(session, account)

        delta = account.next_sync_at - _now()
        assert timedelta(minutes=59) < delta <= timedelta(minutes=60)


async def test_vault_error_marks_credential_vault(session_factory):
    async with session_factory() as session:
        account = await _account(session, capabilities=["mail"])
        failing = AsyncMock(side_effect=IntegrationVaultError("chave curta"))
        with patch.object(integration_sync.integration_oauth, "access_token", failing):
            result = await integration_sync.sync_account(session, account)

        assert result["error_code"] == "credential_vault"
        assert result["status"] == "error"
        assert "chave curta" in account.error_message


async def test_unexpected_error_is_generic_and_does_not_leak(session_factory):
    """A mensagem salva não pode carregar detalhe interno nem credencial."""
    async with session_factory() as session:
        account = await _account(session, capabilities=["mail"])
        failing = AsyncMock(side_effect=RuntimeError("token=ya29.SEGREDO no traceback"))
        with patch.object(integration_sync.integration_oauth, "access_token", failing):
            result = await integration_sync.sync_account(session, account)

        assert result["error_code"] == "internal_error"
        assert account.error_message == "A sincronização falhou internamente."
        assert "SEGREDO" not in account.error_message
        delta = account.next_sync_at - _now()
        assert timedelta(minutes=14) < delta <= timedelta(minutes=15)


async def test_error_message_is_truncated_to_500(session_factory):
    async with session_factory() as session:
        account = await _account(session, capabilities=["mail"])
        failing = AsyncMock(side_effect=IntegrationProviderError("error", "x" * 900))
        with patch.object(integration_sync.integration_oauth, "access_token", failing):
            await integration_sync.sync_account(session, account)

        assert len(account.error_message) == 500
