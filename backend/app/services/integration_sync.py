"""Sincronização periódica, independente por conta e com lease local."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import SessionLocal
from app.models import (
    CalendarEvent,
    EmailMessage,
    IntegrationAccount,
    NewsTopic,
    OAuthFlow,
    PersonalSettings,
)
from app.services import email_triage, integration_oauth, personal_data
from app.services.integration_connectors import (
    IntegrationProviderError,
    calendar_connector,
    email_connector,
)
from app.services.integration_vault import IntegrationVaultError

_settings = get_settings()
logger = logging.getLogger(__name__)

# Só estes provedores têm token OAuth no cofre. Contas alimentadas por arquivo local (ex.: "outlook-web",
# `token_ciphertext="local-file"`) ficam fora do polling e nunca passam pelo decifrador do cofre.
OAUTH_PROVIDERS = ("google", "microsoft")
LOCAL_FILE_STATUS = "local_file"


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


async def sync_account(session: AsyncSession, account: IntegrationAccount) -> dict[str, Any]:
    messages_count = 0
    events_count = 0
    try:
        token = await integration_oauth.access_token(session, account)
        capabilities = set(account.capabilities_json or [])
        if "mail" in capabilities:
            records = await email_connector(account.provider).list_messages(
                token, limit=_settings.integration_email_limit
            )
            ids = [record.provider_message_id for record in records]
            existing = {
                row.provider_message_id: row
                for row in (
                    await session.execute(
                        select(EmailMessage).where(
                            EmailMessage.account_id == account.id,
                            EmailMessage.provider_message_id.in_(ids) if ids else False,
                        )
                    )
                )
                .scalars()
                .all()
            }
            touched: list[EmailMessage] = []
            expiry = now_utc() + timedelta(days=_settings.integration_email_retention_days)
            for record in records:
                message = existing.get(record.provider_message_id)
                if message is None:
                    message = EmailMessage(
                        user_id=account.user_id,
                        account_id=account.id,
                        provider_message_id=record.provider_message_id,
                        received_at=record.received_at,
                        expires_at=expiry,
                    )
                    session.add(message)
                    await session.flush()
                    messages_count += 1
                message.internet_message_id = record.internet_message_id
                message.sender_name = record.sender_name
                message.sender_address = record.sender_address
                message.subject = record.subject
                message.received_at = record.received_at
                message.snippet = record.snippet[:500]
                message.is_read = record.is_read
                message.expires_at = expiry
                touched.append(message)
            await email_triage.triage(session, account=account, messages=touched)

        if "calendar" in capabilities:
            settings = await session.get(PersonalSettings, account.user_id)
            timezone_name = settings.timezone if settings else "America/Sao_Paulo"
            start = now_utc() - timedelta(days=1)
            end = now_utc() + timedelta(days=8)
            records = await calendar_connector(account.provider).list_events(
                token, start=start, end=end, timezone_name=timezone_name
            )
            await session.execute(delete(CalendarEvent).where(CalendarEvent.account_id == account.id))
            for record in records:
                session.add(
                    CalendarEvent(
                        user_id=account.user_id,
                        account_id=account.id,
                        provider_event_id=record.provider_event_id,
                        calendar_id=record.calendar_id,
                        calendar_name=record.calendar_name,
                        calendar_color=record.calendar_color,
                        title=record.title,
                        location=record.location,
                        starts_at=record.starts_at,
                        ends_at=record.ends_at,
                        all_day=record.all_day,
                        status=record.status,
                        web_url=record.web_url,
                    )
                )
            events_count = len(records)

        await session.execute(delete(EmailMessage).where(EmailMessage.expires_at <= now_utc()))
        account.status = "connected"
        account.error_code = None
        account.error_message = None
        account.last_sync_at = now_utc()
        account.next_sync_at = now_utc() + timedelta(minutes=account.sync_interval_minutes)
        account.sync_lease_until = None
        await session.commit()
        return {
            "account_id": account.id,
            "status": "connected",
            "messages": messages_count,
            "events": events_count,
            "error_code": None,
            "message": "Sincronização concluída.",
        }
    except IntegrationProviderError as exc:
        account.status = exc.code if exc.code in {"reauth_required", "consent_required", "rate_limited"} else "error"
        account.error_code = exc.code
        account.error_message = exc.safe_message[:500]
        account.next_sync_at = now_utc() + timedelta(minutes=5 if exc.retryable else 60)
        account.sync_lease_until = None
        await session.commit()
        return {
            "account_id": account.id,
            "status": account.status,
            "messages": messages_count,
            "events": events_count,
            "error_code": exc.code,
            "message": exc.safe_message,
        }
    except IntegrationVaultError as exc:
        account_id = account.id
        await session.rollback()
        account = await session.get(IntegrationAccount, account_id)
        if account is None:
            raise
        account.status = "error"
        account.error_code = "credential_vault"
        account.error_message = str(exc)[:500]
        account.next_sync_at = now_utc() + timedelta(minutes=60)
        account.sync_lease_until = None
        await session.commit()
        return {
            "account_id": account.id,
            "status": "error",
            "messages": messages_count,
            "events": events_count,
            "error_code": "credential_vault",
            "message": account.error_message,
        }
    except Exception:  # noqa: BLE001 - log sem conteúdo/credenciais
        account_id, provider = account.id, account.provider
        logger.exception("integration_sync_failed", extra={"account_id": account_id, "provider": provider})
        await session.rollback()
        account = await session.get(IntegrationAccount, account_id)
        if account is None:
            raise
        account.status = "error"
        account.error_code = "internal_error"
        account.error_message = "A sincronização falhou internamente."
        account.next_sync_at = now_utc() + timedelta(minutes=15)
        account.sync_lease_until = None
        await session.commit()
        return {
            "account_id": account.id,
            "status": "error",
            "messages": messages_count,
            "events": events_count,
            "error_code": "internal_error",
            "message": account.error_message,
        }


async def restore_local_accounts(session: AsyncSession) -> None:
    """Desfaz o `error`/`credential_vault` de contas de arquivo local que um sync manual marcou por engano."""
    await session.execute(
        update(IntegrationAccount)
        .where(
            IntegrationAccount.provider.notin_(OAUTH_PROVIDERS),
            IntegrationAccount.status == "error",
            IntegrationAccount.error_code == "credential_vault",
        )
        .values(status=LOCAL_FILE_STATUS, error_code=None, error_message=None)
    )


class IntegrationDispatcher:
    def __init__(self) -> None:
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()

    async def start(self) -> None:
        if self._task and not self._task.done():
            return
        self._stop.clear()
        self._task = asyncio.create_task(self._run(), name="integration-sync-dispatcher")

    def is_alive(self) -> bool:
        """Telemetria somente-leitura: o loop de polling está de pé?"""
        return self._task is not None and not self._task.done()

    async def stop(self) -> None:
        self._stop.set()
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _run(self) -> None:
        while not self._stop.is_set():
            try:
                await self._tick()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.exception("integration_dispatcher_tick_failed")
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=max(5.0, _settings.integration_sync_poll_seconds))
            except asyncio.TimeoutError:
                pass

    async def _tick(self) -> None:
        async with SessionLocal() as session:
            current = now_utc()
            await session.execute(delete(OAuthFlow).where(OAuthFlow.expires_at <= current))
            await restore_local_accounts(session)
            await session.commit()
            accounts = (
                (
                    await session.execute(
                        select(IntegrationAccount)
                        .where(
                            IntegrationAccount.provider.in_(OAUTH_PROVIDERS),
                            IntegrationAccount.status.in_(["connected", "rate_limited", "error"]),
                            or_(IntegrationAccount.next_sync_at.is_(None), IntegrationAccount.next_sync_at <= current),
                            or_(
                                IntegrationAccount.sync_lease_until.is_(None),
                                IntegrationAccount.sync_lease_until <= current,
                            ),
                        )
                        .order_by(IntegrationAccount.next_sync_at)
                        .limit(5)
                        .with_for_update(skip_locked=True)
                    )
                )
                .scalars()
                .all()
            )
            for account in accounts:
                account.sync_lease_until = current + timedelta(minutes=5)
            await session.commit()
            for account in accounts:
                await sync_account(session, account)

            topics = (
                (
                    await session.execute(
                        select(NewsTopic)
                        .where(
                            NewsTopic.enabled.is_(True),
                            or_(NewsTopic.next_sync_at.is_(None), NewsTopic.next_sync_at <= current),
                        )
                        .order_by(NewsTopic.next_sync_at)
                        .limit(5)
                    )
                )
                .scalars()
                .all()
            )
            for topic in topics:
                topic.next_sync_at = current + timedelta(minutes=5)
            await session.commit()
            for topic in topics:
                try:
                    await personal_data.sync_news_topic(session, topic)
                except RuntimeError:
                    logger.warning("news_sync_failed", extra={"topic_id": topic.id})


dispatcher = IntegrationDispatcher()
