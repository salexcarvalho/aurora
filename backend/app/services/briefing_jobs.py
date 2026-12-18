"""Dispatcher local durável para briefings.

O PostgreSQL é a fonte de verdade. O processo mantém apenas tarefas ativas e
notificações; qualquer estado necessário para retomada vive no banco.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as db_module
from app.config import get_settings
from app.models import Briefing, BriefingEvent

logger = logging.getLogger(__name__)
settings = get_settings()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _lease_deadline(now: datetime | None = None) -> datetime:
    return (now or _now()) + timedelta(seconds=max(15, settings.briefing_lease_seconds))


async def claim(briefing_id: str, worker_id: str) -> bool:
    """Adquire o job se estiver na fila ou com lease vencido."""
    now = _now()
    async with db_module.SessionLocal() as session:
        result = await session.execute(
            update(Briefing)
            .where(
                Briefing.id == briefing_id,
                or_(
                    Briefing.status == "queued",
                    (
                        (Briefing.status == "running")
                        & or_(
                            Briefing.lease_expires_at.is_(None),
                            Briefing.lease_expires_at < now,
                        )
                    ),
                ),
            )
            .values(
                status="running",
                checkpoint="starting",
                lease_owner=worker_id,
                lease_expires_at=_lease_deadline(now),
                heartbeat_at=now,
                attempt_count=Briefing.attempt_count + 1,
                error_type=None,
                finished_at=None,
            )
        )
        await session.commit()
        return bool(result.rowcount)


async def heartbeat(briefing_id: str, worker_id: str) -> bool:
    now = _now()
    async with db_module.SessionLocal() as session:
        result = await session.execute(
            update(Briefing)
            .where(
                Briefing.id == briefing_id,
                Briefing.status == "running",
                Briefing.lease_owner == worker_id,
            )
            .values(heartbeat_at=now, lease_expires_at=_lease_deadline(now))
        )
        await session.commit()
        return bool(result.rowcount)


async def heartbeat_loop(briefing_id: str, worker_id: str) -> None:
    interval = max(5.0, settings.briefing_lease_seconds / 3)
    while True:
        await asyncio.sleep(interval)
        if not await heartbeat(briefing_id, worker_id):
            return


async def release(briefing_id: str, worker_id: str) -> None:
    """Devolve um job cancelado graciosamente à fila."""
    async with db_module.SessionLocal() as session:
        await session.execute(
            update(Briefing)
            .where(
                Briefing.id == briefing_id,
                Briefing.status == "running",
                Briefing.lease_owner == worker_id,
            )
            .values(
                status="queued",
                checkpoint="queued",
                lease_owner=None,
                lease_expires_at=None,
                heartbeat_at=None,
            )
        )
        await session.commit()


async def append_event(
    session: AsyncSession,
    briefing: Briefing,
    event_type: str,
    payload: dict,
) -> BriefingEvent:
    briefing.last_event_sequence = (briefing.last_event_sequence or 0) + 1
    event = BriefingEvent(
        briefing_id=briefing.id,
        sequence=briefing.last_event_sequence,
        event_type=event_type,
        payload_json=payload,
    )
    session.add(event)
    await session.flush()
    return event


async def retry(session: AsyncSession, briefing: Briefing) -> None:
    if briefing.status != "error":
        raise ValueError("Apenas briefings com erro podem ser reenfileirados.")
    briefing.status = "queued"
    briefing.checkpoint = "queued"
    briefing.error_type = None
    briefing.finished_at = None
    briefing.lease_owner = None
    briefing.lease_expires_at = None
    briefing.heartbeat_at = None
    await session.commit()


async def cancel(session: AsyncSession, briefing: Briefing) -> None:
    """Marca o job como cancelado antes de interromper a task em memória.

    A ordem é importante: `run_briefing` não pode devolver o job à fila quando
    receber CancelledError por uma ação explícita do usuário.
    """
    if briefing.status in {"completed", "error", "cancelled"}:
        raise ValueError("Este briefing já foi finalizado.")
    briefing.status = "cancelled"
    briefing.checkpoint = "cancelled"
    briefing.error_type = "CancelledByUser"
    briefing.finished_at = _now()
    briefing.lease_owner = None
    briefing.lease_expires_at = None
    briefing.heartbeat_at = None
    await append_event(
        session,
        briefing,
        "error",
        {
            "message": "Solicitação cancelada. Estou pronto para um novo comando.",
            "error_type": "CancelledByUser",
            "cancelled": True,
        },
    )
    await session.commit()


class BriefingDispatcher:
    def __init__(self) -> None:
        self._active: dict[str, asyncio.Task[None]] = {}
        self._supervisor: asyncio.Task[None] | None = None
        self._wake = asyncio.Event()
        self._running = False

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._supervisor = asyncio.create_task(self._supervise(), name="briefing-dispatcher")
        self._wake.set()

    def is_alive(self) -> bool:
        """Telemetria somente-leitura: o supervisor está de pé?"""
        return self._running and self._supervisor is not None and not self._supervisor.done()

    async def stop(self) -> None:
        self._running = False
        self._wake.set()
        if self._supervisor:
            self._supervisor.cancel()
            await asyncio.gather(self._supervisor, return_exceptions=True)
            self._supervisor = None
        tasks = list(self._active.values())
        for task in tasks:
            task.cancel()
        if tasks:
            try:
                async with asyncio.timeout(settings.briefing_shutdown_grace_seconds):
                    await asyncio.gather(*tasks, return_exceptions=True)
            except TimeoutError:
                logger.warning("encerramento do dispatcher excedeu a tolerância")
        self._active.clear()

    def submit(self, briefing_id: str) -> None:
        current = self._active.get(briefing_id)
        if current and not current.done():
            return
        task = asyncio.create_task(self._execute(briefing_id), name=f"briefing-job:{briefing_id}")
        self._active[briefing_id] = task
        task.add_done_callback(lambda done, job_id=briefing_id: self._finished(job_id, done))

    def cancel(self, briefing_id: str) -> bool:
        """Interrompe a task local; o estado durável deve ser marcado antes."""
        task = self._active.get(briefing_id)
        if not task or task.done():
            return False
        task.cancel()
        return True

    def _finished(self, briefing_id: str, task: asyncio.Task[None]) -> None:
        if self._active.get(briefing_id) is task:
            self._active.pop(briefing_id, None)
        if not task.cancelled() and task.exception():
            logger.error(
                "executor de briefing terminou inesperadamente: %s",
                type(task.exception()).__name__,
            )
        self._wake.set()

    async def _execute(self, briefing_id: str) -> None:
        # Import tardio evita ciclo: briefing publica eventos usando este módulo.
        from app.services.briefing import run_briefing
        from app.services.observability import correlation_context

        worker_id = f"local-{uuid.uuid4()}"
        with correlation_context(f"briefing-{briefing_id}"):
            await run_briefing(briefing_id, worker_id=worker_id)

    async def _recoverable_ids(self) -> list[str]:
        now = _now()
        async with db_module.SessionLocal() as session:
            return list(
                (
                    await session.execute(
                        select(Briefing.id)
                        .where(
                            or_(
                                Briefing.status == "queued",
                                (
                                    (Briefing.status == "running")
                                    & or_(
                                        Briefing.lease_expires_at.is_(None),
                                        Briefing.lease_expires_at < now,
                                    )
                                ),
                            )
                        )
                        .order_by(Briefing.started_at)
                        .limit(20)
                    )
                ).scalars()
            )

    async def scan(self) -> None:
        for briefing_id in await self._recoverable_ids():
            self.submit(briefing_id)

    async def _supervise(self) -> None:
        while self._running:
            try:
                await self.scan()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - supervisor deve sobreviver
                logger.warning("varredura de briefings falhou: %s", type(exc).__name__)
            self._wake.clear()
            try:
                await asyncio.wait_for(
                    self._wake.wait(),
                    timeout=max(0.25, settings.briefing_dispatch_interval_seconds),
                )
            except asyncio.TimeoutError:
                pass


dispatcher = BriefingDispatcher()
