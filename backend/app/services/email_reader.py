"""Leitura de e-mails já sincronizados (Gmail e Microsoft Graph), somente leitura e sem corpo completo.

Consulta `email_messages` (preenchida por `integration_sync`) e devolve só campos curtos: assunto,
remetente, trecho e triagem. Todo texto vem de terceiros, então passa por `injection_guard.redact_secrets`
e quem o entrega ao LLM deve marcá-lo como dado não confiável (`wrap_untrusted` ou `untrusted: true`).
Nada aqui chama a rede, envia, responde, arquiva ou apaga e-mail.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import EmailMessage, IntegrationAccount
from app.services import injection_guard

MAIL_CAPABILITY = "mail"
MODE_UNREAD = "nao_lidos"
MODE_RECENT = "recentes"
MODE_IMPORTANT = "importantes"
MODES = (MODE_UNREAD, MODE_RECENT, MODE_IMPORTANT)
BUCKET_ACTION = "acao"
DEFAULT_LIMIT = 10
MAX_LIMIT = 20
DEFAULT_DAYS = 7
MAX_DAYS = 30
SUBJECT_CHARS = 140
SENDER_CHARS = 80
SNIPPET_CHARS = 160
SUMMARY_CHARS = 160
SEARCH_CHARS = 80
PROVIDER_LABELS = {"google": "Gmail", "microsoft": "Outlook"}
STATUS_HINTS = {
    "reauth_required": "autorização expirada; reconecte a conta em Segurança → Integrações pessoais",
    "consent_required": "o provedor exige novo consentimento para esta conta",
    "rate_limited": "limite temporário do provedor; nova tentativa automática",
    "error": "a última sincronização falhou",
}
NOT_CONNECTED_HINT = (
    "Nenhuma conta Gmail/Outlook conectada. O Usuário conecta em Segurança → Integrações pessoais "
    "(botões Gmail e Microsoft Mail)."
)


@dataclass(frozen=True)
class MailStatus:
    connected: bool
    accounts: list[dict[str, Any]]

    @property
    def usable(self) -> bool:
        return any(account["status"] == "connected" for account in self.accounts)


def _clean(value: str | None, limit: int) -> str:
    text = " ".join(str(value or "").split())
    return injection_guard.redact_secrets(text)[:limit]


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _like(term: str) -> str:
    escaped = term.strip()[:SEARCH_CHARS].replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _account_view(account: IntegrationAccount) -> dict[str, Any]:
    return {
        "provedor": PROVIDER_LABELS.get(account.provider, account.provider),
        "status": account.status,
        "ultima_sincronizacao": _utc(account.last_sync_at).isoformat() if account.last_sync_at else None,
        "aviso": STATUS_HINTS.get(account.status),
    }


async def mail_status(session: AsyncSession, user_id: str | None) -> MailStatus:
    """Contas com capacidade de e-mail do usuário (sem endereço, sem token)."""
    if not user_id:
        return MailStatus(False, [])
    rows = (
        (
            await session.execute(
                select(IntegrationAccount)
                .where(IntegrationAccount.user_id == user_id)
                .order_by(IntegrationAccount.provider, IntegrationAccount.created_at)
            )
        )
        .scalars()
        .all()
    )
    accounts = [_account_view(row) for row in rows if MAIL_CAPABILITY in (row.capabilities_json or [])]
    return MailStatus(bool(accounts), accounts)


def _filters(user_id: str, *, mode: str, sender: str | None, subject: str | None, days: int):
    since = datetime.now(timezone.utc) - timedelta(days=days)
    conditions = [EmailMessage.user_id == user_id, EmailMessage.received_at >= since]
    if mode == MODE_UNREAD:
        conditions.append(EmailMessage.is_read.is_(False))
    if mode == MODE_IMPORTANT:
        conditions.extend([EmailMessage.bucket == BUCKET_ACTION, EmailMessage.resolved_at.is_(None)])
    if sender and sender.strip():
        pattern = _like(sender)
        conditions.append(
            or_(
                EmailMessage.sender_address.ilike(pattern, escape="\\"),
                EmailMessage.sender_name.ilike(pattern, escape="\\"),
            )
        )
    if subject and subject.strip():
        conditions.append(EmailMessage.subject.ilike(_like(subject), escape="\\"))
    return conditions


def message_view(message: EmailMessage) -> dict[str, Any]:
    """Visão enxuta de uma mensagem: nunca o corpo, só metadados e trecho curto."""
    sender = _clean(message.sender_name or message.sender_address, SENDER_CHARS)
    address = _clean(message.sender_address, SENDER_CHARS)
    return {
        "remetente": sender if sender == address or not address else f"{sender} <{address}>",
        "assunto": _clean(message.subject, SUBJECT_CHARS) or "(sem assunto)",
        "trecho": _clean(message.snippet, SNIPPET_CHARS),
        "recebido_em": _utc(message.received_at).isoformat(),
        "lido": bool(message.is_read),
        "balde": message.bucket,
        "resumo": _clean(message.summary, SUMMARY_CHARS) or None,
    }


async def query_messages(
    session: AsyncSession,
    user_id: str,
    *,
    mode: str = MODE_UNREAD,
    sender: str | None = None,
    subject: str | None = None,
    days: int = DEFAULT_DAYS,
    limit: int = DEFAULT_LIMIT,
) -> list[dict[str, Any]]:
    """Mensagens do usuário, mais novas primeiro, já reduzidas por `message_view`."""
    safe_days = min(max(1, days), MAX_DAYS)
    safe_limit = min(max(1, limit), MAX_LIMIT)
    stmt = (
        select(EmailMessage)
        .where(*_filters(user_id, mode=mode, sender=sender, subject=subject, days=safe_days))
        .order_by(EmailMessage.received_at.desc())
        .limit(safe_limit)
    )
    return [message_view(row) for row in (await session.execute(stmt)).scalars().all()]


async def inbox_summary(session: AsyncSession, user_id: str | None, *, limit: int = 6) -> dict[str, Any]:
    """Estado das contas + e-mails não lidos de ação, para o contexto dos especialistas."""
    status = await mail_status(session, user_id)
    if not status.connected or not user_id:
        return {"conectado": False, "contas": [], "mensagens": [], "dica": NOT_CONNECTED_HINT}
    pending = await query_messages(session, user_id, mode=MODE_IMPORTANT, limit=limit)
    unread = await query_messages(session, user_id, mode=MODE_UNREAD, limit=limit)
    seen = {(item["assunto"], item["recebido_em"]) for item in pending}
    extra = [item for item in unread if (item["assunto"], item["recebido_em"]) not in seen]
    return {
        "conectado": True,
        "contas": status.accounts,
        "mensagens": (pending + extra)[: limit * 2],
    }
