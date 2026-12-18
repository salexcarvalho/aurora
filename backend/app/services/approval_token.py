"""Aprovação assinada para ações de risco encaminhadas ao host agent.

Problema: a confirmação do usuário (`confirmed=true`) só é checada no backend.
Quem tivesse o token estático do host agent chamava `/host/run-agent` direto e
executava código sem aprovação. Aqui o backend, DEPOIS da confirmação, emite um
token curto assinado com um segredo próprio (``HOST_AGENT_APPROVAL_SECRET``,
distinto de ``DESKTOP_HOST_AGENT_TOKEN``) e o host agent o exige nas rotas de
risco. O token amarra: ação + hash do payload canônico + expiração + nonce.

Formato: ``base64url(json compacto).base64url(hmac_sha256)``. A verificação usa
comparação em tempo constante e rejeita reutilização do nonce.

TTL padrão por tipo de ação (`default_ttl`): 30 min para planos (ações `plan...`) e 5 min
para ações do host agent. `issue(..., ttl=)` explícito continua valendo.

Uso único (V5): `verify` é síncrono e só protege em memória (cache podado por expiração;
serve para testes e processos sem banco). `verify_persisted` é o caminho async: grava o
nonce consumido na tabela `approval_nonces` (PK = nonce; o INSERT é o "test-and-set"
atômico, então reinício do processo ou duas réplicas não permitem reuso) e registra
`AuditLog` `aurora.approval.consumed` ou `aurora.approval.denied` (só código do motivo e
ação; o token e o segredo NUNCA são gravados nem logados). Sem `session`, ou se o banco
estiver indisponível, cai no anti-replay em memória e loga um aviso (degradação
consciente: sem banco não há como persistir).

Sem segredo configurado, emitir e verificar falham fechado.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import contextvars
import hashlib
import hmac
import json
import logging
import os
import secrets
import threading
import time
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.exc import IntegrityError, SQLAlchemyError

logger = logging.getLogger(__name__)

APPROVAL_HEADER = "X-Aurora-Approval"
SECRET_ENV = "HOST_AGENT_APPROVAL_SECRET"
DEFAULT_TTL_SECONDS = 300  # ações do host agent: 5 min
PLAN_TTL_SECONDS = 1800  # planos: 30 min
PLAN_ACTION_PREFIX = "plan"
NONCE_STORE_TIMEOUT = 3.0  # segundos: banco lento não trava a verificação
NONCE_RETENTION = timedelta(days=1)  # linhas expiradas há mais que isso são podadas
AUDIT_CONSUMED = "aurora.approval.consumed"
AUDIT_DENIED = "aurora.approval.denied"
MIN_SECRET_CHARS = 32
_NONCE_BYTES = 16


class ApprovalError(Exception):
    """Aprovação ausente, inválida, expirada ou reutilizada. `code` não vaza segredo."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class ApprovalNotConfigured(ApprovalError):
    """Segredo de aprovação ausente ou fraco: o fluxo falha fechado."""

    def __init__(self, message: str = "HOST_AGENT_APPROVAL_SECRET não configurado (mín. 32 caracteres).") -> None:
        super().__init__("not_configured", message)


_used_nonces: dict[str, int] = {}
_nonce_lock = threading.Lock()
_confirmed: contextvars.ContextVar[str | None] = contextvars.ContextVar("aurora_user_confirmed", default=None)


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _secret() -> bytes:
    value = os.environ.get(SECRET_ENV, "").strip()
    if len(value) < MIN_SECRET_CHARS:
        raise ApprovalNotConfigured()
    static_token = os.environ.get("DESKTOP_HOST_AGENT_TOKEN", "").strip()
    if static_token and hmac.compare_digest(value.encode(), static_token.encode()):
        raise ApprovalNotConfigured("HOST_AGENT_APPROVAL_SECRET deve ser diferente de DESKTOP_HOST_AGENT_TOKEN.")
    return value.encode("utf-8")


def payload_hash(payload: object) -> str:
    """sha256 (hex) do JSON canônico: chaves ordenadas, separadores compactos."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _sign(key: bytes, body: str) -> str:
    return _b64(hmac.new(key, body.encode("ascii"), hashlib.sha256).digest())


def default_ttl(action: str) -> int:
    """30 min para planos (`plan`, `plan.execute`...), 5 min para o resto (host agent)."""
    is_plan = action == PLAN_ACTION_PREFIX or action.startswith((f"{PLAN_ACTION_PREFIX}.", f"{PLAN_ACTION_PREFIX}:"))
    return PLAN_TTL_SECONDS if is_plan else DEFAULT_TTL_SECONDS


def issue(action: str, payload: object, *, ttl: int | None = None, now: float | None = None) -> str:
    """Emite um token para (ação, payload). Levanta `ApprovalNotConfigured` sem segredo.

    `ttl` omitido usa `default_ttl(action)`.
    """
    key = _secret()
    ttl = default_ttl(action) if ttl is None else ttl
    issued = time.time() if now is None else now
    claims = {
        "a": action,
        "h": payload_hash(payload),
        "e": int(issued) + int(ttl),
        "n": secrets.token_hex(_NONCE_BYTES),
    }
    body = _b64(json.dumps(claims, separators=(",", ":")).encode("utf-8"))
    return f"{body}.{_sign(key, body)}"


def _parse_claims(token: str, key: bytes) -> dict:
    body, dot, signature = (token or "").partition(".")
    if not dot or not body or not signature:
        raise ApprovalError("malformed", "Token de aprovação malformado.")
    if not hmac.compare_digest(_sign(key, body).encode("ascii"), signature.encode("ascii", errors="ignore")):
        raise ApprovalError("bad_signature", "Assinatura da aprovação inválida.")
    try:
        claims = json.loads(_unb64(body))
    except ValueError as exc:
        raise ApprovalError("malformed", "Token de aprovação malformado.") from exc
    if not isinstance(claims, dict) or not isinstance(claims.get("e"), int) or not isinstance(claims.get("n"), str):
        raise ApprovalError("malformed", "Token de aprovação malformado.")
    return claims


def _consume_nonce(nonce: str, expires: int, now: float) -> None:
    with _nonce_lock:
        for known, until in list(_used_nonces.items()):
            if until <= now:
                del _used_nonces[known]
        if nonce in _used_nonces:
            raise ApprovalError("replayed", "Aprovação já utilizada.")
        _used_nonces[nonce] = expires


def _validate(token: str | None, action: str, payload: object, current: float) -> dict:
    """Assinatura, expiração, ação e hash do payload. Não consome o nonce."""
    key = _secret()
    claims = _parse_claims(token or "", key)
    if claims["e"] <= current:
        raise ApprovalError("expired", "Aprovação expirada.")
    if not hmac.compare_digest(str(claims.get("a", "")).encode(), action.encode()):
        raise ApprovalError("wrong_action", "Aprovação é de outra ação.")
    if not hmac.compare_digest(str(claims.get("h", "")).encode(), payload_hash(payload).encode()):
        raise ApprovalError("wrong_payload", "Aprovação não corresponde ao payload enviado.")
    return claims


def verify(token: str | None, action: str, payload: object, *, now: float | None = None) -> None:
    """Valida assinatura, expiração, ação, hash do payload e anti-replay (em memória).

    O nonce só é consumido depois de todas as outras checagens passarem: uma
    tentativa com payload errado não "queima" a aprovação legítima.
    """
    current = time.time() if now is None else now
    claims = _validate(token, action, payload, current)
    _consume_nonce(claims["n"], claims["e"], current)


def _utc(epoch: float) -> datetime:
    return datetime.fromtimestamp(epoch, tz=timezone.utc)


async def _safe_rollback(session: Any) -> None:
    try:
        await session.rollback()
    except (SQLAlchemyError, OSError) as exc:
        logger.warning("approval_rollback_failed", extra={"error": exc.__class__.__name__})


async def _consume_persisted(session: Any, claims: dict, action: str, payload: object, current: float) -> None:
    """INSERT do nonce (PK) = consumo atômico. Duplicado => `replayed`. Banco fora => aviso e segue em memória."""
    from sqlalchemy import delete

    from app.models import ApprovalNonce, AuditLog

    moment = _utc(current)
    try:
        await asyncio.wait_for(
            session.execute(delete(ApprovalNonce).where(ApprovalNonce.expires_at < moment - NONCE_RETENTION)),
            NONCE_STORE_TIMEOUT,
        )
        session.add(
            ApprovalNonce(
                nonce=claims["n"],
                action=action,
                payload_hash=payload_hash(payload),
                expires_at=_utc(claims["e"]),
                consumed_at=moment,
                created_at=moment,
            )
        )
        session.add(AuditLog(action=AUDIT_CONSUMED, resource=action, status="ok", metadata_json={"action": action}))
        await asyncio.wait_for(session.commit(), NONCE_STORE_TIMEOUT)
    except IntegrityError as exc:
        await session.rollback()
        raise ApprovalError("replayed", "Aprovação já utilizada.") from exc
    except (SQLAlchemyError, OSError) as exc:
        await _safe_rollback(session)
        logger.warning("approval_nonce_store_unavailable", extra={"error": exc.__class__.__name__})


async def record_denial(session: Any, code: str, action: str, actor_id: str | None = None) -> None:
    """Registra `AuditLog` `aurora.approval.denied` (código + ação; nunca o token)."""
    logger.warning("approval_denied", extra={"code": code, "action": action})
    if session is None:
        return
    from app.models import AuditLog

    try:
        session.add(
            AuditLog(
                actor_user_id=actor_id,
                action=AUDIT_DENIED,
                resource=action,
                status="denied",
                metadata_json={"code": code, "action": action},
            )
        )
        await asyncio.wait_for(session.commit(), NONCE_STORE_TIMEOUT)
    except (SQLAlchemyError, OSError) as exc:
        await _safe_rollback(session)
        logger.warning("approval_audit_failed", extra={"error": exc.__class__.__name__})


async def verify_persisted(
    token: str | None,
    action: str,
    payload: object,
    *,
    session: Any = None,
    actor_id: str | None = None,
    now: float | None = None,
) -> None:
    """Como `verify`, mas com nonce persistido em `approval_nonces` e auditoria de recusa.

    Reuso ou expiração => `ApprovalError` (`replayed`/`expired`) + `AuditLog` de recusa.
    `session` é uma `AsyncSession`; sem ela vale só o anti-replay em memória.
    """
    current = time.time() if now is None else now
    try:
        claims = _validate(token, action, payload, current)
        _consume_nonce(claims["n"], claims["e"], current)
        if session is not None:
            await _consume_persisted(session, claims, action, payload, current)
    except ApprovalNotConfigured:
        raise
    except ApprovalError as exc:
        await record_denial(session, exc.code, action, actor_id)
        raise


def reset_replay_cache() -> None:
    """Uso em testes."""
    with _nonce_lock:
        _used_nonces.clear()


@contextlib.contextmanager
def user_confirmed(label: str) -> Iterator[None]:
    """Marca o trecho de código como executado APÓS a confirmação do usuário.

    `desktop_host` só emite aprovação assinada dentro deste escopo; chamadas
    soltas ao host agent (sem confirmação) falham em vez de herdar permissão.
    """
    marker = _confirmed.set(label)
    try:
        yield
    finally:
        _confirmed.reset(marker)


def is_user_confirmed() -> bool:
    return _confirmed.get() is not None
