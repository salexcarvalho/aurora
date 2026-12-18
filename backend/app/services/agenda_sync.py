"""Agenda do Outlook — leitura dos JSONs do coletor externo e sync para o banco.

O coletor grava `latest.json` (e `YYYY-MM-DD.json` por dia) em
`settings.agenda_path`. Este módulo apenas lê: nunca escreve nem segue caminhos
fora do diretório. Arquivo ausente ou JSON inválido vira aviso no log (sem o
conteúdo), nunca derruba o worker.

Sync: eventos viram linhas de `calendar_events` numa conta própria
(`provider="outlook-web"`, status `local_file`, fora do polling OAuth). Eventos
da conta que sumiram do arquivo, dentro da janela que ele cobre, são REMOVIDOS
(o coletor é a fonte da verdade e `calendar_events` não tem coluna de
cancelamento). Eventos cancelados no arquivo são gravados com status
`cancelled`; fora da janela coberta nada é tocado.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import SessionLocal
from app.models import CalendarEvent, IntegrationAccount, User, UserRole
from app.services import agenda_view, meetbot_sync
from app.services.agenda_view import LOCAL_TZ, normalize_events

logger = logging.getLogger(__name__)
settings = get_settings()

PROVIDER = "outlook-web"
LATEST_FILE = "latest.json"
MAX_FILE_BYTES = 8 * 1024 * 1024
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
CALENDAR_COLOR = "#0ea5e9"


class AgendaSnapshot:
    """Conteúdo validado de um JSON do coletor."""

    def __init__(self, captured_at: str | None, days: list[date], events: list[dict[str, Any]]) -> None:
        self.captured_at = captured_at
        self.days = days
        self.events = events

    def window(self) -> tuple[date, date] | None:
        """Janela [primeiro dia, último dia] coberta pelo arquivo."""
        dates = list(self.days) or [e["start"].date() for e in self.events]
        return (min(dates), max(dates)) if dates else None


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        if not path.is_file() or path.stat().st_size > MAX_FILE_BYTES:
            if path.exists():
                logger.warning("agenda_file_unusable", extra={"file": path.name})
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logger.warning("agenda_file_invalid", extra={"file": path.name})
        return None
    if not isinstance(data, dict) or not isinstance(data.get("events"), list):
        logger.warning("agenda_file_invalid", extra={"file": path.name})
        return None
    return data


def _parse_days(raw: Any, fallback: Any = None) -> list[date]:
    values = list(raw) if isinstance(raw, list) else []
    if not values and isinstance(fallback, str):
        values = [fallback]
    days: list[date] = []
    for value in values:
        if isinstance(value, str) and DATE_RE.match(value):
            try:
                days.append(date.fromisoformat(value))
            except ValueError:
                continue
    return days


def load_snapshot(path: Path) -> AgendaSnapshot | None:
    data = _read_json(path)
    if data is None:
        return None
    captured = data.get("captured_at")
    return AgendaSnapshot(
        captured_at=captured if isinstance(captured, str) else None,
        days=_parse_days(data.get("days"), data.get("date")),
        events=normalize_events(data["events"]),
    )


def load_snapshot_for_day(day: date, directory: Path | None = None) -> AgendaSnapshot | None:
    """`latest.json` se cobrir o dia; senão `YYYY-MM-DD.json`; senão o `latest.json`."""
    base = directory or settings.agenda_path
    latest = load_snapshot(base / LATEST_FILE)
    if latest is not None and (not latest.days or day in latest.days):
        return latest
    daily = load_snapshot(base / f"{day.isoformat()}.json")
    return daily or latest


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


async def owner_user_id(session: AsyncSession) -> str | None:
    row = await session.execute(
        select(User.id)
        .join(UserRole, UserRole.user_id == User.id)
        .where(UserRole.role_id == "owner", User.active.is_(True))
        .order_by(User.created_at)
        .limit(1)
    )
    return row.scalar_one_or_none()


async def _ensure_account(session: AsyncSession, user_id: str) -> IntegrationAccount:
    account = (
        await session.execute(
            select(IntegrationAccount).where(
                IntegrationAccount.user_id == user_id,
                IntegrationAccount.provider == PROVIDER,
                IntegrationAccount.external_account_id == PROVIDER,
            )
        )
    ).scalar_one_or_none()
    if account is None:
        account = IntegrationAccount(
            user_id=user_id,
            provider=PROVIDER,
            external_account_id=PROVIDER,
            email="outlook-web@local",
            display_name="Outlook (web)",
            color=CALENDAR_COLOR,
            capabilities_json=["calendar"],
            scopes_json=[],
            token_ciphertext="local-file",  # sem token: dados vêm de arquivo local
            status="local_file",  # fora do polling OAuth do integration_sync
        )
        session.add(account)
        await session.flush()
    return account


def _differs(row: CalendarEvent, values: dict[str, Any]) -> bool:
    for key, value in values.items():
        current = getattr(row, key)
        if isinstance(value, datetime):
            current = _utc(current)
        if current != value:
            return True
    return False


async def sync_snapshot(session: AsyncSession, snapshot: AgendaSnapshot, user_id: str) -> dict[str, int]:
    """Upsert idempotente dos eventos do snapshot + remoção dos sumidos na janela."""
    account = await _ensure_account(session, user_id)
    existing = {
        row.provider_event_id: row
        for row in (await session.execute(select(CalendarEvent).where(CalendarEvent.account_id == account.id)))
        .scalars()
        .all()
    }
    created = updated = 0
    seen: set[str] = set()
    for event in snapshot.events:
        pid = event["id"]
        seen.add(pid)
        values = {
            "title": event["title"][:1000],
            "starts_at": _utc(event["start"]),
            "ends_at": _utc(event["end"]),
            "all_day": event["all_day"],
            "status": "cancelled" if event["canceled"] else event["status"].strip().lower()[:40],
        }
        row = existing.get(pid)
        if row is None:
            session.add(
                CalendarEvent(
                    user_id=user_id,
                    account_id=account.id,
                    provider_event_id=pid,
                    calendar_id=PROVIDER,
                    calendar_name=account.display_name,
                    calendar_color=account.color,
                    **values,
                )
            )
            created += 1
        elif _differs(row, values):
            for key, value in values.items():
                setattr(row, key, value)
            updated += 1

    removed = 0
    window = snapshot.window()
    if window is not None:
        low = _utc(datetime.combine(window[0], time.min, tzinfo=LOCAL_TZ))
        high = _utc(datetime.combine(window[1] + timedelta(days=1), time.min, tzinfo=LOCAL_TZ))
        for pid, row in existing.items():
            if pid not in seen and low <= _utc(row.starts_at) < high:
                await session.delete(row)
                removed += 1

    account.last_sync_at = datetime.now(timezone.utc)
    await session.commit()
    return {"created": created, "updated": updated, "removed": removed, "total": len(snapshot.events)}


def _log_sync_ok(result: dict[str, int]) -> None:
    # Nunca passar `result` em `extra=`: "created" colide com LogRecord.created (KeyError).
    # Os contadores vão na mensagem, único campo que o JsonFormatter/text formatter emitem.
    logger.info(
        "agenda_sync_ok created=%d updated=%d removed=%d total=%d",
        result.get("created", 0),
        result.get("updated", 0),
        result.get("removed", 0),
        result.get("total", 0),
    )


async def sync_once(session: AsyncSession, directory: Path | None = None) -> dict[str, int] | None:
    """Lê `latest.json` e sincroniza. Devolve None se não havia o que sincronizar."""
    snapshot = load_snapshot((directory or settings.agenda_path) / LATEST_FILE)
    if snapshot is None:
        return None
    user_id = await owner_user_id(session)
    if user_id is None:
        logger.warning("agenda_sync_no_owner")
        return None
    result = await sync_snapshot(session, snapshot, user_id)
    await meetbot_sync.on_agenda_synced(snapshot.events)  # nunca levanta (falha só vira log)
    return result


def _warn_if_stale() -> None:
    """Avisa no log (sem conteúdo) quando o coletor externo parou de renovar o snapshot."""
    snapshot = load_snapshot(settings.agenda_path / LATEST_FILE)
    captured = agenda_view.parse_captured_at(snapshot.captured_at if snapshot else None)
    if captured is None:
        return
    age = datetime.now(timezone.utc) - captured
    if age > agenda_view.STALE_AFTER:
        hours = int(age.total_seconds() // 3600)
        logger.warning("agenda_snapshot_stale age_hours=%d (coletor externo sem renovar o arquivo)", hours)


class AgendaDispatcher:
    """Worker periódico: roda no boot (sem bloquear) e a cada `agenda_sync_interval_minutes`.

    Só relê o snapshot do coletor externo; `agenda_sync_interval_minutes=0` desliga o worker.
    """

    def __init__(self) -> None:
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()

    async def start(self) -> None:
        if self._task and not self._task.done():
            return
        if settings.agenda_sync_interval_minutes <= 0:
            logger.info("agenda_sync_disabled")
            return
        self._stop.clear()
        self._task = asyncio.create_task(self._run(), name="agenda-sync-dispatcher")

    def is_alive(self) -> bool:
        return self._task is not None and not self._task.done()

    async def stop(self) -> None:
        self._stop.set()
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _run(self) -> None:
        while not self._stop.is_set():
            try:
                async with SessionLocal() as session:
                    result = await sync_once(session)
                if result:
                    _log_sync_ok(result)
                await asyncio.to_thread(_warn_if_stale)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.exception("agenda_sync_failed")
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._stop.wait(), timeout=settings.agenda_sync_interval_minutes * 60.0)


dispatcher = AgendaDispatcher()
