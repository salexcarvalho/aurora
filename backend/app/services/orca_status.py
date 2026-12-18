"""O que está rodando no Orca, para a Aurora: consulta de verdade pelo host agent, sem confundir falha com "nada".

O backend (container) não alcança o `orca-ide`. Quem consulta é o host agent (agente local `orca`, verbo
`sessions.status`, risco R0: só lê `worktree ps` e `terminal list`). O resultado volta sempre com `consultado`:

- `true`: o Orca respondeu; `total` e `sessoes` são o que ele confirmou (0 é um 0 verificado, não uma falha).
- `false`: o CLI/host falhou (ausente, quebrado, timeout, Orca fechado, host agent fora). `motivo` diz por quê.

Nos dois casos de dúvida (falha ou 0 sessões) `proximo_passo` manda a Aurora conferir pela tela antes de
concluir "não há": a leitura de tela é R2 (`system.screen.read`), então só REGISTRA o pedido e o usuário confirma,
e só existe com `DESKTOP_HOST_CONTROL_ENABLED`. Nenhum texto de OCR passa por aqui.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.host_local import models
from app.services import desktop_host, local_agents, orca_exec, orca_projects

logger = logging.getLogger(__name__)

AGENT = "orca"
VERB = "sessions.status"
STATUS_OK = "ok"

K_CONSULTED = "consultado"
K_REASON = "motivo"
K_TOTAL = "total"
K_SESSIONS = "sessoes"
K_SPEECH = "fala"
K_HIDDEN = "restritos_ocultos"
K_NEXT = "proximo_passo"

NEXT_SCREEN_ON = (
    "Antes de concluir que não há nada rodando, confira pela tela: chame `agente_local` com agent=system e "
    "verb=screen.read. É R2: só registra o pedido e o usuário confirma por voz ou botão; avise isso a ele. "
    "Não diga 'não há projeto rodando' sem ter tentado."
)
NEXT_SCREEN_OFF = (
    "A leitura de tela está desligada (DESKTOP_HOST_CONTROL_ENABLED=false). Diga em UMA frase que não conseguiu "
    "confirmar e por quê; não afirme que não há nada rodando."
)
FALLBACK_REASON = "Não consegui consultar o Orca agora."


def screen_hint() -> str:
    """Instrução para a Aurora tentar a tela, ou aviso de que a captura está desligada."""
    return NEXT_SCREEN_ON if desktop_host.host_control_enabled() else NEXT_SCREEN_OFF


def _failure(reason: str, **extra: Any) -> dict[str, Any]:
    return {K_CONSULTED: False, K_REASON: reason or FALLBACK_REASON, K_NEXT: screen_hint(), **extra}


def _from_result(result: models.LocalActionResult) -> dict[str, Any]:
    if result.status != STATUS_OK or not isinstance(result.evidence.get("sessions"), list):
        return _failure(result.speech, status=result.status, erro=result.error_code)
    sessions = result.evidence["sessions"]
    data: dict[str, Any] = {
        K_CONSULTED: True,
        K_TOTAL: result.evidence.get("count", len(sessions)),
        K_SESSIONS: sessions,
        K_SPEECH: result.speech,
        "terminais_consultados": result.evidence.get("terminals_checked") is True,
        "truncado": result.evidence.get("truncated") is True,
    }
    if not sessions:
        data[K_NEXT] = screen_hint()
    return data


async def _with_projects(session: AsyncSession, data: dict[str, Any]) -> dict[str, Any]:
    """Nome do projeto do banco em cada sessão (inclusive descobertos e worktrees do pai); restritos só em contagem.

    `total` segue sendo o que o Orca confirmou. Falha de banco não derruba a consulta: mantém o que o Orca disse,
    sem a chave interna `path_key`.
    """
    sessions = data.get(K_SESSIONS)
    if data.get(K_CONSULTED) is not True or not isinstance(sessions, list):
        return data
    try:
        found = orca_projects.enrich(sessions, await orca_projects.load_index(session))
    except Exception:
        logger.warning("orca_status: projetos do banco indisponíveis; mantive os nomes do Orca", exc_info=True)
        data[K_SESSIONS] = orca_projects.strip_keys(sessions)
        return data
    data[K_SESSIONS] = found.sessions
    if found.hidden:
        data[K_HIDDEN] = found.hidden
    if not (found.hidden or found.renamed):
        return data  # nada mudou: a fala do host continua valendo
    data[K_SPEECH] = orca_exec.session_speech(
        found.sessions,
        terminals_ok=data.get("terminais_consultados") is True,
        truncated=data.get("truncado") is True,
        hidden=found.hidden,
        total=data.get(K_TOTAL) if isinstance(data.get(K_TOTAL), int) else None,
    )
    return data


def _log_outcome(data: dict[str, Any], channel: str) -> dict[str, Any]:
    """Log de diagnóstico: só resultado e contagem, nunca nomes de projeto/branch nem o motivo livre."""
    consulted = data.get(K_CONSULTED) is True
    total = data.get(K_TOTAL, 0) if consulted else 0
    logger.info("orca_status: consulta consultado=%s total=%s canal=%s", consulted, total, channel)
    return data


async def consult(
    session: AsyncSession,
    actor_id: str | None,
    *,
    channel: str,
    conversation_id: str | None,
    downgraded: bool,
) -> dict[str, Any]:
    """Pergunta ao host agent o que está rodando no Orca. Sempre devolve dados (`consultado` true/false)."""
    try:
        outcome = await local_agents.run_action(
            session,
            actor_id,
            AGENT,
            VERB,
            {},
            conversation_id=conversation_id,
            downgraded=downgraded,
            scan=False,  # `_guard_untrusted` do executor de ferramentas já varre o resultado
            via=channel,
        )
    except local_agents.LocalAgentsError as exc:
        return _log_outcome(_failure(exc.detail), channel)
    return _log_outcome(await _with_projects(session, _from_result(outcome.result)), channel)
