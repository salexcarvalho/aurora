"""Sincronização da agenda sob demanda: dispara o coletor do Hermes no host e recarrega o snapshot.

O backend (container) não alcança o Hermes nem escreve em `storage/agenda`. Quem dispara é o host agent
(agente local `hermes`, verbo `agenda.sync`, risco R1, sem confirmação). Depois do `ok`, relê o `latest.json`
(`agenda_sync.sync_once`) e só afirma sucesso se o snapshot recarregado tem o mesmo `captured_at` que o host
viu. Qualquer outro desfecho volta como motivo honesto; nunca como sucesso.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.host_local import models
from app.services import agenda_sync, local_agents

logger = logging.getLogger(__name__)

AGENT = "hermes"
VERB = "agenda.sync"
STATUS_OK = "ok"

K_SYNCED = "sincronizado"
K_REASON = "motivo"
K_CAPTURED = "captured_at"
K_JOB = "job_status"

REASON_RELOAD = "O Hermes atualizou a agenda, mas não consegui recarregá-la no Aurora."
REASON_STALE = "O Hermes atualizou a agenda, mas o Aurora ainda lê a versão antiga do arquivo."
REASON_FALLBACK = "Não consegui sincronizar a agenda agora."


def _failure(reason: str, **extra: Any) -> dict[str, Any]:
    return {K_SYNCED: False, K_REASON: reason, **extra}


def _host_failure(result: models.LocalActionResult) -> dict[str, Any]:
    return _failure(result.speech or REASON_FALLBACK, status=result.status, erro=result.error_code)


async def _reload(session: AsyncSession, captured_at: str) -> str | None:
    """Recarrega o snapshot no banco. Devolve o motivo da falha, ou None se o `captured_at` bate."""
    if await agenda_sync.sync_once(session) is None:
        return REASON_RELOAD
    snapshot = await asyncio.to_thread(
        agenda_sync.load_snapshot, agenda_sync.settings.agenda_path / agenda_sync.LATEST_FILE
    )
    if snapshot is None or snapshot.captured_at != captured_at:
        return REASON_STALE
    return None


async def sync(
    session: AsyncSession,
    actor_id: str | None,
    *,
    channel: str,
    conversation_id: str | None,
    downgraded: bool,
) -> dict[str, Any]:
    """Dispara o coletor, espera e recarrega. Sempre devolve dados (`sincronizado` true/false + motivo)."""
    try:
        outcome = await local_agents.run_action(
            session,
            actor_id,
            AGENT,
            VERB,
            {},
            conversation_id=conversation_id,
            downgraded=downgraded,
            scan=False,
            via=channel,
        )
    except local_agents.LocalAgentsError as exc:
        return _failure(exc.detail)
    result = outcome.result
    captured_at = result.evidence.get(K_CAPTURED)
    if result.status != STATUS_OK or not isinstance(captured_at, str):
        return _host_failure(result)
    reason = await _reload(session, captured_at)
    if reason:
        logger.warning("agenda_hermes_sync_reload_failed")
        return _failure(reason, **{K_CAPTURED: captured_at})
    return {K_SYNCED: True, K_CAPTURED: captured_at, K_JOB: result.evidence.get(K_JOB), "fala": result.speech}
