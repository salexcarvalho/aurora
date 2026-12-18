"""Dispatcher local durável para execuções de squads."""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import or_, select, update

import app.db as db_module
from app.config import get_settings
from app.models import SquadRun

logger = logging.getLogger(__name__)
settings = get_settings()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _lease_deadline(now: datetime | None = None) -> datetime:
    return (now or _now()) + timedelta(seconds=max(15, settings.briefing_lease_seconds))


async def claim(run_id: str, worker_id: str) -> bool:
    now = _now()
    async with db_module.SessionLocal() as session:
        result = await session.execute(
            update(SquadRun)
            .where(
                SquadRun.id == run_id,
                or_(
                    SquadRun.status == "queued",
                    (
                        (SquadRun.status == "running")
                        & or_(
                            SquadRun.lease_expires_at.is_(None),
                            SquadRun.lease_expires_at < now,
                        )
                    ),
                ),
            )
            .values(
                status="running",
                lease_owner=worker_id,
                lease_expires_at=_lease_deadline(now),
                heartbeat_at=now,
                attempt_count=SquadRun.attempt_count + 1,
                error_type=None,
                error_message=None,
                finished_at=None,
            )
        )
        await session.commit()
        return bool(result.rowcount)


async def heartbeat(run_id: str, worker_id: str) -> bool:
    now = _now()
    async with db_module.SessionLocal() as session:
        result = await session.execute(
            update(SquadRun)
            .where(
                SquadRun.id == run_id,
                SquadRun.status == "running",
                SquadRun.lease_owner == worker_id,
            )
            .values(heartbeat_at=now, lease_expires_at=_lease_deadline(now), updated_at=now)
        )
        await session.commit()
        return bool(result.rowcount)


async def heartbeat_loop(run_id: str, worker_id: str) -> None:
    interval = max(5.0, settings.briefing_lease_seconds / 3)
    while True:
        await asyncio.sleep(interval)
        if not await heartbeat(run_id, worker_id):
            return


async def release(run_id: str, worker_id: str) -> None:
    async with db_module.SessionLocal() as session:
        await session.execute(
            update(SquadRun)
            .where(
                SquadRun.id == run_id,
                SquadRun.status == "running",
                SquadRun.lease_owner == worker_id,
            )
            .values(
                status="queued",
                lease_owner=None,
                lease_expires_at=None,
                heartbeat_at=None,
                updated_at=_now(),
            )
        )
        await session.commit()


class SquadDispatcher:
    def __init__(self) -> None:
        self._active: dict[str, asyncio.Task[None]] = {}
        self._supervisor: asyncio.Task[None] | None = None
        self._wake = asyncio.Event()
        self._running = False

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._supervisor = asyncio.create_task(self._supervise(), name="squad-dispatcher")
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
                logger.warning("encerramento do dispatcher de squads excedeu a tolerância")
        self._active.clear()

    def submit(self, run_id: str) -> None:
        current = self._active.get(run_id)
        if current and not current.done():
            return
        task = asyncio.create_task(self._execute(run_id), name=f"squad-job:{run_id}")
        self._active[run_id] = task
        task.add_done_callback(lambda done, job_id=run_id: self._finished(job_id, done))

    def _finished(self, run_id: str, task: asyncio.Task[None]) -> None:
        if self._active.get(run_id) is task:
            self._active.pop(run_id, None)
        if not task.cancelled() and task.exception():
            logger.error("executor de squad terminou inesperadamente: %s", type(task.exception()).__name__)
        self._wake.set()

    async def _execute(self, run_id: str) -> None:
        from app.services.observability import correlation_context
        from app.services.squad_runtime import run_squad

        worker_id = f"squad-{uuid.uuid4()}"
        with correlation_context(f"squad-{run_id}"):
            await run_squad(run_id, worker_id=worker_id)

    async def _recoverable_ids(self) -> list[str]:
        now = _now()
        async with db_module.SessionLocal() as session:
            return list(
                (
                    await session.execute(
                        select(SquadRun.id)
                        .where(
                            or_(
                                SquadRun.status == "queued",
                                (
                                    (SquadRun.status == "running")
                                    & or_(
                                        SquadRun.lease_expires_at.is_(None),
                                        SquadRun.lease_expires_at < now,
                                    )
                                ),
                            )
                        )
                        .order_by(SquadRun.created_at)
                        .limit(20)
                    )
                ).scalars()
            )

    async def scan(self) -> None:
        for run_id in await self._recoverable_ids():
            self.submit(run_id)

    async def _supervise(self) -> None:
        while self._running:
            try:
                await self.scan()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                logger.warning("varredura de squads falhou: %s", type(exc).__name__)
            self._wake.clear()
            try:
                await asyncio.wait_for(
                    self._wake.wait(),
                    timeout=max(0.25, settings.briefing_dispatch_interval_seconds),
                )
            except asyncio.TimeoutError:
                pass


dispatcher = SquadDispatcher()
