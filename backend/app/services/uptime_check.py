"""Aurora L5 · disponibilidade dos serviços (worker sem LLM).

Lê `config/monitors.yaml` e, no intervalo de cada alvo, faz a requisição HTTP
(status, latência, texto esperado) e, em https, lê a expiração do certificado.
Cada resultado vira uma linha em `uptime_checks` (retenção de 7 dias) e o estado de
incidente fica em `uptime_incidents`, então sobrevive a reinício do backend:

  * 2 falhas seguidas abrem incidente -> alerta "urgente" (criticidade alta) ou
    "importante"; sem repetição enquanto o incidente estiver aberto;
  * 1 check ok com incidente aberto fecha e emite "info" de recuperação com a duração;
  * certificado a menos de 14 dias de expirar -> 1 alerta por certificado (incidente
    `kind="tls"` aberto até a renovação, sem alerta de fechamento).

Os alertas saem por `aurora_alerts.emit` (JSONL consumido pelo sino/host).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import socket
import ssl
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
import yaml
from cryptography import x509
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import db as db_module
from app.config import get_settings
from app.models import UptimeCheck, UptimeIncident
from app.services import aurora_alerts

logger = logging.getLogger(__name__)

USER_AGENT = "Aurora-Uptime/0.1"
CRIT_HIGH = "alta"
CRIT_MEDIUM = "media"
CRITICALITIES = (CRIT_HIGH, CRIT_MEDIUM, "baixa")
KIND_DOWN = "down"
KIND_TLS = "tls"
FAILURES_TO_OPEN = 2
TLS_WARN_DAYS = 14
TLS_URGENT_DAYS = 3
RETENTION_DAYS = 7
PRUNE_EVERY_SECONDS = 3600.0
MIN_INTERVAL_S = 30.0
DEFAULT_INTERVAL_S = 300.0
DEFAULT_TIMEOUT_S = 10.0
ERROR_MAX_CHARS = 300
BODY_MAX_BYTES = 1024 * 1024
STALE_FACTOR = 3.0
STALE_MIN_SECONDS = 900.0
ALERT_LEVEL_INFO = "info"
ALERT_LEVEL_IMPORTANT = "importante"
ALERT_LEVEL_URGENT = "urgente"
STARTUP_GRACE_SECONDS = 20.0


@dataclass(frozen=True)
class Target:
    id: str
    name: str
    url: str
    method: str = "GET"
    expected_status: int = 200
    expected_text: str | None = None
    timeout_s: float = DEFAULT_TIMEOUT_S
    interval_s: float = DEFAULT_INTERVAL_S
    criticality: str = CRIT_MEDIUM
    verify_tls: bool = True

    @property
    def is_https(self) -> bool:
        return urlsplit(self.url).scheme == "https"


@dataclass
class CheckResult:
    ok: bool
    status_code: int | None = None
    latency_ms: int | None = None
    error: str | None = None
    tls_expires_at: datetime | None = None


# ------------------------------------------------------------------ configuração


def _utc(value: datetime | None) -> datetime | None:
    """Normaliza para UTC (o SQLite dos testes devolve datetimes sem offset)."""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _number(raw: Any, default: float) -> float:
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return default
    return float(raw)


def _parse_target(raw: Any) -> Target | None:
    """Converte uma entrada do YAML; devolve None (e loga) se estiver inválida."""
    if not isinstance(raw, dict):
        return None
    target_id = str(raw.get("id") or "").strip()
    url = str(raw.get("url") or "").strip()
    if not target_id or urlsplit(url).scheme not in ("http", "https") or not urlsplit(url).hostname:
        return None
    criticality = str(raw.get("criticidade") or CRIT_MEDIUM).strip().lower()
    method = str(raw.get("metodo") or "GET").strip().upper()
    expected_text = raw.get("texto_esperado")
    return Target(
        id=target_id[:80],
        name=str(raw.get("nome") or target_id).strip(),
        url=url,
        method=method if method in ("GET", "HEAD") else "GET",
        expected_status=int(_number(raw.get("status_esperado"), 200)),
        expected_text=str(expected_text) if expected_text else None,
        timeout_s=max(1.0, _number(raw.get("timeout_s"), DEFAULT_TIMEOUT_S)),
        interval_s=max(MIN_INTERVAL_S, _number(raw.get("intervalo_s"), DEFAULT_INTERVAL_S)),
        criticality=criticality if criticality in CRITICALITIES else CRIT_MEDIUM,
        verify_tls=raw.get("verify_tls") is not False,
    )


def load_targets(path: Path | None = None) -> list[Target]:
    """Lê o YAML de monitores. Arquivo ausente/ilegível -> lista vazia (e log)."""
    target_path = path or get_settings().uptime_monitors_path
    try:
        document = yaml.safe_load(target_path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        logger.warning("uptime_config_unreadable", extra={"error": exc.__class__.__name__})
        return []
    rows = document.get("monitors") if isinstance(document, dict) else None
    if not isinstance(rows, list):
        return []
    targets: list[Target] = []
    seen: set[str] = set()
    skipped = 0
    for row in rows:
        target = _parse_target(row)
        if target is None or target.id in seen:
            skipped += 1
            continue
        seen.add(target.id)
        targets.append(target)
    if skipped:
        logger.warning("uptime_config_entries_skipped", extra={"count": skipped})
    return targets


# ------------------------------------------------------------------ checagem


def _tls_expiry_sync(host: str, port: int, timeout: float) -> datetime | None:
    """Handshake com validação normal e leitura do certificado do servidor (nada é enviado)."""
    context = ssl.create_default_context()
    with socket.create_connection((host, port), timeout=timeout) as sock:
        with context.wrap_socket(sock, server_hostname=host) as tls:
            der = tls.getpeercert(binary_form=True)
    if not der:
        return None
    return x509.load_der_x509_certificate(der).not_valid_after_utc


async def fetch_tls_expiry(url: str, timeout: float) -> datetime | None:
    """Data de expiração (UTC) do certificado do servidor, ou None se não deu para ler."""
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname:
        return None
    try:
        expires = await asyncio.to_thread(_tls_expiry_sync, parts.hostname, parts.port or 443, timeout)
    except (OSError, ssl.SSLError, ValueError) as exc:
        logger.info("uptime_tls_probe_failed", extra={"error": exc.__class__.__name__})
        return None
    return _utc(expires)


def _evaluate_response(target: Target, response: httpx.Response) -> str | None:
    """Devolve a mensagem de erro, ou None quando a resposta cumpre o esperado."""
    if response.status_code != target.expected_status:
        return f"HTTP {response.status_code} (esperado {target.expected_status})"
    if target.expected_text and target.expected_text not in response.text[:BODY_MAX_BYTES]:
        return "texto esperado ausente na resposta"
    return None


async def run_check(target: Target, client: httpx.AsyncClient | None = None) -> CheckResult:
    """Uma checagem HTTP (+ expiração TLS em https). Nunca levanta."""
    owns_client = client is None
    http = client or httpx.AsyncClient(verify=target.verify_tls, headers={"User-Agent": USER_AGENT})
    started = time.perf_counter()
    result = CheckResult(ok=False)
    try:
        response = await http.request(
            target.method, target.url, timeout=target.timeout_s, headers={"User-Agent": USER_AGENT}
        )
        result.latency_ms = round((time.perf_counter() - started) * 1000)
        result.status_code = response.status_code
        result.error = _evaluate_response(target, response)
        result.ok = result.error is None
    except httpx.TimeoutException:
        result.error = f"timeout após {target.timeout_s:g}s"
    except httpx.HTTPError as exc:
        result.error = f"erro de conexão: {exc.__class__.__name__}"
    finally:
        if owns_client:
            await http.aclose()
    # Cert inválido/autoassinado (verify_tls=false) não passa na validação do handshake:
    # nesse caso a expiração não é monitorada.
    if target.is_https and target.verify_tls:
        result.tls_expires_at = await fetch_tls_expiry(target.url, target.timeout_s)
    return result


# ------------------------------------------------------------------ incidentes


def format_duration(seconds: float) -> str:
    """'menos de 1 min', '12 min', '1 h 05 min', '2 d 3 h'."""
    minutes = int(seconds // 60)
    if minutes < 1:
        return "menos de 1 min"
    if minutes < 60:
        return f"{minutes} min"
    hours, rest = divmod(minutes, 60)
    if hours < 24:
        return f"{hours} h {rest:02d} min"
    days, hours = divmod(hours, 24)
    return f"{days} d {hours} h"


async def _open_incident(session: AsyncSession, target_id: str, kind: str) -> UptimeIncident | None:
    stmt = select(UptimeIncident).where(
        UptimeIncident.target_id == target_id,
        UptimeIncident.kind == kind,
        UptimeIncident.ended_at.is_(None),
    )
    return (await session.execute(stmt.order_by(UptimeIncident.started_at.desc()).limit(1))).scalar_one_or_none()


async def _last_checks_failed(session: AsyncSession, target_id: str) -> bool:
    stmt = (
        select(UptimeCheck.ok)
        .where(UptimeCheck.target_id == target_id)
        .order_by(UptimeCheck.checked_at.desc(), UptimeCheck.id.desc())
        .limit(FAILURES_TO_OPEN)
    )
    flags = list((await session.execute(stmt)).scalars())
    return len(flags) == FAILURES_TO_OPEN and not any(flags)


def _down_alert(target: Target, result: CheckResult) -> None:
    level = ALERT_LEVEL_URGENT if target.criticality == CRIT_HIGH else ALERT_LEVEL_IMPORTANT
    aurora_alerts.emit(
        level,
        f"{target.name} fora do ar",
        f"{target.url} · {result.error or 'sem resposta'} · {FAILURES_TO_OPEN} falhas seguidas",
    )


async def _apply_down_state(session: AsyncSession, target: Target, result: CheckResult, now: datetime) -> None:
    incident = await _open_incident(session, target.id, KIND_DOWN)
    if result.ok and incident is not None:
        incident.ended_at = now
        elapsed = (now - _utc(incident.started_at)).total_seconds()
        aurora_alerts.emit(ALERT_LEVEL_INFO, f"{target.name} voltou", f"fora por {format_duration(elapsed)}")
    elif not result.ok and incident is None and await _last_checks_failed(session, target.id):
        session.add(UptimeIncident(target_id=target.id, kind=KIND_DOWN, started_at=now))
        _down_alert(target, result)


def _tls_message(target: Target, expires_at: datetime, now: datetime) -> tuple[str, str, str]:
    days_left = (expires_at - now).days
    when = expires_at.strftime("%d/%m/%Y")
    if expires_at <= now:
        return ALERT_LEVEL_URGENT, f"Certificado de {target.name} expirou", f"{target.url} · expirou em {when}"
    level = ALERT_LEVEL_URGENT if days_left < TLS_URGENT_DAYS else ALERT_LEVEL_IMPORTANT
    return level, f"Certificado de {target.name} expira em {days_left} dias", f"{target.url} · vence em {when}"


async def _apply_tls_state(session: AsyncSession, target: Target, result: CheckResult, now: datetime) -> None:
    expires_at = _utc(result.tls_expires_at)
    if expires_at is None:
        return
    incident = await _open_incident(session, target.id, KIND_TLS)
    expiring = expires_at - now < timedelta(days=TLS_WARN_DAYS)
    if expiring and incident is None:
        session.add(UptimeIncident(target_id=target.id, kind=KIND_TLS, started_at=now))
        level, title, body = _tls_message(target, expires_at, now)
        aurora_alerts.emit(level, title, body)
    elif not expiring and incident is not None:
        incident.ended_at = now


async def record_result(
    session: AsyncSession, target: Target, result: CheckResult, now: datetime | None = None
) -> None:
    """Grava o check e aplica as regras de incidente/TLS (commit incluso)."""
    moment = _utc(now) or _now()
    session.add(
        UptimeCheck(
            target_id=target.id,
            checked_at=moment,
            ok=result.ok,
            status_code=result.status_code,
            latency_ms=result.latency_ms,
            error=(result.error or None) and result.error[:ERROR_MAX_CHARS],
            tls_expires_at=_utc(result.tls_expires_at),
        )
    )
    await session.flush()
    await _apply_down_state(session, target, result, moment)
    await _apply_tls_state(session, target, result, moment)
    await session.commit()


async def prune(session: AsyncSession, now: datetime | None = None) -> int:
    """Apaga checks com mais de 7 dias. Devolve quantas linhas saíram."""
    cutoff = (_utc(now) or _now()) - timedelta(days=RETENTION_DAYS)
    result = await session.execute(delete(UptimeCheck).where(UptimeCheck.checked_at < cutoff))
    await session.commit()
    return result.rowcount or 0


# ------------------------------------------------------------------ worker


async def check_target(target: Target, client: httpx.AsyncClient | None = None) -> CheckResult:
    result = await run_check(target, client)
    async with db_module.SessionLocal() as session:
        await record_result(session, target, result)
    return result


class UptimeDispatcher:
    """Laço leve: a cada tick roda os alvos cujo intervalo venceu (primeira vez, no startup)."""

    def __init__(self) -> None:
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()
        self._next_due: dict[str, float] = {}
        self._last_prune = 0.0

    async def start(self) -> None:
        if not get_settings().uptime_enabled:
            return
        if self._task and not self._task.done():
            return
        self._stop.clear()
        self._task = asyncio.create_task(self._run(), name="uptime-dispatcher")

    def is_alive(self) -> bool:
        return self._task is not None and not self._task.done()

    async def stop(self) -> None:
        self._stop.set()
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def tick(self, targets: list[Target] | None = None, monotonic: float | None = None) -> int:
        """Executa os alvos vencidos. Devolve quantos foram checados."""
        now_mono = time.monotonic() if monotonic is None else monotonic
        all_targets = load_targets() if targets is None else targets
        due = [t for t in all_targets if self._next_due.get(t.id, 0.0) <= now_mono]
        for target in due:
            self._next_due[target.id] = now_mono + target.interval_s
        await asyncio.gather(*(self._safe_check(t) for t in due))
        await self._maybe_prune(now_mono)
        return len(due)

    @staticmethod
    async def _safe_check(target: Target) -> None:
        try:
            await check_target(target)
        except Exception:  # noqa: BLE001 - um alvo com problema não derruba os demais
            logger.exception("uptime_check_failed", extra={"target": target.id})

    async def _maybe_prune(self, now_mono: float) -> None:
        if self._last_prune and now_mono - self._last_prune < PRUNE_EVERY_SECONDS:
            return
        self._last_prune = now_mono
        try:
            async with db_module.SessionLocal() as session:
                await prune(session)
        except Exception:  # noqa: BLE001
            logger.exception("uptime_prune_failed")

    async def _run(self) -> None:
        # Folga no startup: o próprio backend (alvo aurora-api) ainda não está aceitando conexões.
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(self._stop.wait(), timeout=STARTUP_GRACE_SECONDS)
        while not self._stop.is_set():
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.exception("uptime_dispatcher_tick_failed")
            interval = max(1.0, get_settings().uptime_tick_seconds)
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._stop.wait(), timeout=interval)


dispatcher = UptimeDispatcher()


# ------------------------------------------------------------------ leitura (API)


def _percentile(values: list[int], pct: float) -> int | None:
    """Percentil por posição mais próxima (nearest-rank)."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, -(-len(ordered) * pct // 100))
    return ordered[int(rank) - 1]


def _uptime_pct(rows: list[UptimeCheck]) -> float | None:
    if not rows:
        return None
    return round(100.0 * sum(1 for r in rows if r.ok) / len(rows), 2)


def _iso(value: datetime | None) -> str | None:
    moment = _utc(value)
    return moment.isoformat() if moment else None


def _status(target: Target, last: UptimeCheck | None, now: datetime) -> str:
    if last is None:
        return "unknown"
    age = (now - _utc(last.checked_at)).total_seconds()
    if age > max(STALE_FACTOR * target.interval_s, STALE_MIN_SECONDS):
        return "unknown"
    return "up" if last.ok else "down"


def _target_summary(
    target: Target, rows: list[UptimeCheck], incident: UptimeIncident | None, now: datetime
) -> dict[str, Any]:
    """`rows` em ordem cronológica, últimos 7 dias."""
    last = rows[-1] if rows else None
    day_ago = now - timedelta(hours=24)
    rows_24h = [r for r in rows if _utc(r.checked_at) >= day_ago]
    latencies = [r.latency_ms for r in rows_24h if r.ok and r.latency_ms is not None]
    tls_row = next((r for r in reversed(rows) if r.tls_expires_at is not None), None)
    tls_expires = _utc(tls_row.tls_expires_at) if tls_row else None
    return {
        "id": target.id,
        "name": target.name,
        "url": target.url,
        "criticality": target.criticality,
        "status": _status(target, last, now),
        "last_checked_at": _iso(last.checked_at) if last else None,
        "last_latency_ms": last.latency_ms if last else None,
        "last_status_code": last.status_code if last else None,
        "last_error": last.error if last else None,
        "uptime_24h": _uptime_pct(rows_24h),
        "uptime_7d": _uptime_pct(rows),
        "p50_ms": _percentile(latencies, 50),
        "p95_ms": _percentile(latencies, 95),
        "tls_expires_at": _iso(tls_expires),
        "tls_days_left": (tls_expires - now).days if tls_expires else None,
        "incident_open": incident is not None,
        "incident_started_at": _iso(incident.started_at) if incident else None,
    }


async def build_overview(
    session: AsyncSession, targets: list[Target] | None = None, now: datetime | None = None
) -> dict[str, Any]:
    moment = _utc(now) or _now()
    all_targets = load_targets() if targets is None else targets
    ids = [t.id for t in all_targets]
    rows_by_target: dict[str, list[UptimeCheck]] = {i: [] for i in ids}
    incidents: dict[str, UptimeIncident] = {}
    if ids:
        since = moment - timedelta(days=RETENTION_DAYS)
        checks = await session.execute(
            select(UptimeCheck)
            .where(UptimeCheck.target_id.in_(ids), UptimeCheck.checked_at >= since)
            .order_by(UptimeCheck.checked_at, UptimeCheck.id)
        )
        for row in checks.scalars():
            rows_by_target[row.target_id].append(row)
        open_rows = await session.execute(
            select(UptimeIncident).where(
                UptimeIncident.target_id.in_(ids),
                UptimeIncident.kind == KIND_DOWN,
                UptimeIncident.ended_at.is_(None),
            )
        )
        incidents = {row.target_id: row for row in open_rows.scalars()}
    summaries = [_target_summary(t, rows_by_target[t.id], incidents.get(t.id), moment) for t in all_targets]
    open_incidents = [
        {"target_id": s["id"], "name": s["name"], "started_at": s["incident_started_at"]}
        for s in summaries
        if s["incident_open"]
    ]
    return {"targets": summaries, "open_incidents": open_incidents}


async def build_history(
    session: AsyncSession, target_id: str, hours: int, now: datetime | None = None
) -> dict[str, Any]:
    moment = _utc(now) or _now()
    stmt = (
        select(UptimeCheck)
        .where(UptimeCheck.target_id == target_id, UptimeCheck.checked_at >= moment - timedelta(hours=hours))
        .order_by(UptimeCheck.checked_at, UptimeCheck.id)
    )
    rows = (await session.execute(stmt)).scalars().all()
    items = [
        {
            "checked_at": _iso(r.checked_at),
            "ok": r.ok,
            "status_code": r.status_code,
            "latency_ms": r.latency_ms,
            "error": r.error,
        }
        for r in rows
    ]
    return {"target_id": target_id, "items": items}
