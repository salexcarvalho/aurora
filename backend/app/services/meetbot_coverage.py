"""Cobertura do Meetbot sobre a agenda do dia: quais reuniões vão ser gravadas.

Cruza a agenda (`agenda_view`) com `GET {MEETBOT_URL}/api/agent/meetings?date=YYYY-MM-DD`
(`Authorization: Bearer <MEETBOT_AGENT_TOKEN>`). Só leitura. Casamento, em ordem:
`icalUid == id do evento`, `join_url` normalizado, título + início. Dailies/retros
(regex sem caso/acento) são classificadas e não entram no aviso de "sem gravação".
Reunião sem link e sem correspondência no Meetbot não é gravável: fica fora do aviso.
Endpoint 404/inacessível/sem token devolve `{available: false, reason}`; nada propaga.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.services import meetbot_sync
from app.services.agenda_view import K_JOIN_URL, K_START, K_TITLE, LOCAL_TZ
from app.services.weather_alerts import normalize

logger = logging.getLogger(__name__)

MEETINGS_PATH = "/api/agent/meetings"
REQUEST_TIMEOUT = httpx.Timeout(10.0, connect=5.0)
KIND_DAILY = "daily"
KIND_RETRO = "retro"
KIND_REGULAR = "regular"
DAILY_RE = re.compile(r"\b(daily|stand-?up|stand up)\b")
RETRO_RE = re.compile(r"\b(retro|retrospectiva)\b")
K_AVAILABLE = "available"
K_REASON = "reason"

# Transporte httpx injetável (testes); None usa o padrão.
_transport: httpx.AsyncBaseTransport | None = None


def classify(title: str) -> str:
    text = normalize(title)
    if RETRO_RE.search(text):
        return KIND_RETRO
    return KIND_DAILY if DAILY_RE.search(text) else KIND_REGULAR


def normalize_url(url: str | None) -> str | None:
    """Host + caminho em minúsculas, sem query, fragmento nem barra final."""
    if not isinstance(url, str) or not url.strip():
        return None
    parts = urlsplit(url.strip())
    if not parts.netloc:
        return None
    return f"{parts.netloc.lower()}{parts.path.rstrip('/').lower()}"


def _minute(value: Any) -> str | None:
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=LOCAL_TZ)
    return parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M")


def _is_skipped(meeting: dict[str, Any]) -> bool:
    if meeting.get("skipRecording"):
        return True
    return str(meeting.get("status") or "").strip().lower().startswith("skip")


def _index(meetings: list[dict[str, Any]]) -> tuple[dict[str, dict], dict[str, dict], dict[tuple[str, str], dict]]:
    by_uid: dict[str, dict] = {}
    by_url: dict[str, dict] = {}
    by_title: dict[tuple[str, str], dict] = {}
    for meeting in meetings:
        if meeting.get("icalUid"):
            by_uid.setdefault(str(meeting["icalUid"]), meeting)
        url = normalize_url(meeting.get("url"))
        if url:
            by_url.setdefault(url, meeting)
        minute = _minute(meeting.get("start"))
        if minute:
            by_title.setdefault((normalize(str(meeting.get("title") or "")), minute), meeting)
    return by_uid, by_url, by_title


def match_event(event: dict[str, Any], indexes: tuple[dict, dict, dict]) -> dict[str, Any] | None:
    by_uid, by_url, by_title = indexes
    found = by_uid.get(event["id"])
    if found is None:
        url = normalize_url(event.get(K_JOIN_URL))
        found = by_url.get(url) if url else None
    if found is None:
        found = by_title.get((normalize(event[K_TITLE]), _minute(event[K_START]) or ""))
    return found


def _row(event: dict[str, Any], meeting: dict[str, Any] | None) -> dict[str, Any]:
    recording = meeting is not None and not _is_skipped(meeting)
    return {
        "id": event["id"],
        K_TITLE: event[K_TITLE],
        K_START: event[K_START],
        "end": event["end"],
        "kind": classify(event[K_TITLE]),
        "online": bool(event.get(K_JOIN_URL)) or meeting is not None,
        "matched": meeting is not None,
        "recording": recording,
        "meetbot_id": str(meeting["id"]) if meeting and meeting.get("id") is not None else None,
    }


def build_coverage(events: list[dict[str, Any]], meetings: list[dict[str, Any]]) -> dict[str, Any]:
    """Cobertura pura (sem rede): linhas por evento e a lista de reuniões regulares sem gravação."""
    indexes = _index(meetings)
    rows = [_row(event, match_event(event, indexes)) for event in events]
    missing = [r for r in rows if r["kind"] == KIND_REGULAR and r["online"] and not r["recording"]]
    return {
        K_AVAILABLE: True,
        "total": len(rows),
        "recording_count": sum(1 for r in rows if r["recording"]),
        "meetings": rows,
        "missing_recording": [{K_TITLE: r[K_TITLE], K_START: r[K_START]} for r in missing],
    }


def _unavailable(reason: str, events: list[dict[str, Any]]) -> dict[str, Any]:
    """Sem o Meetbot não há como saber: `matched`/`recording` ficam nulos e não há aviso."""
    rows = [{**_row(event, None), "matched": None, "recording": None} for event in events]
    return {K_AVAILABLE: False, K_REASON: reason, "total": len(rows), "meetings": rows, "missing_recording": []}


async def fetch_meetings(day: str) -> list[dict[str, Any]] | str:
    """Reuniões do Meetbot no dia, ou o motivo (texto curto) da indisponibilidade."""
    token = meetbot_sync.agent_token()
    if not token:
        return "Meetbot sem token configurado"
    url = meetbot_sync.meetbot_url() + MEETINGS_PATH
    try:
        async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT, transport=_transport) as client:
            response = await client.get(url, params={"date": day}, headers={"Authorization": f"Bearer {token}"})
    except httpx.HTTPError:
        return "Meetbot inacessível"
    if response.status_code == httpx.codes.NOT_FOUND:
        return "Meetbot sem o endpoint de reuniões (atualize o Meetbot)"
    if not response.is_success:
        return f"Meetbot respondeu HTTP {response.status_code}"
    try:
        data = response.json()
    except ValueError:
        return "Resposta inválida do Meetbot"
    items = data.get("meetings") if isinstance(data, dict) else None
    return [m for m in items if isinstance(m, dict)] if isinstance(items, list) else "Resposta inválida do Meetbot"


async def section_for(day: str, events: list[dict[str, Any]]) -> dict[str, Any]:
    """Seção `meetings` do Bom dia para os eventos (já filtrados) de `day`."""
    result = await fetch_meetings(day)
    if isinstance(result, str):
        logger.info("meetbot_coverage_unavailable")
        return {**_unavailable(result, events), "date": day}
    return {**build_coverage(events, result), "date": day}
