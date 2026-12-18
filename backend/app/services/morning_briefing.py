"""Bom dia da Aurora — resumo proativo da manhã (sem LLM obrigatório).

Não confundir com `briefing.py` (briefing dos agentes). Este serviço junta, em
um único documento, o que já existe nas fontes locais da Aurora: agenda do
Outlook, clima/alertas do município, incidentes de uptime, top 3 do Radar IA e
tarefas abertas. Cada fonte é isolada: se uma falhar, a seção vira
`available: false` e o resto do resumo sai normalmente.

Saída: `<BRIEFINGS_DIR>/YYYY-MM-DD.json` e `.md` (gravação atômica) e 1 alerta
"info" no hook da Aurora (idempotente por dia, salvo `force`). O parágrafo de
abertura é determinístico; só vira texto do Claude se houver chave Anthropic
(timeout curto, qualquer falha cai no texto determinístico).

Rotina "Aurora, bom dia / boa tarde / boa noite": o resumo tem `period` (manhã, tarde, noite) e `scope`
(hoje ou amanhã). Há um arquivo por (data, período) e o refresh sob demanda refaz o resumo se passou de 30 min.
Além das fontes locais, traz clima detalhado, atividades do Azure DevOps (somente leitura), cobertura do
Meetbot, métricas de negócio (fontes HTTP somente leitura, seção `business`), top 3 projetos em andamento
(com aviso de deploy/CI falhando no GitHub Actions) e `speech`, o texto falado (determinístico, sem LLM obrigatório).

Configuração: `BRIEFINGS_DIR` (padrão `storage/briefings`); horário, dias e liga/desliga vêm de
`morning_settings` (banco) com fallback em `MORNING_BRIEFING_ENABLED/RUN_AT/WEEKDAYS`.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
from collections.abc import Awaitable, Callable
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app import db as db_module
from app.config import PROJECT_ROOT
from app.models import Task
from app.services import (
    agenda_sync,
    agenda_view,
    aurora_alerts,
    azure_devops,
    llm,
    meetbot_coverage,
    metrics_sources,
    morning_projects,
    morning_settings,
    morning_speech,
    morning_weather,
    radar_ia,
    uptime_check,
)

logger = logging.getLogger(__name__)

TZ = ZoneInfo("America/Sao_Paulo")
RUN_AT = time(7, 10)
WEEKDAYS = frozenset({0, 1, 2, 3, 4})
POLL_SECONDS = 300.0  # o worker relê as configurações a cada 5 min (mudança de horário vale sem reiniciar)
STALE_AFTER = timedelta(minutes=30)
MORNING, AFTERNOON, NIGHT = "morning", "afternoon", "night"
PERIODS = (MORNING, AFTERNOON, NIGHT)
SCOPE_TODAY, SCOPE_TOMORROW = "today", "tomorrow"
NOON, EVENING = 12, 18
DIR_ENV = "BRIEFINGS_DIR"
DEFAULT_DIR = "storage/briefings"
ENABLED_ENV = "MORNING_BRIEFING_ENABLED"
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
LLM_TIMEOUT_S = 15.0
LLM_MAX_TOKENS = 220
OPENING_MAX_CHARS = 600
TOP_RADAR = 3
TOP_TASKS = 5

# Chaves repetidas do contrato JSON.
K_AVAILABLE = "available"
K_TITLE = "title"
K_STARTED_AT = "started_at"
K_NAME = "name"
K_DATE = "date"
K_FIRST = "first_meeting"
K_ALERTS = "alerts"
K_INCIDENTS = "open_incidents"
K_TOP = "top"
K_PRIORITY = "priority"
K_CURRENT = "current"
K_CONFLICTS = "conflicts"
K_TOTAL = "total"
K_GENERATED_AT = "generated_at"
K_COUNT = "count"
K_START = "start"
K_OPENING = "opening"
# Corpo do alerta do sino: genérico de propósito (o sino não é restrito ao owner da agenda).
ALERT_BODY = "Seu resumo da manhã está pronto no Cockpit."
K_DESCRIPTION = "description"

S_AGENDA = "agenda"
S_WEATHER = "weather"
S_UPTIME = "uptime"
S_RADAR = "radar"
S_TASKS = "tasks"
S_MEETINGS = "meetings"
S_AZURE = "azure_devops"
S_PROJECTS = "projects"
S_BUSINESS = "business"
SECTION_LABELS = {
    S_AGENDA: "Agenda",
    S_MEETINGS: "Reuniões e gravação",
    S_WEATHER: "Clima",
    S_AZURE: "Azure DevOps",
    S_BUSINESS: "Negócio",
    S_PROJECTS: "Projetos em andamento",
    S_UPTIME: "Uptime",
    S_RADAR: "Radar IA",
    S_TASKS: "Tarefas",
}
UNAVAILABLE_LINE = "_Indisponível no momento._"

OPENING_SYSTEM = (
    "Você é a Aurora, assistente pessoal. Escreva em português do Brasil um parágrafo de abertura "
    "da saudação ('Bom dia', 'Boa tarde' ou 'Boa noite') com no máximo 3 frases, tom direto e cordial, "
    "usando apenas os fatos fornecidos. "
    "Não invente dados, não use listas nem markdown."
)

SessionFactory = Callable[[], Any]
_lock = asyncio.Lock()


# ------------------------------------------------------------------ caminhos


def briefings_dir() -> Path:
    raw = os.getenv(DIR_ENV, "").strip() or DEFAULT_DIR
    path = Path(raw)
    return path if path.is_absolute() else PROJECT_ROOT / path


def worker_enabled() -> bool:
    return os.getenv(ENABLED_ENV, "true").strip().lower() not in {"0", "false", "no", "off"}


# ------------------------------------------------------------------ período


def period_for(moment: datetime) -> str:
    """Período pela hora local (America/Sao_Paulo): <12h manhã, 12h-18h tarde, >=18h noite."""
    hour = moment.astimezone(TZ).hour
    if hour < NOON:
        return MORNING
    return AFTERNOON if hour < EVENING else NIGHT


def scope_for(period: str) -> str:
    return SCOPE_TOMORROW if period == NIGHT else SCOPE_TODAY


def _paths(day: date, directory: Path | None = None, period: str = MORNING) -> tuple[Path, Path]:
    """`YYYY-MM-DD.json` na manhã (compatível com o formato antigo); `YYYY-MM-DD-<período>.json` nos demais."""
    root = directory or briefings_dir()
    stem = day.isoformat() if period == MORNING else f"{day.isoformat()}-{period}"
    return root / f"{stem}.json", root / f"{stem}.md"


def load(day: date, directory: Path | None = None, period: str = MORNING) -> dict[str, Any] | None:
    """Lê o resumo já gerado do dia/período; `None` se não existir ou estiver inválido."""
    json_path, _ = _paths(day, directory, period)
    try:
        data = json.loads(json_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _write_atomic(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, path)


def _persist(briefing: dict[str, Any], markdown: str, directory: Path | None) -> None:
    day = date.fromisoformat(briefing[K_DATE])
    json_path, md_path = _paths(day, directory, briefing.get("period", MORNING))
    _write_atomic(md_path, markdown)
    _write_atomic(json_path, json.dumps(briefing, ensure_ascii=False, indent=2))


# ------------------------------------------------------------------ fontes


def _day_view(day: date, now: datetime, *, remaining_only: bool) -> dict[str, Any] | None:
    """Visão do dia da agenda; à tarde só as reuniões que ainda não começaram."""
    snapshot = agenda_sync.load_snapshot_for_day(day)
    if snapshot is None:
        return None
    events = snapshot.events
    if remaining_only:
        events = [e for e in events if e[agenda_view.K_START] >= now.astimezone(agenda_view.LOCAL_TZ)]
    return agenda_view.build_day_view(events, day, now, snapshot.captured_at)


def _agenda_section(day: date, now: datetime, *, remaining_only: bool = False) -> dict[str, Any]:
    view = _day_view(day, now, remaining_only=remaining_only)
    if view is None:
        return {K_AVAILABLE: False}
    meetings = [e for e in view["events"] if not e["all_day"]]
    first = meetings[0] if meetings else None
    return {
        K_TOTAL: len(meetings),
        "busy_hours": view["busy_hours"],
        K_CONFLICTS: len(view[K_CONFLICTS]),
        "conflict_pairs": [[c["a_title"], c["b_title"]] for c in view[K_CONFLICTS]],
        K_FIRST: {K_TITLE: first[K_TITLE], "start": first["start"]} if first else None,
    }


def _meetings_input(day: date, now: datetime, *, remaining_only: bool) -> list[dict[str, Any]]:
    view = _day_view(day, now, remaining_only=remaining_only)
    if view is None:
        raise LookupError("agenda indisponível")
    return [e for e in view["events"] if not e["all_day"]]


async def _meetings_section(day: date, now: datetime, *, remaining_only: bool) -> dict[str, Any]:
    events = await asyncio.to_thread(_meetings_input, day, now, remaining_only=remaining_only)
    return await meetbot_coverage.section_for(day.isoformat(), events)


async def _azure_section(factory: SessionFactory, user_id: str | None) -> dict[str, Any]:
    async with factory() as session:
        row = await morning_settings.get_row(session, user_id) if user_id else None
        config = morning_settings.azure_config(row)
    return await azure_devops.section_for(config)


async def _business_section(factory: SessionFactory, user_id: str | None, now: datetime) -> dict[str, Any]:
    async with factory() as session:
        row = await morning_settings.get_row(session, user_id) if user_id else None
        configs = morning_settings.metrics_configs(row)
    return await metrics_sources.section_for(configs, user_id or "", now)


async def _projects_section(session: Any, day: date, user_id: str | None) -> dict[str, Any]:
    row = await morning_settings.get_row(session, user_id) if user_id else None
    return await morning_projects.top_projects(session, day, github=morning_settings.github_config(row))


async def _uptime_section(session: Any, now: datetime) -> dict[str, Any]:
    overview = await uptime_check.build_overview(session, now=now)
    incidents = [{K_NAME: i[K_NAME], K_STARTED_AT: i[K_STARTED_AT]} for i in overview[K_INCIDENTS]]
    return {"targets": len(overview["targets"]), K_INCIDENTS: incidents}


def _radar_section(day: date) -> dict[str, Any]:
    report = radar_ia.get_report(day.isoformat()) or radar_ia.latest_report()
    if report is None:
        return {K_AVAILABLE: False}
    top = [{K_TITLE: i.title, "why_it_matters": i.why_it_matters or i.summary} for i in report.items[:TOP_RADAR]]
    return {K_DATE: report.date, "is_today": report.date == day.isoformat(), "headline": report.headline, K_TOP: top}


async def _tasks_section(session: Any, day: date) -> dict[str, Any]:
    rows = (
        (await session.execute(select(Task).where(Task.status == "open").order_by(Task.end_date, Task.created_at)))
        .scalars()
        .all()
    )
    top = [
        {K_TITLE: t.title, K_PRIORITY: t.priority, "end_date": t.end_date.isoformat(), "project": t.project_name}
        for t in rows[:TOP_TASKS]
    ]
    return {"open": len(rows), "overdue": sum(1 for t in rows if t.end_date < day), K_TOP: top}


async def _safe(source: str, producer: Callable[[], Awaitable[dict[str, Any]]]) -> dict[str, Any]:
    """Isola uma fonte: falha vira `available: false`, sem derrubar o resumo."""
    try:
        data = await producer()
    except Exception as exc:  # noqa: BLE001 - uma fonte nunca derruba o resumo
        logger.warning("morning_briefing_source_failed", extra={"source": source, "error": type(exc).__name__})
        return {K_AVAILABLE: False}
    return {K_AVAILABLE: True, **data}


async def _with_session(factory: SessionFactory, func: Callable[[Any], Awaitable[dict[str, Any]]]) -> dict[str, Any]:
    async with factory() as session:
        return await func(session)


async def collect_sections(
    day: date,
    now: datetime,
    factory: SessionFactory,
    *,
    period: str = MORNING,
    user_id: str | None = None,
) -> dict[str, dict[str, Any]]:
    """Todas as fontes em paralelo, cada uma isolada por `_safe`. `day` é hoje; a noite olha para amanhã."""
    tomorrow = period == NIGHT
    target = day + timedelta(days=1) if tomorrow else day
    afternoon = period == AFTERNOON

    async def weather() -> dict[str, Any]:
        return await _with_session(
            factory, lambda s: morning_weather.build(s, now, target, today=not tomorrow, afternoon=afternoon)
        )

    async def uptime() -> dict[str, Any]:
        return await _with_session(factory, lambda s: _uptime_section(s, now))

    async def tasks() -> dict[str, Any]:
        return await _with_session(factory, lambda s: _tasks_section(s, day))

    async def projects() -> dict[str, Any]:
        return await _with_session(factory, lambda s: _projects_section(s, day, user_id))

    producers: dict[str, Callable[[], Awaitable[dict[str, Any]]]] = {
        S_AGENDA: lambda: asyncio.to_thread(_agenda_section, target, now, remaining_only=afternoon),
        S_MEETINGS: lambda: _meetings_section(target, now, remaining_only=afternoon),
        S_WEATHER: weather,
        S_AZURE: lambda: _azure_section(factory, user_id),
        S_BUSINESS: lambda: _business_section(factory, user_id, now),
        S_PROJECTS: projects,
        S_UPTIME: uptime,
        S_RADAR: lambda: asyncio.to_thread(_radar_section, day),
        S_TASKS: tasks,
    }
    results = await asyncio.gather(*(_safe(name, producer) for name, producer in producers.items()))
    return dict(zip(producers, results, strict=True))


# ------------------------------------------------------------------ texto


def _plural(count: int, singular: str, plural: str) -> str:
    return f"{count} {singular if count == 1 else plural}"


def counts(sections: dict[str, dict[str, Any]]) -> tuple[int, int]:
    """(reuniões, alertas) — alertas = avisos do clima ativos + incidentes de uptime abertos."""
    meetings = sections[S_AGENDA].get(K_TOTAL, 0)
    alerts = len(sections[S_WEATHER].get(K_ALERTS, [])) + len(sections[S_UPTIME].get(K_INCIDENTS, []))
    return meetings, alerts


def alert_title(sections: dict[str, dict[str, Any]], greeting: str = "Bom dia") -> str:
    meetings, alerts = counts(sections)
    return f"{greeting} — {_plural(meetings, 'reunião', 'reuniões')}, {_plural(alerts, 'alerta', 'alertas')}"


def _plain_num(value: float) -> str:
    return str(value).replace(".", ",")


def _num_brl(value: float) -> str:
    return morning_speech.format_brl(value).removeprefix("R$ ")


def _hhmm(iso: str) -> str:
    match = re.search(r"T(\d{2}:\d{2})", iso)
    return match.group(1) if match else iso


def _num(value: float) -> str:
    return f"{value:.1f}".replace(".", ",")


def _agenda_sentence(agenda: dict[str, Any], when: str = "hoje") -> str:
    if not agenda[K_AVAILABLE]:
        return "A agenda não está disponível."
    total = agenda[K_TOTAL]
    if total == 0:
        return f"Sem reuniões na agenda de {when}."
    sentence = (
        f"{when.capitalize()} são {_plural(total, 'reunião', 'reuniões')} ({_num(agenda['busy_hours'])} h ocupadas)"
    )
    first = agenda[K_FIRST]
    if first:
        sentence += f", a primeira às {_hhmm(first['start'])}"
    if agenda[K_CONFLICTS]:
        sentence += f", com {_plural(agenda[K_CONFLICTS], 'conflito', 'conflitos')}"
    return sentence + "."


def _attention_sentence(sections: dict[str, dict[str, Any]]) -> str | None:
    parts = []
    weather_alerts = sections[S_WEATHER].get(K_ALERTS, [])
    incidents = sections[S_UPTIME].get(K_INCIDENTS, [])
    if weather_alerts:
        parts.append(_plural(len(weather_alerts), "alerta de clima", "alertas de clima"))
    if incidents:
        parts.append(_plural(len(incidents), "incidente aberto", "incidentes abertos"))
    return f"Atenção: {' e '.join(parts)}." if parts else None


def deterministic_opening(sections: dict[str, dict[str, Any]], greeting: str = "Bom dia", when: str = "hoje") -> str:
    parts = [f"{greeting}.", _agenda_sentence(sections[S_AGENDA], when)]
    attention = _attention_sentence(sections)
    if attention:
        parts.append(attention)
    tasks = sections[S_TASKS]
    if tasks[K_AVAILABLE]:
        parts.append(f"{_plural(tasks['open'], 'tarefa aberta', 'tarefas abertas')}.")
    return " ".join(parts)


def _facts_for_llm(sections: dict[str, dict[str, Any]]) -> str:
    """Só números e rótulos genéricos: títulos de reuniões não saem da máquina."""
    meetings, alerts = counts(sections)
    weather = sections[S_WEATHER].get(K_CURRENT) or sections[S_WEATHER].get("today") or {}
    return (
        f"reuniões hoje: {meetings}; horas ocupadas: {sections[S_AGENDA].get('busy_hours', 0)}; "
        f"conflitos: {sections[S_AGENDA].get(K_CONFLICTS, 0)}; alertas e incidentes: {alerts}; "
        f"clima: {weather.get(K_DESCRIPTION, 'sem dados')}; "
        f"tarefas abertas: {sections[S_TASKS].get('open', 0)}."
    )


async def _llm_opening(sections: dict[str, dict[str, Any]]) -> str | None:
    """Parágrafo do Claude (papel fast). `None` sem chave, sem resposta ou em qualquer falha."""
    try:
        if not await llm.anthropic_key_configured():
            return None
        result = await asyncio.wait_for(
            llm.converse(
                system=OPENING_SYSTEM,
                user=_facts_for_llm(sections),
                role="fast",
                max_tokens=LLM_MAX_TOKENS,
                timeout=LLM_TIMEOUT_S,
            ),
            timeout=LLM_TIMEOUT_S + 2,
        )
    except Exception as exc:  # noqa: BLE001 - LLM é opcional; cai no texto determinístico
        logger.info("morning_briefing_llm_skipped", extra={"error": type(exc).__name__})
        return None
    text = (result.text or "").strip()
    return text[:OPENING_MAX_CHARS] or None


# ------------------------------------------------------------------ markdown


def _md_agenda(s: dict[str, Any]) -> list[str]:
    lines = [f"- Reuniões: {s[K_TOTAL]} · Horas ocupadas: {_num(s['busy_hours'])} h · Conflitos: {s[K_CONFLICTS]}"]
    first = s[K_FIRST]
    if first:
        lines.append(f"- Primeira reunião: {_hhmm(first['start'])} — {first[K_TITLE]}")
    lines.extend(f"- Conflito: {a} × {b}" for a, b in s["conflict_pairs"])
    return lines


def _md_weather(s: dict[str, Any]) -> list[str]:
    lines = []
    current, today = s[K_CURRENT], s["today"]
    if current:
        lines.append(f"- {s['location']}: {current[K_DESCRIPTION]}, {_num(current['temperature_c'])} °C")
    if today:
        label = "Hoje" if current else "Amanhã"
        lines.append(f"- {label}: {_num(today['t_min'])}–{_num(today['t_max'])} °C, {today[K_DESCRIPTION]}")
    rain = s.get("rain") or {}
    if rain.get("periods"):
        lines.append(f"- Chuva: {', '.join(rain['periods'])} (até {rain['prob_max']}%)")
    lines.extend(f"- Alerta ({a['level']}): {a['event']}" for a in s[K_ALERTS])
    return lines or ["- Sem alertas ativos."]


def _md_meetings(s: dict[str, Any]) -> list[str]:
    lines = [f"- Reuniões: {s.get(K_TOTAL, 0)}"]
    if not s[K_AVAILABLE]:
        return lines + [f"- Meetbot indisponível: {s.get('reason', 'sem detalhe')}"]
    lines.append(f"- Gravando: {s['recording_count']}")
    lines.extend(f"- Sem gravação: {_hhmm(m[K_START])} — {m[K_TITLE]}" for m in s["missing_recording"])
    return lines


def _md_azure(s: dict[str, Any]) -> list[str]:
    if not s["configured"]:
        return ["- Azure DevOps não configurado."]
    if s.get("error"):
        return [f"- Erro: {s['error']}"]
    lines = [f"- Atividades na sprint: {s[K_COUNT]}"]
    lines.extend(f"- #{i['id']} {i[K_TITLE]} ({i['state']}, {i['project']})" for i in s["items"])
    return lines


def _md_business_source(source: dict[str, Any]) -> list[str]:
    if source["error"]:
        return [f"- {source[K_NAME]}: {source['error']}"]
    stale = " (dado desatualizado)" if source["stale"] else ""
    lines = [f"- {source[K_NAME]}{stale}:"]
    for m in source["metrics"]:
        shown = f"R$ {_num_brl(m['value'])}" if m["unit"] == "BRL" else _plain_num(m["value"])
        delta = f" ({m['delta_pct']:+.1f}%)".replace(".", ",") if m["delta_pct"] is not None else ""
        lines.append(f"  - {m['label']}: {shown}{delta}")
    lines.extend(f"  - Aviso: {w}" for w in source["warnings"])
    return lines


def _md_business(s: dict[str, Any]) -> list[str]:
    if s.get("reason") == metrics_sources.REASON_NOT_CONFIGURED:
        return ["- Nenhuma fonte de métricas configurada."]
    lines = [line for source in s["sources"] for line in _md_business_source(source)]
    return lines or ["- Sem métricas."]


def _md_projects(s: dict[str, Any]) -> list[str]:
    lines = []
    for project in s[K_TOP]:
        since = project["last_activity"] or "sem commits"
        lines.append(f"- {project[K_NAME]} (última atividade: {since}) — {project['suggestion']}")
        lines.extend(
            f"  - Atenção: {alert['kind']} '{alert['workflow']}' falhou nas {alert['failures']} últimas execuções"
            for alert in project.get("ci_alerts") or []
        )
    return lines or ["- Nenhum projeto em andamento."]


def _md_uptime(s: dict[str, Any]) -> list[str]:
    if not s[K_INCIDENTS]:
        return [f"- Nenhum incidente aberto ({s['targets']} serviços monitorados)."]
    return [f"- Incidente aberto: {i[K_NAME]} (desde {i[K_STARTED_AT]})" for i in s[K_INCIDENTS]]


def _md_radar(s: dict[str, Any]) -> list[str]:
    lines = [] if s["is_today"] else [f"- _Último relatório disponível: {s[K_DATE]}_"]
    lines.extend(f"{n}. {item[K_TITLE]}" for n, item in enumerate(s[K_TOP], start=1))
    return lines or ["- Sem itens."]


def _md_tasks(s: dict[str, Any]) -> list[str]:
    lines = [f"- Abertas: {s['open']} · Atrasadas: {s['overdue']}"]
    lines.extend(f"- {t[K_TITLE]} (prazo {t['end_date']}, {t[K_PRIORITY]})" for t in s[K_TOP])
    return lines


_MD_RENDERERS: dict[str, Callable[[dict[str, Any]], list[str]]] = {
    S_AGENDA: _md_agenda,
    S_MEETINGS: _md_meetings,
    S_WEATHER: _md_weather,
    S_AZURE: _md_azure,
    S_BUSINESS: _md_business,
    S_PROJECTS: _md_projects,
    S_UPTIME: _md_uptime,
    S_RADAR: _md_radar,
    S_TASKS: _md_tasks,
}


def render_markdown(briefing: dict[str, Any]) -> str:
    lines = [f"# {briefing[K_TITLE]}", "", f"_{briefing[K_DATE]} · gerado às {_hhmm(briefing['generated_at'])}_", ""]
    lines += [briefing[K_OPENING], ""]
    if briefing.get("speech"):
        lines += [f"> {briefing['speech']}", ""]
    for key, label in SECTION_LABELS.items():
        section = briefing["sections"][key]
        lines += [f"## {label}", ""]
        renderable = section[K_AVAILABLE] or (key == S_MEETINGS and "meetings" in section)
        lines += _MD_RENDERERS[key](section) if renderable else [UNAVAILABLE_LINE]
        lines.append("")
    return "\n".join(lines)


# ------------------------------------------------------------------ geração


async def _owner_context(factory: SessionFactory) -> tuple[str | None, str | None]:
    """(id, primeiro nome) do dono da agenda: o usuário a quem o Bom dia se dirige."""
    async with factory() as session:
        user_id = await agenda_sync.owner_user_id(session)
        identity = await morning_settings.owner_identity(session, user_id)
    return user_id, identity["first_name"]


async def build(
    now: datetime | None = None, *, session_factory: SessionFactory | None = None, period: str | None = None
) -> dict[str, Any]:
    """Monta o resumo em memória (sem gravar nem emitir alerta). `period` padrão vem da hora local."""
    moment = (now or datetime.now(timezone.utc)).astimezone(TZ)
    day = moment.date()
    chosen = period if period in PERIODS else period_for(moment)
    factory = session_factory or db_module.SessionLocal
    try:
        user_id, name = await _owner_context(factory)
    except Exception as exc:  # noqa: BLE001 - sem usuário o resumo sai sem o nome
        logger.warning("morning_briefing_owner_failed", extra={"error": type(exc).__name__})
        user_id, name = None, None
    sections = await collect_sections(day, moment, factory, period=chosen, user_id=user_id)
    greeting = morning_speech.greeting_for_hour(moment.hour)
    scope = scope_for(chosen)
    tomorrow = scope == SCOPE_TOMORROW
    target = day + timedelta(days=1) if tomorrow else day
    opening = await _llm_opening(sections)
    meetings, alerts = counts(sections)
    when = "amanhã" if tomorrow else "hoje"
    return {
        K_DATE: day.isoformat(),
        "period": chosen,
        "scope": scope,
        "target_date": target.isoformat(),
        "greeting": greeting,
        K_GENERATED_AT: moment.isoformat(timespec="seconds"),
        K_TITLE: alert_title(sections, greeting),
        "meetings": meetings,
        K_ALERTS: alerts,
        K_OPENING: opening or deterministic_opening(sections, greeting, when),
        "opening_source": "llm" if opening else "deterministic",
        "speech": morning_speech.build_speech(
            greeting=greeting, name=name, sections=sections, tomorrow=tomorrow, afternoon=chosen == AFTERNOON
        ),
        "unavailable": [key for key, value in sections.items() if not value[K_AVAILABLE]],
        "sections": sections,
    }


def is_stale(briefing: dict[str, Any], now: datetime) -> bool:
    """`True` se o resumo foi gerado há mais de 30 min (ou a data de geração é ilegível)."""
    try:
        generated = datetime.fromisoformat(briefing[K_GENERATED_AT])
    except (KeyError, ValueError, TypeError):
        return True
    return now.astimezone(TZ) - generated.astimezone(TZ) > STALE_AFTER


async def generate(
    now: datetime | None = None,
    *,
    force: bool = False,
    refresh: bool = False,
    period: str | None = None,
    session_factory: SessionFactory | None = None,
    directory: Path | None = None,
) -> dict[str, Any]:
    """Gera (ou devolve) o resumo do dia e período.

    Sem `force`/`refresh`, o que já existe é devolvido sem refazer nem reemitir alerta. `refresh` refaz só se o
    existente tem mais de 30 min (sem novo alerta); `force` refaz sempre e reemite o alerta.
    """
    moment = (now or datetime.now(timezone.utc)).astimezone(TZ)
    chosen = period if period in PERIODS else period_for(moment)
    async with _lock:
        existing = None if force else load(moment.date(), directory, chosen)
        if existing is not None and not (refresh and is_stale(existing, moment)):
            return existing
        briefing = await build(moment, session_factory=session_factory, period=chosen)
        await asyncio.to_thread(_persist, briefing, render_markdown(briefing), directory)
        if force or existing is None:
            aurora_alerts.emit("info", briefing[K_TITLE], ALERT_BODY)
        return briefing


# ------------------------------------------------------------------ worker


def next_run_after(now: datetime, run_at: time = RUN_AT, weekdays: frozenset[int] | set[int] = WEEKDAYS) -> datetime:
    """Próximo disparo (padrão 07:10 de São Paulo em dia útil), estritamente depois de `now`."""
    allowed = weekdays or WEEKDAYS
    local = now.astimezone(TZ)
    candidate = datetime.combine(local.date(), run_at, tzinfo=TZ)
    if candidate <= local:
        candidate += timedelta(days=1)
    while candidate.weekday() not in allowed:
        candidate += timedelta(days=1)
    return candidate


async def load_schedule(factory: SessionFactory | None = None) -> morning_settings.Schedule:
    """Agenda do worker: configurações do dono (banco), com fallback no ambiente em qualquer falha."""
    try:
        async with (factory or db_module.SessionLocal)() as session:
            user_id = await agenda_sync.owner_user_id(session)
            row = await morning_settings.get_row(session, user_id) if user_id else None
        return morning_settings.schedule_of(row)
    except Exception as exc:  # noqa: BLE001 - banco indisponível não pode parar o worker
        logger.warning("morning_schedule_failed", extra={"error": type(exc).__name__})
        return morning_settings.env_schedule()


class MorningBriefingDispatcher:
    """Worker diário: gera o Bom dia no horário e nos dias configurados (padrão 07:10, seg-sex, America/Sao_Paulo)."""

    def __init__(self) -> None:
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()

    async def start(self) -> None:
        if not worker_enabled():
            return
        if self._task and not self._task.done():
            return
        self._stop.clear()
        self._task = asyncio.create_task(self._run(), name="morning-briefing-dispatcher")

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
            schedule = await load_schedule()
            now = datetime.now(timezone.utc)
            target = next_run_after(now, schedule.run_at, schedule.weekdays) if schedule.enabled else None
            delay = POLL_SECONDS if target is None else min(POLL_SECONDS, max(1.0, (target - now).total_seconds()))
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._stop.wait(), timeout=delay)
            if self._stop.is_set():
                break
            if target is None or datetime.now(timezone.utc) < target - timedelta(seconds=1):
                continue
            try:
                await generate()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.exception("morning_briefing_failed")


dispatcher = MorningBriefingDispatcher()
