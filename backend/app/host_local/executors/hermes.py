"""Agente Hermes: `agenda.sync` dispara o coletor de agenda que o Hermes já roda e espera o resultado.

`hermes cron run <job>` só agenda a execução para o próximo tick do gateway e volta na hora. Por isso o
executor confere que o gateway está de pé, dispara e acompanha, somente leitura, o `executions.db` do perfil
e o `captured_at` do `latest.json`. Sucesso exige job `completed` E `captured_at` maior que o de antes do
disparo; sem isso o resultado é `unverified` ou erro, nunca sucesso.

Segurança: argv fixo (sem shell), job id constante (nunca vem de parâmetro ou fala), nenhuma saída do Hermes,
caminho de perfil ou conteúdo de agenda vai para o log.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import sqlite3
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from app.config import get_settings
from app.host_local import models
from app.host_local.manifest import AgentSpec
from app.services import desktop_host

logger = logging.getLogger(__name__)

# Job do Hermes que coleta a agenda (o das 07h). Fixo: o verbo não aceita parâmetro.
AGENDA_JOB_ID = "e70bf027cefe"
ENV_BIN = "HERMES_BIN"
ENV_PROFILE_DIR = "HERMES_PROFILE_DIR"
DEFAULT_PROFILE = "salex"
CRON = "cron"
DB_RELATIVE = (CRON, "executions.db")
UNAVAILABLE = "unavailable"
K_CAPTURED = "captured_at"
LATEST_FILE = "latest.json"
MAX_LATEST_BYTES = 8 * 1024 * 1024

POLL_SECONDS = 3.0
WAIT_SECONDS = 150.0
GRACE_SECONDS = 6.0  # job concluído: tempo extra para o `captured_at` aparecer
COOLDOWN_SECONDS = 120.0
CLOCK_SLACK_SECONDS = 2.0

STATUS_COMPLETED = "completed"
IN_PROGRESS = frozenset({"claimed", "running"})
RECENT = "recente"
NO_RECORD = "sem_registro"

HINT_OUTLOOK = "Confira o login do Outlook no perfil Hermes salex."
GATEWAY_RUNNING = "gateway is running"
GATEWAY_NEGATIONS = ("not running", "stopped")

_lock = asyncio.Lock()


_last_success: float | None = None  # `time.monotonic()` do último sync verificado


@dataclass(frozen=True)
class _Verdict:
    job_status: str
    captured_at: str | None
    advanced: bool


def reset_state() -> None:
    """Zera cooldown e lock (testes)."""
    global _last_success, _lock
    _last_success = None
    _lock = asyncio.Lock()


# ---------------------------------------------------------------- caminhos


def hermes_binary() -> str:
    configured = os.environ.get(ENV_BIN, "").strip()
    candidate = Path(configured).expanduser() if configured else Path.home() / ".local" / "bin" / "hermes"
    if candidate.is_file() and os.access(candidate, os.X_OK):
        return str(candidate)
    found = None if configured else shutil.which("hermes")
    if found:
        return found
    raise models.LocalActionError(models.HOST_UNAVAILABLE, "CLI do Hermes não encontrado no host.", status=UNAVAILABLE)


def profile_dir() -> Path:
    configured = os.environ.get(ENV_PROFILE_DIR, "").strip()
    return Path(configured).expanduser() if configured else Path.home() / ".hermes" / "profiles" / DEFAULT_PROFILE


def executions_db() -> Path:
    return profile_dir().joinpath(*DB_RELATIVE)


def latest_path() -> Path:
    return get_settings().agenda_path / LATEST_FILE


# ---------------------------------------------------------------- CLI


async def _run_cli(binary: str, *args: str) -> tuple[int, str]:
    """Roda o CLI com argv fixo (helper do host agent: sem shell, com timeout e kill). Devolve (código, saída)."""
    try:
        code, out, err = await desktop_host._run_host_command(binary, *args)
    except desktop_host.DesktopHostError as exc:
        raise models.LocalActionError(models.TIMEOUT, "O CLI do Hermes não respondeu.", status="timeout") from exc
    return code, f"{out}\n{err}"


def gateway_is_running(status_output: str) -> bool:
    text = status_output.lower()
    return GATEWAY_RUNNING in text and not any(word in text for word in GATEWAY_NEGATIONS)


async def _ensure_gateway(binary: str) -> None:
    code, out = await _run_cli(binary, CRON, "status")
    if code != 0 or not gateway_is_running(out):
        raise models.LocalActionError(
            models.HOST_UNAVAILABLE,
            "O gateway do Hermes está parado, então o coletor não roda. Suba o hermes-gateway e tente de novo.",
            status=UNAVAILABLE,
        )


async def _trigger(binary: str) -> None:
    code, _ = await _run_cli(binary, CRON, "run", AGENDA_JOB_ID)
    if code != 0:
        logger.warning("hermes: cron run saiu com código %s", code)
        raise models.LocalActionError(models.INTERNAL, "O Hermes recusou o disparo do coletor de agenda.")


# ---------------------------------------------------------------- leitura (somente leitura)


def _parse_dt(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.astimezone()


def read_captured_at(path: Path | None = None) -> str | None:
    """`captured_at` do snapshot (texto original); None se o arquivo falta, é grande ou inválido."""
    target = path or latest_path()
    try:
        if target.stat().st_size > MAX_LATEST_BYTES:
            return None
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    value = data.get(K_CAPTURED) if isinstance(data, dict) else None
    return value if _parse_dt(value) else None


def _advanced(before: str | None, after: str | None) -> bool:
    new = _parse_dt(after)
    if new is None:
        return False
    old = _parse_dt(before)
    return old is None or new > old


def _recent_rows(db: Path) -> list[tuple[str, str, str]]:
    """Últimas execuções do job (id, status, claimed_at), da mais nova para a mais antiga. Somente leitura."""
    try:
        conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=2)
    except sqlite3.Error:
        return []
    try:
        rows = conn.execute(
            "SELECT id, status, claimed_at FROM executions WHERE job_id = ? ORDER BY claimed_at DESC LIMIT 5",
            (AGENDA_JOB_ID,),
        ).fetchall()
    except sqlite3.Error:
        return []
    finally:
        conn.close()
    return [(str(row_id), str(status), str(claimed)) for row_id, status, claimed in rows]


def _new_status(rows: list[tuple[str, str, str]], known: frozenset[str], since: datetime) -> str | None:
    """Status da execução mais recente que não existia antes do disparo e foi reivindicada desde `since`."""
    for row_id, status, claimed_at in rows:
        claimed = _parse_dt(claimed_at)
        if row_id not in known and claimed is not None and claimed >= since:
            return status
    return None


async def _known_ids() -> frozenset[str]:
    rows = await asyncio.to_thread(_recent_rows, executions_db())
    return frozenset(row[0] for row in rows)


async def _job_status(known: frozenset[str], since: datetime) -> str | None:
    return _new_status(await asyncio.to_thread(_recent_rows, executions_db()), known, since)


# ---------------------------------------------------------------- espera


def _failed(job_status: str) -> models.LocalActionError:
    logger.warning("hermes: job de agenda terminou com status %s", job_status)
    return models.LocalActionError(
        models.INTERNAL, f"O coletor de agenda do Hermes terminou com falha ({job_status}). {HINT_OUTLOOK}"
    )


def _unverified(job_status: str) -> models.LocalActionError:
    return models.LocalActionError(
        models.UNVERIFIED,
        f"O coletor do Hermes terminou ({job_status}), mas a agenda não foi atualizada. {HINT_OUTLOOK}",
        status="unverified",
    )


async def _wait_for_verdict(known: frozenset[str], since: datetime, baseline: str | None) -> _Verdict:
    """Espera o job terminar. Falha vira erro; no fim do prazo, `captured_at` novo ainda vale como evidência."""
    deadline = time.monotonic() + WAIT_SECONDS
    done_at: float | None = None
    status = NO_RECORD
    while time.monotonic() < deadline:
        status = await _job_status(known, since) or status
        if status == STATUS_COMPLETED:
            done_at = done_at or time.monotonic()
            captured = read_captured_at()
            if _advanced(baseline, captured) or time.monotonic() - done_at >= GRACE_SECONDS:
                return _Verdict(status, captured, _advanced(baseline, captured))
        elif status not in IN_PROGRESS and status != NO_RECORD:
            raise _failed(status)
        await asyncio.sleep(POLL_SECONDS)
    captured = read_captured_at()
    return _Verdict(status, captured, _advanced(baseline, captured))


def _speech(captured_at: str | None) -> str:
    moment = _parse_dt(captured_at)
    return f"Agenda sincronizada às {moment:%H:%M}." if moment else "Agenda sincronizada."


def _conclude(verdict: _Verdict) -> models.Outcome:
    global _last_success
    if not verdict.advanced:
        if verdict.job_status == STATUS_COMPLETED:
            raise _unverified(verdict.job_status)
        raise models.LocalActionError(models.TIMEOUT, "O coletor de agenda não terminou a tempo.", status="timeout")
    _last_success = time.monotonic()
    return models.Outcome(_evidence(verdict), _speech(verdict.captured_at))


def _evidence(verdict: _Verdict) -> dict:
    return {K_CAPTURED: verdict.captured_at, "job_status": verdict.job_status}


def _recent_outcome() -> models.Outcome | None:
    """Dentro do cooldown de um sucesso: devolve o resultado recente em vez de disparar de novo."""
    last = _last_success
    if last is None or time.monotonic() - last >= COOLDOWN_SECONDS:
        return None
    captured = read_captured_at()
    if captured is None:
        return None
    seconds = int(time.monotonic() - last)
    speech = f"A agenda foi sincronizada há {seconds} segundos; usei esse resultado."
    return models.Outcome({K_CAPTURED: captured, "job_status": RECENT}, speech)


async def _sync(binary: str) -> models.Outcome:
    if not executions_db().is_file():
        raise models.LocalActionError(
            models.HOST_UNAVAILABLE, "Não achei o banco de execuções do Hermes.", status=UNAVAILABLE
        )
    await _ensure_gateway(binary)
    baseline = read_captured_at()
    known = await _known_ids()
    since = datetime.now().astimezone() - timedelta(seconds=CLOCK_SLACK_SECONDS)
    await _trigger(binary)
    return _conclude(await _wait_for_verdict(known, since, baseline))


async def agenda_sync(_spec: AgentSpec, _params: dict) -> models.Outcome:
    if _lock.locked():
        raise models.LocalActionError(models.BUSY, "Já tem uma sincronização da agenda em andamento.", status="started")
    async with _lock:
        recent = _recent_outcome()
        if recent is not None:
            return recent
        return await _sync(hermes_binary())


HANDLERS: dict[str, Callable[[AgentSpec, dict], Awaitable[models.Outcome]]] = {"agenda.sync": agenda_sync}
