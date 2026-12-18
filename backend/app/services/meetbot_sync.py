"""L6 · Meetbot — envia a agenda de hoje e amanhã (dias úteis) para o Meetbot.

Chamado ao fim de cada sync bem-sucedido da agenda (`agenda_sync.sync_once`).
Contrato: `POST {MEETBOT_URL}/api/agent/calendar/import` com
`Authorization: Bearer <MEETBOT_AGENT_TOKEN>` e um corpo por dia-alvo.

Regras: no máximo 1 envio com sucesso a cada 30 min por dia-alvo; sem token o
recurso fica desligado (log informativo uma única vez); falha nunca propaga
para o sync da agenda; 3 ciclos seguidos com falha geram 1 único alerta
"importante" até que um sucesso zere o contador. O token nunca é logado nem
exposto. Estado em JSON pequeno no diretório de alertas (sem migration).

Reuniões "daily" (palavra inteira no título, sem distinguir maiúsculas) nunca são
enviadas: não são gravadas. O Bom dia do Aurora continua mostrando-as (o filtro
vale só aqui, não em `agenda_view`). O estado guarda apenas a contagem.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from app.config import get_settings
from app.services import aurora_alerts
from app.services.agenda_view import K_JOIN_URL, LOCAL_TZ, build_day_view

logger = logging.getLogger(__name__)

DEFAULT_URL = "http://host.docker.internal:39173"
IMPORT_PATH = "/api/agent/calendar/import"
SOURCE = "aurora-outlook"
STATE_FILENAME = "meetbot_sync.json"
WINDOW = timedelta(minutes=30)
REQUEST_TIMEOUT = 10.0
MAX_ATTEMPTS = 3
FAILURE_ALERT_THRESHOLD = 3
LAST_ERROR_MAX = 200
RETRY_STATUS = {429}
WEEKEND_START = 5
# Limites do contrato `AgentCalendarEvent`/`AgentCalendarImportInput` do Meetbot.
MAX_EVENTS = 100
MAX_UID = 500
MAX_TITLE = 300
MAX_ORGANIZER = 200
MAX_STATUS = 40
MAX_TEAMS = 2000

# Chaves do estado persistido, do status público e do payload.
K_FAILURES = "consecutive_failures"
K_WINDOWS = "windows"
K_ERROR = "last_error"
K_SENT_AT = "last_sent_at"
K_COUNT = "last_count"
K_EVENTS = "events"
K_ALERTED = "alerted"
K_SKIPPED = "skipped_daily"
K_ORGANIZER = "organizer"
K_REASON = "error"

# Reuniões daily nunca vão ao Meetbot (palavra inteira; "Dailymotion" não bate).
DAILY_RE = re.compile(r"\bdaily\b", re.IGNORECASE)

# Pausas entre tentativas (segundos). Testes zeram via monkeypatch.
BACKOFF_SECONDS: tuple[float, ...] = (1.0, 3.0)
# Transporte httpx injetável (testes); None usa o padrão.
_transport: httpx.AsyncBaseTransport | None = None
_disabled_logged = False
_lock = asyncio.Lock()


def _empty_state() -> dict[str, Any]:
    return {
        K_WINDOWS: {},
        K_SENT_AT: None,
        K_COUNT: 0,
        K_ERROR: None,
        K_FAILURES: 0,
        K_ALERTED: False,
        K_SKIPPED: 0,
    }


def _setting(name: str, default: str = "") -> str:
    value = getattr(get_settings(), name, None)
    if isinstance(value, str) and value.strip():
        return value.strip()
    return os.getenv(name.upper(), "").strip() or default


def meetbot_url() -> str:
    return _setting("meetbot_url", DEFAULT_URL).rstrip("/")


def _token() -> str:
    return _setting("meetbot_agent_token")


def agent_token() -> str:
    """Token do agente Meetbot (nunca logar nem expor)."""
    return _token()


def is_enabled() -> bool:
    return bool(_token())


def _public_url() -> str:
    """URL sem credenciais embutidas."""
    try:
        return str(httpx.URL(meetbot_url()).copy_with(userinfo=b""))
    except (httpx.InvalidURL, ValueError):
        return DEFAULT_URL


def state_file() -> Path:
    return get_settings().alerts_path / STATE_FILENAME


def _load_state() -> dict[str, Any]:
    state = _empty_state()
    try:
        data = json.loads(state_file().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return state
    except (OSError, ValueError):
        logger.warning("meetbot_state_unreadable")
        return state
    if isinstance(data, dict):
        state.update({k: data[k] for k in state if k in data})
    if not isinstance(state[K_WINDOWS], dict):
        state[K_WINDOWS] = {}
    return state


def _save_state(state: dict[str, Any]) -> None:
    target = state_file()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        tmp.replace(target)
    except OSError as exc:
        logger.warning("meetbot_state_unwritable", extra={K_REASON: exc.__class__.__name__})


def get_status() -> dict[str, Any]:
    """Visão pública do estado (sem token)."""
    state = _load_state()
    return {
        "enabled": is_enabled(),
        "url": _public_url(),
        K_SENT_AT: state[K_SENT_AT],
        K_COUNT: state[K_COUNT],
        K_ERROR: state[K_ERROR],
        K_FAILURES: state[K_FAILURES],
    }


def target_days(now: datetime) -> list[date]:
    """Hoje e amanhã (fuso local), só dias úteis."""
    today = now.astimezone(LOCAL_TZ).date()
    return [d for d in (today, today + timedelta(days=1)) if d.weekday() < WEEKEND_START]


def _is_due(state: dict[str, Any], day: date, now: datetime) -> bool:
    raw = state[K_WINDOWS].get(day.isoformat())
    if not isinstance(raw, str):
        return True
    try:
        last = datetime.fromisoformat(raw)
    except ValueError:
        return True
    return now - last >= WINDOW


def _teams_link(event: dict[str, Any]) -> str | None:
    """`teams` do contrato é a URL https da reunião ou null — nunca booleano. Não logar."""
    url = event.get(K_JOIN_URL)
    if isinstance(url, str) and url.lower().startswith("https://") and len(url) <= MAX_TEAMS:
        return url
    return None


def _is_daily(event: dict[str, Any]) -> bool:
    return bool(DAILY_RE.search(event["title"]))


def _build_day(events: list[dict[str, Any]], day: date, now: datetime) -> tuple[dict[str, Any], int]:
    """Payload do dia e quantas reuniões daily foram deixadas de fora."""
    view = build_day_view(events, day, now)
    kept = [event for event in view[K_EVENTS] if not _is_daily(event)]
    skipped = len(view[K_EVENTS]) - len(kept)
    items = []
    for event in kept[:MAX_EVENTS]:
        item: dict[str, Any] = {
            "uid": event["id"][:MAX_UID],
            "title": event["title"][:MAX_TITLE],
            "start": event["start"],
            "end": event["end"],
            "teams": _teams_link(event),
            "status": event["status"][:MAX_STATUS],
            "recurring": event["recurring"],
        }
        if event[K_ORGANIZER]:
            item[K_ORGANIZER] = event[K_ORGANIZER][:MAX_ORGANIZER]
        items.append(item)
    return {"source": SOURCE, "date": day.isoformat(), K_EVENTS: items}, skipped


def build_payload(events: list[dict[str, Any]], day: date, now: datetime) -> dict[str, Any]:
    """Corpo do import para um dia; `build_day_view` já remove Free/cancelados.

    Respeita os limites do contrato do Meetbot (um campo fora do schema rejeita o
    dia inteiro com HTTP 400). `confirmEmpty` NUNCA é enviado: dia sem eventos não
    cancela reuniões já importadas, evitando apagar a agenda por falha do coletor.
    Reuniões daily são omitidas (ver `DAILY_RE`).
    """
    return _build_day(events, day, now)[0]


def _is_retryable(response: httpx.Response) -> bool:
    return response.status_code >= 500 or response.status_code in RETRY_STATUS


async def _post_with_retry(client: httpx.AsyncClient, payload: dict[str, Any]) -> str | None:
    """Envia com até 3 tentativas. Devolve None em sucesso ou o motivo da falha."""
    url = meetbot_url() + IMPORT_PATH
    headers = {"Authorization": f"Bearer {_token()}"}
    reason = "sem tentativa"
    for attempt in range(MAX_ATTEMPTS):
        try:
            response = await client.post(url, json=payload, headers=headers)
        except httpx.HTTPError as exc:
            reason = exc.__class__.__name__
        else:
            if response.is_success:
                return None
            reason = f"HTTP {response.status_code}"
            if not _is_retryable(response):
                return reason
        if attempt < MAX_ATTEMPTS - 1:
            await asyncio.sleep(BACKOFF_SECONDS[min(attempt, len(BACKOFF_SECONDS) - 1)])
    return reason


def _record_success(state: dict[str, Any], sent: int, skipped: int, now: datetime) -> None:
    state[K_SENT_AT] = now.isoformat(timespec="seconds")
    state[K_COUNT] = sent
    state[K_SKIPPED] = skipped
    state[K_ERROR] = None
    state[K_FAILURES] = 0
    state[K_ALERTED] = False


def _record_failure(state: dict[str, Any], reason: str) -> None:
    state[K_ERROR] = reason[:LAST_ERROR_MAX]
    state[K_FAILURES] += 1
    if state[K_FAILURES] >= FAILURE_ALERT_THRESHOLD and not state[K_ALERTED]:
        state[K_ALERTED] = True
        aurora_alerts.emit(
            "importante",
            "Meetbot sem receber a agenda",
            f"{state['consecutive_failures']} ciclos seguidos falharam ao enviar a agenda ao Meetbot "
            f"({state['last_error']}). Verifique se o Meetbot está no ar e o token vigente.",
        )


async def _send_days(
    state: dict[str, Any], events: list[dict[str, Any]], days: list[date], now: datetime
) -> tuple[int, int, str | None]:
    """Envia cada dia devido. Devolve (enviados, dailies omitidas, primeiro motivo de falha)."""
    sent = 0
    skipped = 0
    failure: str | None = None
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT, transport=_transport) as client:
        for day in days:
            payload, day_skipped = _build_day(events, day, now)
            reason = await _post_with_retry(client, payload)
            if reason is None:
                state[K_WINDOWS][day.isoformat()] = now.isoformat(timespec="seconds")
                sent += len(payload[K_EVENTS])
                skipped += day_skipped
            elif failure is None:
                failure = reason
    return sent, skipped, failure


async def on_agenda_synced(events: list[dict[str, Any]], now: datetime | None = None) -> dict[str, Any] | None:
    """Hook do agenda_sync. Nunca levanta; devolve um resumo ou None se nada foi feito."""
    global _disabled_logged  # noqa: PLW0603
    if not is_enabled():
        if not _disabled_logged:
            _disabled_logged = True
            logger.info("meetbot_sync_disabled", extra={"reason": "MEETBOT_AGENT_TOKEN ausente"})
        return None
    try:
        async with _lock:
            return await _run_cycle(events, now or datetime.now(LOCAL_TZ))
    except Exception:  # noqa: BLE001 - o sync da agenda não pode quebrar por causa do Meetbot
        logger.exception("meetbot_sync_failed")
        return None


async def _run_cycle(events: list[dict[str, Any]], now: datetime) -> dict[str, Any] | None:
    state = _load_state()
    due = [d for d in target_days(now) if _is_due(state, d, now)]
    if not due:
        return None
    sent, skipped, failure = await _send_days(state, events, due, now)
    if failure is None:
        _record_success(state, sent, skipped, now)
        logger.info("meetbot_sync_ok", extra={"days": len(due), K_EVENTS: sent, K_SKIPPED: skipped})
    else:
        _record_failure(state, failure)
        logger.warning("meetbot_sync_error", extra={K_REASON: failure, "failures": state[K_FAILURES]})
    _save_state(state)
    return {"days": len(due), "sent": sent, K_SKIPPED: skipped, K_REASON: failure}
