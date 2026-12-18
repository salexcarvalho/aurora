"""Aurora F · heartbeat de proatividade (worker a cada 5 min, sem LLM).

Junta o que chega de fora (sinais em `storage/signals/*.jsonl`) com a agenda do dia e decide
o que **interrompe** o usuário, seguindo a regra do PLANO (seção "Um dia com a Aurora"):

  * interrompe (alerta `importante`/`urgente` no `alerts.jsonl`, que o sino e o Telegram já
    consomem) só o que exige decisão agora: sinal `warning`/`critical`, reunião em 10 min,
    conflito novo de agenda;
  * o resto (sinal `info`) é item de resumo: não gera alerta; aparece no `/api/aurora/now` e
    no resumo de fim de expediente;
  * silêncio 22h–7h (America/Sao_Paulo): só `critical` interrompe; os demais acumulam e saem
    quando o silêncio acaba (mais de 3 acumulados viram um único alerta de resumo);
  * dedupe por `dedupe_key` com TTL, guardado em `storage/signals/.heartbeat-state.json`.

Uptime, clima e execuções do Orca já escrevem no `alerts.jsonl` por conta própria; reemitir
aqui duplicaria o sino. Eles entram no `/now` e no resumo de fim de expediente por esse arquivo.

Reunião que começou sem o Meetbot gravando: o Meetbot só expõe, aqui, o estado do envio da
agenda (`meetbot_sync.get_status`), não o estado de gravação; a regra fica fora (ver docs).

As decisões são funções puras (`now` e fontes injetados); o laço só liga as pontas.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from app.config import get_settings
from app.services import agenda_sync, agenda_view, aurora_alert_feed, aurora_alerts, aurora_endofday, signals

logger = logging.getLogger(__name__)

TZ = ZoneInfo("America/Sao_Paulo")
STATE_FILENAME = ".heartbeat-state.json"
QUIET_START_HOUR = 22
QUIET_END_HOUR = 7
MEETING_LEAD = timedelta(minutes=10)
SIGNAL_OVERLAP = timedelta(hours=6)
INITIAL_LOOKBACK = timedelta(hours=24)
DEFER_MAX_AGE = timedelta(hours=18)
FLUSH_DIGEST_THRESHOLD = 3
NOW_MAX_ITEMS = 5
NOW_ALERT_WINDOW = timedelta(hours=12)
NOW_SIGNAL_WINDOW = timedelta(hours=24)
NOW_INFO_WINDOW = timedelta(hours=6)
NOW_MEETING_WINDOW = timedelta(minutes=60)

ACTION_INTERRUPT = "interrupt"
ACTION_DEFER = "defer"
ACTION_DIGEST = "digest"

K_EVENTS = "events"
K_CONFLICTS = "conflicts"
K_TITLE = "title"
K_START = "start"
SOURCE_AGENDA = "agenda"
SOURCE_HEARTBEAT = "aurora-heartbeat"
ALERT_TO_SEVERITY = {"urgente": "critical", "importante": "warning"}


FIELDS = ("key", "source", "kind", "severity", "title", "body", "at")


@dataclass(frozen=True)
class Candidate:
    key: str
    source: str
    kind: str
    severity: str
    title: str
    body: str
    at: str

    def to_dict(self) -> dict[str, str]:
        return {
            "key": self.key,
            "source": self.source,
            "kind": self.kind,
            "severity": self.severity,
            "title": self.title,
            "body": self.body,
            "at": self.at,
        }

    @classmethod
    def from_dict(cls, raw: Any) -> Candidate | None:
        if not isinstance(raw, dict):
            return None
        try:
            return cls(**{name: str(raw[name]) for name in FIELDS})
        except KeyError:
            return None


@dataclass
class HeartbeatState:
    cursor: datetime | None = None
    seen: dict[str, str] = field(default_factory=dict)
    deferred: list[dict[str, str]] = field(default_factory=list)
    emitted: dict[str, str] = field(default_factory=dict)


@dataclass
class CyclePlan:
    emit: list[Candidate]
    seen_keys: list[str]
    digest: int = 0
    deferred: int = 0


# ------------------------------------------------------------------ regras puras


def is_quiet(now: datetime) -> bool:
    """Silêncio 22h–7h no horário de Brasília."""
    hour = now.astimezone(TZ).hour
    return hour >= QUIET_START_HOUR or hour < QUIET_END_HOUR


def decide(candidate: Candidate, now: datetime) -> str:
    """interrupt = sai agora; defer = acumula até o silêncio acabar; digest = só resumo."""
    if candidate.severity not in ("warning", "critical"):
        return ACTION_DIGEST
    if is_quiet(now) and candidate.severity != "critical":
        return ACTION_DEFER
    return ACTION_INTERRUPT


def alert_level(severity: str) -> str:
    return signals.ALERT_LEVEL_BY_SEVERITY.get(severity, "importante")


def signal_candidates(items: list[signals.Signal]) -> list[Candidate]:
    return [
        Candidate(
            key=s.dedupe_key,
            source=s.source,
            kind=s.kind,
            severity=s.severity,
            title=s.title,
            body=s.body,
            at=s.at.isoformat(timespec="seconds"),
        )
        for s in items
    ]


def _event_by_id(view: dict[str, Any], event_id: str) -> dict[str, Any] | None:
    return next((e for e in view[K_EVENTS] if e["id"] == event_id), None)


def meeting_candidates(view: dict[str, Any], now: datetime) -> list[Candidate]:
    """Reunião que começa nos próximos 10 minutos."""
    found: list[Candidate] = []
    for event in view[K_EVENTS]:
        if event["all_day"]:
            continue
        start = datetime.fromisoformat(event[K_START])
        if not now < start <= now + MEETING_LEAD:
            continue
        minutes = max(1, round((start - now).total_seconds() / 60))
        found.append(
            Candidate(
                key=f"agenda:inicio:{event['id']}",
                source=SOURCE_AGENDA,
                kind="reuniao_em_10min",
                severity="warning",
                title=f"Reunião em {minutes} min: {event[K_TITLE]}",
                body=f"Começa às {start.astimezone(TZ):%H:%M}.",
                at=now.isoformat(timespec="seconds"),
            )
        )
    return found


def conflict_candidates(view: dict[str, Any], now: datetime) -> list[Candidate]:
    """Conflito de agenda ainda relevante (algum dos dois eventos não terminou). `dedupe` torna "novo"."""
    found: list[Candidate] = []
    for conflict in view[K_CONFLICTS]:
        ends = [_event_by_id(view, conflict[side]) for side in ("a_id", "b_id")]
        if not any(e and datetime.fromisoformat(e["end"]) > now for e in ends):
            continue
        pair = "|".join(sorted((conflict["a_id"], conflict["b_id"])))
        found.append(
            Candidate(
                key=f"agenda:conflito:{hashlib.sha1(pair.encode(), usedforsecurity=False).hexdigest()[:16]}",
                source=SOURCE_AGENDA,
                kind="conflito_agenda",
                severity="warning",
                title=f"Conflito de agenda: {conflict['a_title']} x {conflict['b_title']}",
                body=f"Sobreposição de {conflict['overlap_minutes']} min.",
                at=now.isoformat(timespec="seconds"),
            )
        )
    return found


def agenda_candidates(view: dict[str, Any] | None, now: datetime) -> list[Candidate]:
    if view is None:
        return []
    return meeting_candidates(view, now) + conflict_candidates(view, now)


def _rank(candidate: Candidate) -> int:
    return -signals.SEVERITY_RANK.get(candidate.severity, 0)


def _digest_candidate(pending: list[Candidate], now: datetime) -> Candidate:
    titles = "; ".join(c.title for c in pending[:8])
    key = "digest:" + hashlib.sha1("|".join(c.key for c in pending).encode(), usedforsecurity=False).hexdigest()[:16]
    return Candidate(
        key=key,
        source=SOURCE_HEARTBEAT,
        kind="acumulados",
        severity="warning",
        title=f"{len(pending)} avisos acumulados durante o silêncio",
        body=titles[: signals.BODY_MAX],
        at=now.isoformat(timespec="seconds"),
    )


def _flush_deferred(state: HeartbeatState, now: datetime) -> tuple[list[Candidate], list[str]]:
    """Saída do silêncio: libera o que acumulou. Devolve (candidatos a emitir, chaves a marcar vistas)."""
    cutoff = now - DEFER_MAX_AGE
    pending: list[Candidate] = []
    for raw in state.deferred:
        candidate = Candidate.from_dict(raw)
        if candidate is None or candidate.key in state.seen:
            continue
        if datetime.fromisoformat(candidate.at) >= cutoff:
            pending.append(candidate)
    state.deferred = []
    keys = [c.key for c in pending]
    if len(pending) > FLUSH_DIGEST_THRESHOLD:
        return [_digest_candidate(pending, now)], keys
    return pending, keys


def plan_cycle(state: HeartbeatState, candidates: list[Candidate], now: datetime) -> CyclePlan:
    """Decide o ciclo: dedupe, silêncio e acúmulo. Muda `state.deferred`; não emite nada."""
    plan = CyclePlan(emit=[], seen_keys=[])
    handled: set[str] = set()
    if not is_quiet(now):
        released, keys = _flush_deferred(state, now)
        plan.emit.extend(released)
        plan.seen_keys.extend(keys)
        handled.update(keys)
    deferred_keys = {d.get("key") for d in state.deferred}
    for candidate in sorted(candidates, key=_rank):
        if candidate.key in state.seen or candidate.key in handled:
            continue
        handled.add(candidate.key)
        action = decide(candidate, now)
        if action == ACTION_INTERRUPT:
            plan.emit.append(candidate)
            plan.seen_keys.append(candidate.key)
        elif action == ACTION_DEFER and candidate.key not in deferred_keys:
            state.deferred.append(candidate.to_dict())
            plan.deferred += 1
        elif action == ACTION_DIGEST:
            plan.digest += 1
    return plan


def prune_state(state: HeartbeatState, now: datetime) -> None:
    """Remove chaves vistas/alertas emitidos com TTL vencido."""
    for table in (state.seen, state.emitted):
        for key in [k for k, exp in table.items() if _is_expired(exp, now)]:
            del table[key]


def _is_expired(raw: str, now: datetime) -> bool:
    try:
        return datetime.fromisoformat(raw) <= now
    except ValueError:
        return True


# ------------------------------------------------------------------ estado em arquivo


def state_file(directory: Path | None = None) -> Path:
    return (directory or signals.signals_dir()) / STATE_FILENAME


def load_state(directory: Path | None = None) -> HeartbeatState:
    try:
        raw = json.loads(state_file(directory).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return HeartbeatState()
    except (OSError, ValueError):
        logger.warning("heartbeat_state_unreadable")
        return HeartbeatState()
    if not isinstance(raw, dict):
        return HeartbeatState()
    cursor = None
    if isinstance(raw.get("cursor"), str):
        with contextlib.suppress(ValueError):
            cursor = signals.to_aware(datetime.fromisoformat(raw["cursor"]))
    return HeartbeatState(
        cursor=cursor,
        seen=_str_map(raw.get("seen")),
        deferred=[d for d in raw.get("deferred", []) if isinstance(d, dict)]
        if isinstance(raw.get("deferred"), list)
        else [],
        emitted=_str_map(raw.get("emitted")),
    )


def _dict_list(raw: Any) -> list[dict[str, str]]:
    return [d for d in raw if isinstance(d, dict)] if isinstance(raw, list) else []


def _str_map(raw: Any) -> dict[str, str]:
    return {str(k): v for k, v in raw.items() if isinstance(v, str)} if isinstance(raw, dict) else {}


def save_state(state: HeartbeatState, directory: Path | None = None) -> None:
    target = state_file(directory)
    payload = {
        "cursor": state.cursor.isoformat(timespec="seconds") if state.cursor else None,
        "seen": state.seen,
        "deferred": state.deferred,
        "emitted": state.emitted,
    }
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, target)
    except OSError as exc:
        logger.warning("heartbeat_state_unwritable", extra={"error": exc.__class__.__name__})


# ------------------------------------------------------------------ ciclo


def load_agenda_view(now: datetime) -> dict[str, Any] | None:
    day = now.astimezone(TZ).date()
    snapshot = agenda_sync.load_snapshot_for_day(day)
    if snapshot is None:
        return None
    return agenda_view.build_day_view(snapshot.events, day, now, snapshot.captured_at)


Emitter = Callable[[str, str, str], dict]


def _emit(plan: CyclePlan, state: HeartbeatState, emitter: Emitter, now: datetime, ttl: timedelta) -> int:
    expires = (now + ttl).isoformat(timespec="seconds")
    for candidate in plan.emit:
        entry = emitter(alert_level(candidate.severity), candidate.title, candidate.body)
        alert_id = aurora_alert_feed.alert_id(str(entry.get("at", "")), str(entry.get("title", candidate.title)))
        state.emitted[alert_id] = expires
    for key in plan.seen_keys:
        state.seen[key] = expires
    return len(plan.emit)


def run_cycle(
    now: datetime,
    *,
    directory: Path | None = None,
    agenda_loader: Callable[[datetime], dict[str, Any] | None] | None = None,
    emitter: Emitter | None = None,
    ttl: timedelta | None = None,
) -> dict[str, int]:
    """Um tick. Síncrono (E/S de arquivo) e sem exceção para fora: cada fonte falha sozinha."""
    base = directory or signals.signals_dir()
    load_agenda = agenda_loader or load_agenda_view
    emit = emitter or aurora_alerts.emit
    ttl = ttl or timedelta(hours=get_settings().aurora_heartbeat_dedupe_ttl_hours)
    state = load_state(base)
    prune_state(state, now)
    since = (state.cursor - SIGNAL_OVERLAP) if state.cursor else (now - INITIAL_LOOKBACK)
    read = signals.read_signals(base, since)
    candidates = signal_candidates(read.signals)
    try:
        candidates += agenda_candidates(load_agenda(now), now)
    except Exception:  # noqa: BLE001 - agenda é uma fonte; sem ela o resto segue
        logger.warning("heartbeat_agenda_failed")
    plan = plan_cycle(state, candidates, now)
    emitted = _emit(plan, state, emit, now, ttl)
    state.cursor = now
    save_state(state, base)
    return {
        "emitted": emitted,
        "deferred": plan.deferred,
        "digest": plan.digest,
        "skipped_lines": read.skipped,
    }


# ------------------------------------------------------------------ /api/aurora/now


def _safe_url(value: Any) -> str | None:
    return value if isinstance(value, str) and value.startswith(("http://", "https://")) else None


def _now_id(*parts: str) -> str:
    return hashlib.sha1("|".join(parts).encode(), usedforsecurity=False).hexdigest()[:16]


def _signal_item(signal: signals.Signal) -> dict[str, Any]:
    return {
        "id": _now_id("sig", signal.source, signal.dedupe_key),
        "source": signal.source,
        "kind": signal.kind,
        "severity": signal.severity,
        "title": signal.title,
        "body": signal.body or None,
        "at": signal.at.isoformat(timespec="seconds"),
        "action_url": _safe_url(signal.data.get("action_url")) or _safe_url(signal.data.get("url")),
    }


def _signal_items(items: list[signals.Signal], now: datetime) -> list[dict[str, Any]]:
    """Sinais abertos: warning/critical das últimas 24h e info das últimas 6h; uma entrada por chave."""
    chosen: dict[str, signals.Signal] = {}
    for signal in items:  # já vem do mais recente para o mais antigo
        window = NOW_SIGNAL_WINDOW if signal.severity != "info" else NOW_INFO_WINDOW
        if signal.at >= now - window and signal.dedupe_key not in chosen:
            chosen[signal.dedupe_key] = signal
    return [_signal_item(s) for s in chosen.values()]


def _agenda_items(view: dict[str, Any] | None, now: datetime) -> list[dict[str, Any]]:
    if view is None:
        return []
    items: list[dict[str, Any]] = []
    for event in view[K_EVENTS]:
        start = datetime.fromisoformat(event[K_START])
        if event["all_day"] or not now < start <= now + NOW_MEETING_WINDOW:
            continue
        soon = start <= now + MEETING_LEAD
        items.append(
            {
                "id": _now_id("agenda", event["id"]),
                "source": SOURCE_AGENDA,
                "kind": "reuniao",
                "severity": "warning" if soon else "info",
                "title": f"Reunião às {start.astimezone(TZ):%H:%M}: {event[K_TITLE]}",
                "body": None,
                "at": start.isoformat(timespec="seconds"),
                "action_url": None,
            }
        )
    for candidate in conflict_candidates(view, now):
        items.append(
            {
                "id": _now_id("agenda", candidate.key),
                "source": SOURCE_AGENDA,
                "kind": candidate.kind,
                "severity": "warning",
                "title": candidate.title,
                "body": candidate.body,
                "at": candidate.at,
                "action_url": None,
            }
        )
    return items


def _alert_items(alerts: list[aurora_alert_feed.FeedAlert], skip_ids: set[str], now: datetime) -> list[dict[str, Any]]:
    items = []
    for alert in alerts:
        severity = ALERT_TO_SEVERITY.get(alert.level)
        if severity is None or alert.id in skip_ids or alert.at < now - NOW_ALERT_WINDOW:
            continue
        items.append(
            {
                "id": alert.id,
                "source": alert.source,
                "kind": "alerta",
                "severity": severity,
                "title": alert.title,
                "body": alert.body or None,
                "at": alert.at_raw,
                "action_url": None,
            }
        )
    return items


def _item_sort_key(item: dict[str, Any]) -> tuple[int, float]:
    at = signals.to_aware(datetime.fromisoformat(item["at"]))
    return (-signals.SEVERITY_RANK[item["severity"]], -at.timestamp())


async def build_now(
    now: datetime,
    *,
    directory: Path | None = None,
    agenda_loader: Callable[[datetime], dict[str, Any] | None] | None = None,
) -> dict[str, Any]:
    """Payload do `GET /api/aurora/now`: até 5 itens, severidade desc e depois o mais recente."""
    base = directory or signals.signals_dir()
    load_agenda = agenda_loader or load_agenda_view
    read = await asyncio.to_thread(signals.read_signals, base, now - NOW_SIGNAL_WINDOW)
    state = await asyncio.to_thread(load_state, base)
    items = _signal_items(read.signals, now)
    try:
        items += _agenda_items(await asyncio.to_thread(load_agenda, now), now)
    except Exception:  # noqa: BLE001 - agenda indisponível não derruba o /now
        logger.warning("now_agenda_failed")
    items += _alert_items(await aurora_alert_feed.read_alerts(), set(state.emitted), now)
    items.sort(key=_item_sort_key)
    return {
        "generated_at": now.isoformat(timespec="seconds"),
        "quiet_hours": is_quiet(now),
        "items": items[:NOW_MAX_ITEMS],
    }


# ------------------------------------------------------------------ worker


def worker_enabled() -> bool:
    return get_settings().aurora_heartbeat_enabled


class HeartbeatDispatcher:
    """Laço a cada `aurora_heartbeat_interval_seconds`: ciclo de sinais/agenda e resumo de fim de dia."""

    def __init__(self) -> None:
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()

    async def start(self) -> None:
        if not worker_enabled():
            return
        if self._task and not self._task.done():
            return
        self._stop.clear()
        self._task = asyncio.create_task(self._run(), name="aurora-heartbeat-dispatcher")

    def is_alive(self) -> bool:
        return self._task is not None and not self._task.done()

    async def stop(self) -> None:
        self._stop.set()
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def tick(self, now: datetime | None = None) -> dict[str, int]:
        moment = now or datetime.now(timezone.utc)
        result = await asyncio.to_thread(run_cycle, moment)
        if get_settings().aurora_endofday_enabled:
            try:
                await aurora_endofday.generate_if_due(moment)
            except Exception:  # noqa: BLE001 - o resumo nunca derruba o heartbeat
                logger.exception("endofday_failed")
        return result

    async def _run(self) -> None:
        while not self._stop.is_set():
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.exception("heartbeat_tick_failed")
            interval = max(1.0, get_settings().aurora_heartbeat_interval_seconds)
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._stop.wait(), timeout=interval)


dispatcher = HeartbeatDispatcher()
