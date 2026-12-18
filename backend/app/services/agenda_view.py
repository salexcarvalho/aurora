"""Agenda — cálculo puro do dia (conflitos, janelas livres, horas ocupadas).

Sem I/O: recebe eventos já lidos do JSON do coletor e devolve o contrato de
`GET /api/aurora/agenda/today`. Toda a lógica de tempo usa America/Sao_Paulo.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

K_TITLE = "title"
K_START = "start"
K_ORGANIZER = "organizer"
K_ALL_DAY = "all_day"
K_STATUS = "status"
K_RECURRING = "recurring"
K_TEAMS = "teams"
K_CANCELED = "canceled"
K_JOIN_URL = "join_url"
# Nomes aceitos para o link da reunião no JSON do coletor (o primeiro preenchido vale).
JOIN_URL_KEYS = ("join_url", "joinUrl", "online_meeting_url", "onlineMeetingUrl", "teams_url")
MAX_JOIN_URL_CHARS = 2048

try:
    LOCAL_TZ: Any = ZoneInfo("America/Sao_Paulo")
except ZoneInfoNotFoundError:  # pragma: no cover - imagem sem tzdata
    LOCAL_TZ = timezone(timedelta(hours=-3))

WORKDAY_START = time(8, 0)
WORKDAY_END = time(18, 0)
MIN_FREE_MINUTES = 60


STALE_AFTER = timedelta(hours=2)


def parse_captured_at(value: str | None) -> datetime | None:
    """`captured_at` do snapshot como datetime local; None se ausente ou inválido."""
    parsed = _parse_dt(value)
    return parsed.astimezone(LOCAL_TZ) if parsed else None


def freshness_line(captured_at: str | None, now: datetime) -> str | None:
    """Frase de frescor da agenda para o contexto da Aurora; None sem `captured_at` válido."""
    captured = parse_captured_at(captured_at)
    if captured is None:
        return None
    now_local = now.astimezone(LOCAL_TZ)
    hhmm = captured.strftime("%H:%M")
    when = f"às {hhmm}" if captured.date() == now_local.date() else f"em {captured:%d/%m} às {hhmm}"
    line = f"Agenda sincronizada {when}."
    if now_local - captured > STALE_AFTER:
        line += " ATENÇÃO: a agenda pode estar desatualizada; avise o usuário disso ao responder."
    return line


def event_id(title: str, start: str) -> str:
    """Identificador estável do evento (também usado como provider_event_id)."""
    return hashlib.sha256(f"{title}|{start}".encode()).hexdigest()


def _parse_dt(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=LOCAL_TZ)
    return parsed


def _join_url(raw: dict[str, Any]) -> str | None:
    """Link http(s) da reunião (Teams/Meet) se o coletor o grava; nunca é logado."""
    for key in JOIN_URL_KEYS:
        value = raw.get(key)
        if isinstance(value, str):
            url = value.strip()
            if url.lower().startswith(("https://", "http://")) and len(url) <= MAX_JOIN_URL_CHARS and " " not in url:
                return url
    return None


def normalize_event(raw: Any) -> dict[str, Any] | None:
    """Valida um evento bruto do coletor; devolve None se inutilizável."""
    if not isinstance(raw, dict):
        return None
    title = raw.get(K_TITLE)
    start_raw = raw.get(K_START)
    start = _parse_dt(start_raw)
    end = _parse_dt(raw.get("end")) or start
    if not isinstance(title, str) or start is None or end is None:
        return None
    if end < start:
        end = start
    organizer = raw.get(K_ORGANIZER)
    return {
        "id": event_id(title, start_raw),
        K_TITLE: title,
        K_START: start.astimezone(LOCAL_TZ),
        "end": end.astimezone(LOCAL_TZ),
        K_ALL_DAY: bool(raw.get(K_ALL_DAY, False)),
        K_ORGANIZER: organizer if isinstance(organizer, str) and organizer else None,
        K_STATUS: str(raw.get(K_STATUS) or "Busy"),
        K_RECURRING: bool(raw.get(K_RECURRING, False)),
        K_TEAMS: bool(raw.get(K_TEAMS, False)),
        K_CANCELED: bool(raw.get(K_CANCELED, False)),
        K_JOIN_URL: _join_url(raw),
    }


def normalize_events(raw_events: Iterable[Any]) -> list[dict[str, Any]]:
    """Normaliza e deduplica (mesmo título+início) preservando a ordem."""
    seen: dict[str, dict[str, Any]] = {}
    for raw in raw_events:
        event = normalize_event(raw)
        if event is not None:
            seen.setdefault(event["id"], event)
    return list(seen.values())


def _is_active(event: dict[str, Any]) -> bool:
    return not event[K_CANCELED] and event[K_STATUS].strip().lower() != "free"


def _overlaps_day(event: dict[str, Any], day_start: datetime, day_end: datetime) -> bool:
    if event[K_START] == event["end"]:
        return day_start <= event[K_START] < day_end
    return event[K_START] < day_end and event["end"] > day_start


def _merge(intervals: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    merged: list[tuple[datetime, datetime]] = []
    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def find_conflicts(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Pares de eventos com horário (não all_day) que se sobrepõem."""
    timed = sorted((e for e in events if not e[K_ALL_DAY]), key=lambda e: (e[K_START], e["end"]))
    conflicts: list[dict[str, Any]] = []
    for i, a in enumerate(timed):
        for b in timed[i + 1 :]:
            if b[K_START] >= a["end"]:
                break
            overlap = min(a["end"], b["end"]) - b[K_START]
            minutes = int(overlap.total_seconds() // 60)
            if minutes >= 1:
                conflicts.append(
                    {
                        "a_id": a["id"],
                        "b_id": b["id"],
                        "a_title": a[K_TITLE],
                        "b_title": b[K_TITLE],
                        "overlap_minutes": minutes,
                    }
                )
    return conflicts


def busy_intervals(events: list[dict[str, Any]], day_start: datetime, day_end: datetime):
    """União dos intervalos ocupados (sem all_day), recortados ao dia."""
    clipped = [
        (max(e[K_START], day_start), min(e["end"], day_end))
        for e in events
        if not e[K_ALL_DAY] and e["end"] > e[K_START]
    ]
    return _merge([(s, e) for s, e in clipped if e > s])


def find_free_blocks(busy: list[tuple[datetime, datetime]], day: date) -> list[dict[str, Any]]:
    """Janelas livres >= 60 min entre 08:00 e 18:00 locais."""
    work_start = datetime.combine(day, WORKDAY_START, tzinfo=LOCAL_TZ)
    work_end = datetime.combine(day, WORKDAY_END, tzinfo=LOCAL_TZ)
    blocks: list[dict[str, Any]] = []
    cursor = work_start
    for start, end in [*busy, (work_end, work_end)]:
        gap_end = min(start, work_end)
        if gap_end > cursor:
            minutes = int((gap_end - cursor).total_seconds() // 60)
            if minutes >= MIN_FREE_MINUTES:
                blocks.append({K_START: cursor.isoformat(), "end": gap_end.isoformat(), "minutes": minutes})
        cursor = max(cursor, min(end, work_end))
    return blocks


def _serialize(event: dict[str, Any], conflict_ids: set[str]) -> dict[str, Any]:
    return {
        "id": event["id"],
        K_TITLE: event[K_TITLE],
        K_START: event[K_START].isoformat(),
        "end": event["end"].isoformat(),
        K_ALL_DAY: event[K_ALL_DAY],
        K_ORGANIZER: event[K_ORGANIZER],
        K_STATUS: event[K_STATUS],
        K_RECURRING: event[K_RECURRING],
        K_TEAMS: event[K_TEAMS],
        K_JOIN_URL: event[K_JOIN_URL],
        "conflict": event["id"] in conflict_ids,
    }


def build_day_view(
    events: list[dict[str, Any]],
    day: date,
    now: datetime,
    captured_at: str | None = None,
) -> dict[str, Any]:
    """Monta o payload do dia a partir de eventos já normalizados."""
    day_start = datetime.combine(day, time.min, tzinfo=LOCAL_TZ)
    day_end = day_start + timedelta(days=1)
    day_events = sorted(
        (e for e in events if _is_active(e) and _overlaps_day(e, day_start, day_end)),
        key=lambda e: (e[K_START], e["end"]),
    )
    conflicts = find_conflicts(day_events)
    conflict_ids = {c["a_id"] for c in conflicts} | {c["b_id"] for c in conflicts}
    busy = busy_intervals(day_events, day_start, day_end)
    busy_seconds = sum((end - start).total_seconds() for start, end in busy)
    serialized = [_serialize(e, conflict_ids) for e in day_events]

    now_local = now.astimezone(LOCAL_TZ)
    if day == now_local.date():
        next_event = next((s for e, s in zip(day_events, serialized, strict=True) if e[K_START] > now_local), None)
    else:
        next_event = serialized[0] if serialized else None

    return {
        "date": day.isoformat(),
        "captured_at": captured_at,
        "events": serialized,
        "conflicts": conflicts,
        "free_blocks": find_free_blocks(busy, day),
        "busy_hours": round(busy_seconds / 3600, 2),
        "next_event": next_event,
    }
