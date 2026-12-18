"""Resumo textual da agenda interna (snapshot local) para o contexto do Aurora e dos especialistas.

Somente leitura de `storage/agenda` via `agenda_sync`/`agenda_view`, sem LLM e sem rede. O dono da agenda
é o usuário `owner`: para qualquer outro usuário o resumo é vazio, como em `aurora_context`.
Títulos vêm de calendário externo, então são tratados como dado não confiável (redação de segredos e
delimitadores anti-injeção no texto final).
"""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.services import agenda_sync, agenda_view, injection_guard

SOURCE = "agenda"
MAX_EVENTS_PER_DAY = 8
TITLE_MAX_CHARS = 80
WEEKDAYS = ("seg", "ter", "qua", "qui", "sex", "sáb", "dom")
RELATIVE = {0: "hoje", 1: "amanhã"}
GUIDANCE = (
    "Esta é a agenda interna do Aurora (fonte primária): não diga que não tem acesso à agenda. "
    "Dia 'sem dados' significa agenda não sincronizada, não dia livre."
)


def _covers(snapshot: agenda_sync.AgendaSnapshot | None, day: date) -> bool:
    """O snapshot só prova "sem eventos" para dias que ele realmente cobre."""
    if snapshot is None:
        return False
    if snapshot.days:
        return day in snapshot.days
    window = snapshot.window()
    return window is None or window[0] <= day <= window[1]


def _clean_title(value: Any) -> str:
    text = " ".join(str(value or "sem título").split())
    return injection_guard.redact_secrets(text)[:TITLE_MAX_CHARS]


def _hhmm(iso: str) -> str:
    return datetime.fromisoformat(iso).astimezone(agenda_view.LOCAL_TZ).strftime("%H:%M")


def _label(day: date, today: date) -> str:
    relative = RELATIVE.get((day - today).days)
    stamp = f"{WEEKDAYS[day.weekday()]} {day:%d/%m}"
    return f"{relative}, {stamp}" if relative else stamp


def _event_line(event: dict[str, Any]) -> str:
    when = "dia inteiro" if event.get("all_day") else f"{_hhmm(event['start'])}-{_hhmm(event['end'])}"
    flags = (" (conflito)" if event.get("conflict") else "") + (" [Teams]" if event.get("teams") else "")
    return f"- {when} {_clean_title(event.get('title'))}{flags}"


def _detail_lines(view: dict[str, Any]) -> list[str]:
    lines: list[str] = []
    for conflict in view["conflicts"][:3]:
        lines.append(
            f"  conflito: {_clean_title(conflict['a_title'])} x {_clean_title(conflict['b_title'])} "
            f"({conflict['overlap_minutes']} min)"
        )
    blocks = [f"{_hhmm(b['start'])}-{_hhmm(b['end'])}" for b in view["free_blocks"][:3]]
    if blocks:
        lines.append("  janelas livres (>=60 min): " + ", ".join(blocks))
    lines.append(f"  horas ocupadas: {view['busy_hours']}")
    return lines


def _day_lines(day: date, today: date, snapshot: agenda_sync.AgendaSnapshot | None, now: datetime, detailed: bool):
    label = _label(day, today)
    if not _covers(snapshot, day) or snapshot is None:
        synced = f"última sincronização {snapshot.captured_at}" if snapshot and snapshot.captured_at else "nunca"
        return [f"Agenda {label}: SEM DADOS sincronizados ({synced})."]
    view = agenda_view.build_day_view(snapshot.events, day, now, snapshot.captured_at)
    events = view["events"]
    if not events:
        return [f"Agenda {label}: nenhum evento."]
    lines = [f"Agenda {label}: {len(events)} evento(s)."]
    lines.extend(_event_line(event) for event in events[:MAX_EVENTS_PER_DAY])
    if len(events) > MAX_EVENTS_PER_DAY:
        lines.append(f"- ... mais {len(events) - MAX_EVENTS_PER_DAY} evento(s)")
    if detailed:
        lines.extend(_detail_lines(view))
    return lines


def digest_text(days: int, now: datetime, *, detailed: bool = False) -> str:
    """Resumo dos próximos `days` dias a partir de `now` (fuso local), já envolto como dado não confiável.

    Faz leitura de arquivo: chame fora do event loop (`asyncio.to_thread`).
    """
    local_now = now.astimezone(agenda_view.LOCAL_TZ)
    today = local_now.date()
    lines: list[str] = []
    for offset in range(days):
        day = today + timedelta(days=offset)
        lines.extend(_day_lines(day, today, agenda_sync.load_snapshot_for_day(day), local_now, detailed))
    return injection_guard.wrap_untrusted(SOURCE, "\n".join(lines)) + "\n" + GUIDANCE


async def owner_digest(
    session: AsyncSession,
    user_id: str | None,
    now: datetime,
    *,
    days: int = 2,
    detailed: bool = False,
) -> str:
    """Resumo da agenda para o dono (ou rotina do sistema, sem usuário); vazio para outro usuário."""
    owner = await agenda_sync.owner_user_id(session)
    if owner is None or (user_id is not None and user_id != owner):
        return ""
    return await asyncio.to_thread(digest_text, days, now, detailed=detailed)
