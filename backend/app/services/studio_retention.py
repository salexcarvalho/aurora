"""Estúdio de Prompt (ADR 0027), v2: retenção das rodadas.

Passados `STUDIO_ROUNDS_RETENTION_DAYS` dias (padrão 90; 0 desliga), a rotina apaga o TEXTO sensível guardado fora da
trilha append-only, sem apagar linhas:

- `aurora_studio_rounds`: `prompt_text`, `base_prompt`, `user_instruction`, `approved_text` viram nulos e `findings`
  vira `{}`. Ids, hashes, durações, revisores (só papel/modelo/tokens) e `skill_meta` ficam para auditoria.
- `aurora_session_contexts` (`kind=goal`): a descrição original é trocada por `PURGED_MARK`, só quando TODAS as
  rodadas da sessão são mais antigas que o corte (sessão ainda ativa mantém o contexto).

Fora do alcance, por desenho: `aurora_session_events` é append-only (trigger no Postgres) e o evento `task.dispatched`
do caminho Orca guarda o pacote; o título da sessão (primeiros 60 caracteres da descrição, segredos mascarados) fica.
A rotina é idempotente e só grava `AuditLog` com contagens (nunca conteúdo).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as db_module
from app.config import get_settings
from app.models import AuditLog, AuroraSessionContext, AuroraStudioRound

logger = logging.getLogger(__name__)

PURGED_MARK = "[descrição removida pela retenção do Estúdio]"
ACTION_RETENTION = "aurora.studio.retention"
STARTUP_GRACE_SECONDS = 60.0
RUN_EVERY_SECONDS = 6 * 3600.0
STATUS_RUNNING = "running"
GOAL_KIND = "goal"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _has_text():
    return or_(
        AuroraStudioRound.prompt_text.is_not(None),
        AuroraStudioRound.base_prompt.is_not(None),
        AuroraStudioRound.user_instruction.is_not(None),
        AuroraStudioRound.approved_text.is_not(None),
    )


async def purge_rounds(session: AsyncSession, cutoff: datetime) -> int:
    """Anula o texto das rodadas anteriores ao corte (rodada em andamento nunca é tocada)."""
    result = await session.execute(
        update(AuroraStudioRound)
        .where(AuroraStudioRound.created_at < cutoff, AuroraStudioRound.status != STATUS_RUNNING, _has_text())
        .values(prompt_text=None, base_prompt=None, user_instruction=None, approved_text=None, findings={})
    )
    return result.rowcount or 0


async def purge_goals(session: AsyncSession, cutoff: datetime) -> int:
    """Troca a descrição original das sessões cujas rodadas são TODAS mais antigas que o corte."""
    expired = (
        select(AuroraStudioRound.session_id)
        .group_by(AuroraStudioRound.session_id)
        .having(func.max(AuroraStudioRound.created_at) < cutoff)
    )
    running = select(AuroraStudioRound.session_id).where(AuroraStudioRound.status == STATUS_RUNNING)
    result = await session.execute(
        update(AuroraSessionContext)
        .where(
            AuroraSessionContext.kind == GOAL_KIND,
            AuroraSessionContext.content != PURGED_MARK,
            AuroraSessionContext.session_id.in_(expired),
            AuroraSessionContext.session_id.not_in(running),
        )
        .values(content=PURGED_MARK)
    )
    return result.rowcount or 0


async def run_retention(session: AsyncSession, days: int | None = None, now: datetime | None = None) -> dict[str, int]:
    """Aplica a retenção e devolve as contagens. `days` 0 (ou menor) não faz nada."""
    window = get_settings().studio_rounds_retention_days if days is None else days
    if window <= 0:
        return {"rounds": 0, "goals": 0}
    cutoff = (now or _now()) - timedelta(days=window)
    counts = {"rounds": await purge_rounds(session, cutoff), "goals": await purge_goals(session, cutoff)}
    if any(counts.values()):
        session.add(
            AuditLog(
                actor_user_id=None,
                action=ACTION_RETENTION,
                resource="aurora_studio_rounds",
                status="ok",
                metadata_json={"retention_days": window, **counts},
            )
        )
    await session.commit()
    return counts


class StudioRetentionDispatcher:
    """Laço leve: uma passada logo após o startup e depois a cada 6 horas."""

    def __init__(self) -> None:
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()

    async def start(self) -> None:
        if get_settings().studio_rounds_retention_days <= 0 or (self._task and not self._task.done()):
            return
        self._stop.clear()
        self._task = asyncio.create_task(self._run(), name="studio-retention-dispatcher")

    def is_alive(self) -> bool:
        return self._task is not None and not self._task.done()

    async def stop(self) -> None:
        self._stop.set()
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _wait(self, seconds: float) -> None:
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(self._stop.wait(), timeout=seconds)

    async def tick(self) -> dict[str, int]:
        async with db_module.SessionLocal() as session:
            return await run_retention(session)

    async def _run(self) -> None:
        await self._wait(STARTUP_GRACE_SECONDS)
        while not self._stop.is_set():
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # a rotina nunca derruba o backend; só o tipo vai ao log
                logger.error("studio_retention_failed", extra={"error_type": type(exc).__name__})
            await self._wait(RUN_EVERY_SECONDS)


dispatcher = StudioRetentionDispatcher()
