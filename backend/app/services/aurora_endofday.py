"""Aurora F · resumo de fim de expediente (18:10, seg-sex).

Grava `storage/briefings/YYYY-MM-DD-fim.md` com o que aconteceu no dia e gera 1 alerta `info`:

  * commits e PRs do dia dos projetos do catálogo (`project_git` só expõe o commit de HEAD:
    conta como "do dia" quando ele é de hoje; PRs vêm dos runs do Orca com `pr_url`);
  * execuções do Orca criadas ou concluídas no dia;
  * incidentes: alertas `importante`/`urgente` do dia e incidentes de uptime ainda abertos;
  * pendências para amanhã: sinais `pr_review`/`task_atribuida` dos últimos 7 dias e a agenda
    do próximo dia útil.

Idempotente (não regera se o arquivo do dia existe). O parágrafo de abertura é opcional: o
modelo fast (`llm.converse`, o mesmo caminho do Bom dia) só recebe números; qualquer falha
segue sem parágrafo. Cada fonte falha sozinha e vira "indisponível" no texto.
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app import db as db_module
from app.models import OrcaRun, Project
from app.services import (
    agenda_sync,
    agenda_view,
    aurora_alert_feed,
    aurora_alerts,
    llm,
    morning_briefing,
    project_git,
    signals,
    uptime_check,
)
from app.services.project_visibility import curated_clause

logger = logging.getLogger(__name__)

TZ = ZoneInfo("America/Sao_Paulo")
RUN_AT = time(18, 10)
SATURDAY = 5
SUFFIX = "-fim.md"
PENDING_KINDS = frozenset({"pr_review", "task_atribuida"})
PENDING_WINDOW = timedelta(days=7)
INCIDENT_LEVELS = ("importante", "urgente")
LLM_TIMEOUT_S = 15.0
LLM_MAX_TOKENS = 220
PARAGRAPH_MAX_CHARS = 600
LIST_MAX = 15
ALERT_TITLE = "Resumo do fim do expediente pronto"
UNAVAILABLE_LINE = "_Indisponível no momento._"
NONE_LINE = "_Nada registrado._"
PARAGRAPH_SYSTEM = (
    "Você é a Aurora, assistente pessoal. Escreva em português do Brasil um parágrafo de fechamento do "
    "dia de trabalho com no máximo 3 frases, tom direto e cordial, usando apenas os números fornecidos. "
    "Não invente dados, não use listas nem markdown."
)

SessionFactory = Callable[[], Any]
GitCollector = Callable[[list[str]], Awaitable[dict[str, tuple[dict | None, str | None]]]]
ParagraphFn = Callable[["DaySummary"], Awaitable[str | None]]
_lock = asyncio.Lock()


@dataclass
class DaySummary:
    day: date
    commits: list[dict[str, str]] = field(default_factory=list)
    prs: list[dict[str, str]] = field(default_factory=list)
    runs: list[dict[str, str]] = field(default_factory=list)
    incidents: list[dict[str, str]] = field(default_factory=list)
    open_incidents: list[str] = field(default_factory=list)
    pending: list[dict[str, str]] = field(default_factory=list)
    tomorrow: dict[str, Any] | None = None
    unavailable: list[str] = field(default_factory=list)


# ------------------------------------------------------------------ caminhos


def briefing_path(day: date, directory: Path | None = None) -> Path:
    return (directory or morning_briefing.briefings_dir()) / f"{day.isoformat()}{SUFFIX}"


def next_workday(day: date) -> date:
    candidate = day + timedelta(days=1)
    while candidate.weekday() >= SATURDAY:
        candidate += timedelta(days=1)
    return candidate


def is_due(now: datetime) -> bool:
    local = now.astimezone(TZ)
    return local.weekday() < SATURDAY and local.time() >= RUN_AT


def _local_day(value: datetime) -> date:
    return (value if value.tzinfo else value.replace(tzinfo=TZ)).astimezone(TZ).date()


# ------------------------------------------------------------------ fontes


async def collect_git(day: date, factory: SessionFactory, git_collector: GitCollector) -> dict[str, list]:
    async with factory() as session:
        query = select(Project).where(Project.path.is_not(None), curated_clause())
        rows = (await session.execute(query)).scalars().all()
    by_path = {p.path: p.name for p in rows if p.path}
    statuses = await git_collector(list(by_path))
    commits = []
    for path, (status, _error) in statuses.items():
        commit = (status or {}).get("last_commit")
        if not commit or not commit.get("date"):
            continue
        try:
            when = datetime.fromisoformat(commit["date"])
        except ValueError:
            continue
        if _local_day(when) == day:
            commits.append({"project": by_path.get(path, path), "subject": str(commit.get("subject", ""))[:120]})
    return {"commits": commits}


async def collect_runs(day: date, factory: SessionFactory) -> dict[str, list]:
    async with factory() as session:
        names = {p.id: p.name for p in (await session.execute(select(Project))).scalars()}
        runs = (await session.execute(select(OrcaRun).order_by(OrcaRun.created_at))).scalars().all()
    todays = [
        r for r in runs if _local_day(r.created_at) == day or (r.finished_at and _local_day(r.finished_at) == day)
    ]
    items = [
        {"project": names.get(r.project_id or "", r.project_id or "?"), "branch": r.branch, "state": r.state}
        for r in todays
    ]
    prs = [
        {"project": names.get(r.project_id or "", r.project_id or "?"), "branch": r.branch, "url": r.pr_url}
        for r in todays
        if r.pr_url
    ]
    return {"runs": items, "prs": prs}


async def collect_incidents(day: date, factory: SessionFactory) -> dict[str, list]:
    alerts = await aurora_alert_feed.read_alerts()
    incidents = [
        {"level": a.level, "title": a.title, "at": a.at_raw}
        for a in alerts
        if a.level in INCIDENT_LEVELS and a.at.astimezone(TZ).date() == day
    ]
    open_names: list[str] = []
    try:
        async with factory() as session:
            overview = await uptime_check.build_overview(session)
        open_names = [i["name"] for i in overview["open_incidents"]]
    except Exception as exc:  # noqa: BLE001 - sem monitors.yaml/DB de uptime os alertas ainda valem
        logger.info("endofday_uptime_skipped", extra={"error": type(exc).__name__})
    incidents.sort(key=lambda i: i["at"])
    return {"incidents": incidents, "open_incidents": open_names}


def collect_pending(now: datetime, directory: Path | None) -> dict[str, list]:
    read = signals.read_signals(directory, now - PENDING_WINDOW)
    chosen: dict[str, signals.Signal] = {}
    for signal in read.signals:
        if signal.kind in PENDING_KINDS and signal.dedupe_key not in chosen:
            chosen[signal.dedupe_key] = signal
    return {"pending": [{"source": s.source, "kind": s.kind, "title": s.title} for s in chosen.values()]}


def collect_tomorrow(day: date) -> dict[str, Any] | None:
    target = next_workday(day)
    snapshot = agenda_sync.load_snapshot_for_day(target)
    if snapshot is None:
        return None
    view = agenda_view.build_day_view(snapshot.events, target, datetime.combine(day, time.min, tzinfo=TZ))
    meetings = [e for e in view["events"] if not e["all_day"]]
    first = meetings[0] if meetings else None
    return {
        "date": target.isoformat(),
        "meetings": len(meetings),
        "conflicts": len(view["conflicts"]),
        "first": {"title": first["title"], "start": first["start"]} if first else None,
    }


async def _safe(name: str, producer: Callable[[], Awaitable[Any]], summary: DaySummary) -> dict[str, Any]:
    try:
        return await producer()
    except Exception as exc:  # noqa: BLE001 - uma fonte nunca derruba o resumo
        logger.warning("endofday_source_failed", extra={"source": name, "error": type(exc).__name__})
        summary.unavailable.append(name)
        return {}


async def gather(
    day: date,
    now: datetime,
    factory: SessionFactory,
    *,
    git_collector: GitCollector = project_git.collect_git_status,
    signals_directory: Path | None = None,
) -> DaySummary:
    summary = DaySummary(day=day)
    git = await _safe("git", lambda: collect_git(day, factory, git_collector), summary)
    runs = await _safe("orca", lambda: collect_runs(day, factory), summary)
    incidents = await _safe("incidentes", lambda: collect_incidents(day, factory), summary)
    pending = await _safe("sinais", lambda: asyncio.to_thread(collect_pending, now, signals_directory), summary)
    tomorrow = await _safe("agenda", lambda: _tomorrow(day), summary)
    summary.commits = git.get("commits", [])
    summary.runs = runs.get("runs", [])
    summary.prs = runs.get("prs", [])
    summary.incidents = incidents.get("incidents", [])
    summary.open_incidents = incidents.get("open_incidents", [])
    summary.pending = pending.get("pending", [])
    summary.tomorrow = tomorrow.get("tomorrow")
    return summary


async def _tomorrow(day: date) -> dict[str, Any]:
    return {"tomorrow": await asyncio.to_thread(collect_tomorrow, day)}


# ------------------------------------------------------------------ texto


def _hhmm(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso).astimezone(TZ).strftime("%H:%M")
    except ValueError:
        return iso


def _bullets(lines: list[str], unavailable: bool) -> list[str]:
    if unavailable:
        return [UNAVAILABLE_LINE]
    if not lines:
        return [NONE_LINE]
    extra = len(lines) - LIST_MAX
    shown = [f"- {line}" for line in lines[:LIST_MAX]]
    return shown + ([f"- ... e mais {extra}"] if extra > 0 else [])


def _tomorrow_lines(summary: DaySummary) -> list[str]:
    tomorrow = summary.tomorrow
    if tomorrow is None:
        return []
    line = f"Agenda de {tomorrow['date']}: {tomorrow['meetings']} reunião(ões), {tomorrow['conflicts']} conflito(s)"
    first = tomorrow["first"]
    if first:
        line += f"; primeira às {_hhmm(first['start'])} ({first['title']})"
    return [line]


def facts_for_llm(summary: DaySummary) -> str:
    """Só números: títulos e assuntos não saem da máquina."""
    return (
        f"commits hoje: {len(summary.commits)}; PRs: {len(summary.prs)}; execuções do Orca: {len(summary.runs)}; "
        f"incidentes do dia: {len(summary.incidents)}; incidentes abertos: {len(summary.open_incidents)}; "
        f"pendências para amanhã: {len(summary.pending)}; "
        f"reuniões amanhã: {(summary.tomorrow or {}).get('meetings', 'sem dados')}."
    )


def render_markdown(summary: DaySummary, paragraph: str | None = None) -> str:
    gone = set(summary.unavailable)
    parts = [f"# Fim do expediente — {summary.day.isoformat()}", ""]
    if paragraph:
        parts += [paragraph, ""]
    parts += ["## Commits e PRs do dia"]
    parts += _bullets(
        [f"{c['project']}: {c['subject']}" for c in summary.commits]
        + [f"PR {p['project']} ({p['branch']}): {p['url']}" for p in summary.prs],
        "git" in gone or "orca" in gone,
    )
    parts += ["", "## Execuções do Orca"]
    parts += _bullets([f"{r['project']} · {r['branch']} · {r['state']}" for r in summary.runs], "orca" in gone)
    parts += ["", "## Incidentes"]
    incident_lines = [f"{_hhmm(i['at'])} [{i['level']}] {i['title']}" for i in summary.incidents]
    incident_lines += [f"Aberto agora: {name}" for name in summary.open_incidents]
    parts += _bullets(incident_lines, "incidentes" in gone)
    parts += ["", "## Pendências para amanhã"]
    pending_lines = [f"{p['source']}/{p['kind']}: {p['title']}" for p in summary.pending] + _tomorrow_lines(summary)
    parts += _bullets(pending_lines, "sinais" in gone and "agenda" in gone)
    if summary.unavailable:
        parts += ["", f"_Fontes indisponíveis: {', '.join(sorted(gone))}._"]
    return "\n".join(parts) + "\n"


async def llm_paragraph(summary: DaySummary) -> str | None:
    """Parágrafo do modelo fast. `None` sem chave ou em qualquer falha (o resumo segue sem ele)."""
    try:
        if not await llm.anthropic_key_configured():
            return None
        result = await asyncio.wait_for(
            llm.converse(
                system=PARAGRAPH_SYSTEM,
                user=facts_for_llm(summary),
                role="fast",
                max_tokens=LLM_MAX_TOKENS,
                timeout=LLM_TIMEOUT_S,
            ),
            timeout=LLM_TIMEOUT_S + 2,
        )
    except Exception as exc:  # noqa: BLE001 - LLM é opcional
        logger.info("endofday_llm_skipped", extra={"error": type(exc).__name__})
        return None
    return (result.text or "").strip()[:PARAGRAPH_MAX_CHARS] or None


# ------------------------------------------------------------------ geração


def _write_atomic(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, path)


def alert_body(summary: DaySummary) -> str:
    return (
        f"{len(summary.commits)} commit(s), {len(summary.prs)} PR(s), {len(summary.incidents)} incidente(s), "
        f"{len(summary.pending)} pendência(s) para amanhã."
    )


async def generate(
    now: datetime,
    *,
    factory: SessionFactory | None = None,
    directory: Path | None = None,
    signals_directory: Path | None = None,
    git_collector: GitCollector = project_git.collect_git_status,
    paragraph_fn: ParagraphFn = llm_paragraph,
) -> Path | None:
    """Gera o resumo do dia. `None` se já existia (idempotente: sem novo alerta nem nova gravação)."""
    day = now.astimezone(TZ).date()
    target = briefing_path(day, directory)
    async with _lock:
        if target.exists():
            return None
        summary = await gather(
            day,
            now,
            factory or db_module.SessionLocal,
            git_collector=git_collector,
            signals_directory=signals_directory,
        )
        paragraph = None
        try:
            paragraph = await paragraph_fn(summary)
        except Exception as exc:  # noqa: BLE001 - parágrafo é opcional
            logger.info("endofday_paragraph_failed", extra={"error": type(exc).__name__})
        await asyncio.to_thread(_write_atomic, target, render_markdown(summary, paragraph))
        aurora_alerts.emit("info", ALERT_TITLE, alert_body(summary))
        return target


async def generate_if_due(now: datetime, **kwargs: Any) -> Path | None:
    """Chamado a cada tick do heartbeat: só age em dia útil depois das 18:10 e uma vez por dia."""
    if not is_due(now):
        return None
    if briefing_path(now.astimezone(TZ).date(), kwargs.get("directory")).exists():
        return None
    return await generate(now, **kwargs)
