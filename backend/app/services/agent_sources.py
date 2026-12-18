"""Fontes de dados reais das ferramentas dos especialistas (somente leitura, sem LLM).

Cada fetcher tem a assinatura `(session, ctx) -> str` de `agent_tools.Fetcher` e devolve texto pronto
para o prompt, ou string vazia quando não há dado. Falhas sobem como exceção: `build_tool_context`
isola e registra cada fetcher, então aqui não há `except` genérico que esconda erro.

Nenhuma fonte depende de docker ou de binário externo: o backend roda em container sem eles.
Texto de origem externa (Radar IA, Instagram) é envolvido por `injection_guard.wrap_untrusted`.
"""

from __future__ import annotations

import asyncio
import importlib.metadata
import json
import re
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import PROJECT_ROOT
from app.models import (
    AutomationExecution,
    InstagramAnalysisRun,
    OrcaRun,
    PerformanceMetric,
    Project,
    Task,
    UserToolShortcut,
)
from app.services import agenda_digest, agenda_view, email_reader, injection_guard, radar_ia, signals, uptime_check

WINDOW_HOURS = 24
MAX_ROWS = 500
TOP_N = 8
TEXT_MAX = 140
EMAIL_ROWS = 6
CAREER_WINDOW_DAYS = 7
REVIEW_WINDOW_DAYS = 14
CAREER_ROWS = 8
NO_PROJECT = "sem projeto"
NO_DATA = "Sem dados: "
REVIEW_KINDS = {"pr_review": "review de PR", "task_atribuida": "item atribuído"}
PRIORITY_RANK = {"high": 0, "medium": 1, "low": 2}
APP_DISTRIBUTION = "jarvis-backend"
# Pacotes sensíveis à segurança, usados quando a distribuição do app não está instalada (ex.: dev local).
SECURITY_PACKAGES = (
    "fastapi",
    "starlette",
    "uvicorn",
    "sqlalchemy",
    "pydantic",
    "cryptography",
    "pyjwt",
    "httpx",
    "alembic",
    "asyncpg",
)
_REQ_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*")


def _short(value: Any, limit: int = TEXT_MAX) -> str:
    return " ".join(str(value or "").split())[:limit]


def _since(hours: int = WINDOW_HOURS) -> datetime:
    return datetime.now(timezone.utc) - timedelta(hours=hours)


# ---------------------------------------------------------------- tarefas e agenda


def _deadline_tag(end: date, today: date) -> str:
    days = (end - today).days
    if days < 0:
        return f"ATRASADA há {-days} dia(s)"
    if days == 0:
        return "vence hoje"
    return f"vence em {days} dia(s)"


async def fetch_deadline_tasks(session: AsyncSession, _ctx) -> str:
    """Tarefas abertas ordenadas por prazo, com atraso explícito."""
    today = datetime.now(agenda_view.LOCAL_TZ).date()
    result = await session.execute(
        select(Task).where(Task.status == "open").order_by(Task.end_date, Task.title).limit(TOP_N + 4)
    )
    tasks = result.scalars().all()
    if not tasks:
        return ""
    lines = [
        f"- [{t.priority}] {_short(t.title, 100)} ({t.project_name or 'sem projeto'}) — "
        f"prazo {t.end_date:%d/%m}, {_deadline_tag(t.end_date, today)}"
        for t in tasks
    ]
    return "## Tarefas abertas por prazo\n" + "\n".join(lines)


async def fetch_agenda(_session: AsyncSession, ctx) -> str:
    """Agenda interna detalhada (conflitos e janelas livres). Só existe se o contexto já passou pelo filtro de dono."""
    if not getattr(ctx, "agenda", ""):
        return ""
    text = await asyncio.to_thread(agenda_digest.digest_text, 2, datetime.now(timezone.utc), detailed=True)
    return "## Agenda interna (hoje e amanhã)\n" + text


async def fetch_emails(session: AsyncSession, ctx) -> str:
    """Caixa de entrada (Gmail/Outlook, só leitura): ação pendente e não lidos, em delimitadores de dado não confiável.

    Só assunto, remetente e trecho curto; sem conta conectada, diz isso em uma linha. O usuário vem de `ctx.user_id`.
    """
    user_id = getattr(ctx, "user_id", "") or None
    summary = await email_reader.inbox_summary(session, user_id, limit=EMAIL_ROWS)
    if not summary["conectado"]:
        return f"## E-mails (somente leitura)\n{summary['dica']}" if user_id else ""
    accounts = "; ".join(
        f"{item['provedor']} ({item['status']}{', ' + item['aviso'] if item['aviso'] else ''})"
        for item in summary["contas"]
    )
    lines = [f"Contas: {accounts}."]
    messages = summary["mensagens"]
    if not messages:
        lines.append("Nenhum e-mail não lido ou pendente de ação nos últimos 7 dias.")
    for item in messages:
        mark = "AÇÃO" if item["balde"] == email_reader.BUCKET_ACTION else "não lido"
        lines.append(f"- [{mark}] {item['remetente']} — {item['assunto']}: {item['trecho']}")
    return "## E-mails (somente leitura)\n" + injection_guard.wrap_untrusted("emails", "\n".join(lines))


# ---------------------------------------------------------------- carreira e entregas


def _days_ago(days: int) -> datetime:
    return datetime.now(timezone.utc) - timedelta(days=days)


async def fetch_weekly_deliveries(session: AsyncSession, _ctx) -> str:
    """Entregas dos últimos 7 dias: tarefas concluídas e execuções do Orca concluídas (com PR, se houver)."""
    since = _days_ago(CAREER_WINDOW_DAYS)
    tasks = (
        (
            await session.execute(
                select(Task)
                .where(Task.status == "done", Task.updated_at >= since)
                .order_by(Task.updated_at.desc())
                .limit(CAREER_ROWS)
            )
        )
        .scalars()
        .all()
    )
    runs = (
        (
            await session.execute(
                select(OrcaRun)
                .where(OrcaRun.state == "done", OrcaRun.finished_at >= since)
                .order_by(OrcaRun.finished_at.desc())
                .limit(CAREER_ROWS)
            )
        )
        .scalars()
        .all()
    )
    names = {pid: name for pid, name in (await session.execute(select(Project.id, Project.name))).all()}
    lines = [
        f"- tarefa concluída: {_short(t.title, 100)} ({t.project_name or NO_PROJECT}) em {t.updated_at:%d/%m}"
        for t in tasks
    ]
    lines.extend(
        f"- execução concluída: {names.get(r.project_id or '', NO_PROJECT)}, branch {_short(r.branch, 60)}"
        + (f", PR {r.pr_url}" if r.pr_url else "")
        for r in runs
    )
    header = f"## Entregas da semana ({CAREER_WINDOW_DAYS} dias)\n"
    if not lines:
        return header + NO_DATA + "nenhuma tarefa concluída nem execução do Orca concluída no período."
    return header + "\n".join(lines)


async def fetch_review_pending(_session: AsyncSession, _ctx) -> str:
    """Pendências de review e itens atribuídos, vindos dos sinais externos (`storage/signals`, Azure/GitHub)."""
    read = await asyncio.to_thread(signals.read_signals, None, _days_ago(REVIEW_WINDOW_DAYS))
    chosen: dict[str, signals.Signal] = {}
    for signal in read.signals:
        if signal.kind in REVIEW_KINDS and signal.dedupe_key not in chosen:
            chosen[signal.dedupe_key] = signal
    header = f"## Pendências de review e atribuições ({REVIEW_WINDOW_DAYS} dias)\n"
    if not chosen:
        return header + NO_DATA + "nenhum sinal de review ou atribuição recebido (depende dos produtores Azure/GitHub)."
    lines = [
        f"- [{REVIEW_KINDS[s.kind]}] {_short(s.title, 100)} ({_short(s.source, 30)}, {s.at:%d/%m})"
        for s in list(chosen.values())[:CAREER_ROWS]
    ]
    return header + injection_guard.wrap_untrusted("sinais", "\n".join(lines))


def _milestone_line(project: Project, open_tasks: dict[str, tuple[int, date]]) -> str:
    count, next_due = open_tasks.get(project.id, (0, None))
    tasks = f"{count} tarefa(s) aberta(s), próximo prazo {next_due:%d/%m}" if count else "sem tarefas abertas"
    action = _short(project.next_action, 120) or "não definida"
    return f"- {_short(project.name, 60)} [{project.priority}]: próxima ação: {action}; {tasks}"


async def fetch_project_milestones(session: AsyncSession, _ctx) -> str:
    """Marcos dos projetos ativos: próxima ação cadastrada e prazos das tarefas abertas."""
    projects = (await session.execute(select(Project).where(Project.status == "active"))).scalars().all()
    header = "## Marcos dos projetos ativos\n"
    if not projects:
        return header + NO_DATA + "nenhum projeto ativo cadastrado."
    ranked = sorted(projects, key=lambda p: (PRIORITY_RANK.get(p.priority, len(PRIORITY_RANK)), p.name))
    grouped = await session.execute(
        select(Task.project_id, func.count(), func.min(Task.end_date))
        .where(Task.status == "open", Task.project_id.is_not(None))
        .group_by(Task.project_id)
    )
    open_tasks = {pid: (count, due) for pid, count, due in grouped.all()}
    return header + "\n".join(_milestone_line(p, open_tasks) for p in ranked[:CAREER_ROWS])


# ---------------------------------------------------------------- pesquisa e social


async def fetch_radar_ia(_session: AsyncSession, _ctx) -> str:
    """Relatório mais recente do Radar IA (o mesmo que a ferramenta `radar_ia` da Aurora lê)."""
    report = await asyncio.to_thread(radar_ia.latest_report)
    if report is None:
        return ""
    lines = [f"Manchete: {_short(report.headline)}"]
    for item in report.items[:5]:
        tags = "/".join(tag for tag in (item.impact, item.category) if tag) or "geral"
        lines.append(f"- [{tags}] {_short(item.title, 100)}: {_short(item.summary)}")
    lines.extend(f"Observar: {_short(entry, 100)}" for entry in report.watchlist[:3])
    if report.content_angle:
        lines.append(f"Ângulo de conteúdo: {_short(report.content_angle)}")
    return f"## Radar IA ({report.date})\n" + injection_guard.wrap_untrusted("radar_ia", "\n".join(lines))


def _themes_line(report: dict[str, Any]) -> list[str]:
    themes = (report.get("themes") or {}).get("all") or []
    ranked = sorted(themes, key=lambda item: item.get("median_score") or 0, reverse=True)[:3]
    return [
        f"- tema {_short(item.get('theme'), 60)}: mediana {item.get('median_score')}x em {item.get('posts')} post(s)"
        for item in ranked
    ]


def _ideas_lines(report: dict[str, Any]) -> list[str]:
    return [
        f"- ideia {item.get('priority')}: {_short(item.get('theme'), 60)} em {item.get('format')} — "
        f"{_short(item.get('why'), 100)}"
        for item in (report.get("ideas") or [])[:3]
    ]


def _outlier_lines(report: dict[str, Any]) -> list[str]:
    return [
        f"- destaque @{_short(item.get('handle'), 40)} ({item.get('format')}): score {item.get('score')} — "
        f'gancho "{_short(item.get("hook"), 80)}"'
        for item in (report.get("top_outliers") or [])[:3]
    ]


async def fetch_instagram_analysis(session: AsyncSession, _ctx) -> str:
    """Última análise de pesquisa de Instagram já calculada por `instagram_analytics` (sem recalcular)."""
    run = (
        await session.execute(select(InstagramAnalysisRun).order_by(InstagramAnalysisRun.created_at.desc()).limit(1))
    ).scalar_one_or_none()
    if run is None or not isinstance(run.report_json, dict):
        return ""
    report = run.report_json
    meta = report.get("meta") or {}
    lines = [
        f"{meta.get('selected_posts', run.post_count)} post(s) analisados "
        f"({meta.get('mature_posts', run.mature_post_count)} maduros)."
    ]
    lines.extend(_outlier_lines(report))
    lines.extend(_themes_line(report))
    lines.extend(_ideas_lines(report))
    alerts = [str(item.get("type")) for item in (report.get("alerts") or []) if isinstance(item, dict)]
    if alerts:
        lines.append("Alertas da análise: " + ", ".join(alerts[:5]))
    header = f"## Análise de Instagram ({run.created_at:%d/%m/%Y})\n"
    return header + injection_guard.wrap_untrusted("instagram", "\n".join(lines))


# ---------------------------------------------------------------- automações


async def fetch_tool_shortcuts(session: AsyncSession, _ctx) -> str:
    """Atalhos de ferramenta já cadastrados (nome, tipo e risco; o destino não é exposto)."""
    rows = (await session.execute(select(UserToolShortcut).order_by(UserToolShortcut.name).limit(15))).scalars().all()
    if not rows:
        return ""
    lines = [f"- {_short(row.name, 60)} (tipo={row.kind}, risco={row.risk})" for row in rows]
    return "## Atalhos de ferramentas já cadastrados\n" + "\n".join(lines)


async def fetch_automation_runs(session: AsyncSession, _ctx) -> str:
    """Resumo das execuções de automação dos últimos 7 dias, por ferramenta e status."""
    since = _since(24 * 7)
    grouped = await session.execute(
        select(AutomationExecution.tool_id, AutomationExecution.status, func.count())
        .where(AutomationExecution.started_at >= since)
        .group_by(AutomationExecution.tool_id, AutomationExecution.status)
    )
    per_tool: dict[str, Counter] = defaultdict(Counter)
    for tool_id, status, count in grouped.all():
        per_tool[tool_id][status] += count
    if not per_tool:
        return ""
    lines = [
        f"- {tool_id}: " + ", ".join(f"{status}={count}" for status, count in sorted(counts.items()))
        for tool_id, counts in sorted(per_tool.items(), key=lambda item: -sum(item[1].values()))[:TOP_N]
    ]
    return "## Execuções de automação (7 dias)\n" + "\n".join(lines)


# ---------------------------------------------------------------- infraestrutura


def _service_line(target: dict[str, Any]) -> str:
    parts = [f"- {target['name']} [{target['criticality']}]: {target['status']}"]
    if target.get("last_latency_ms") is not None:
        parts.append(f"latência {target['last_latency_ms']} ms")
    if target.get("uptime_24h") is not None:
        parts.append(f"uptime 24h {target['uptime_24h']}%")
    if target.get("p95_ms") is not None:
        parts.append(f"p95 {target['p95_ms']} ms")
    if target.get("tls_days_left") is not None:
        parts.append(f"TLS expira em {target['tls_days_left']} dia(s)")
    if target.get("last_error"):
        parts.append(f"erro: {_short(target['last_error'], 80)}")
    if target.get("incident_open"):
        parts.append("INCIDENTE ABERTO")
    return ", ".join(parts)


async def fetch_service_health(session: AsyncSession, _ctx) -> str:
    """Disponibilidade dos alvos de `config/monitors.yaml`, lida de `uptime_checks` (sem docker)."""
    overview = await uptime_check.build_overview(session)
    targets = overview["targets"]
    if not targets:
        return "## Saúde dos serviços\nNenhum alvo de monitoramento configurado (config/monitors.yaml)."
    lines = [_service_line(target) for target in targets]
    return "## Saúde dos serviços monitorados\n" + "\n".join(lines)


async def _recent_metrics(session: AsyncSession, *, failures_only: bool) -> list[PerformanceMetric]:
    stmt = select(PerformanceMetric).where(PerformanceMetric.created_at >= _since())
    if failures_only:
        stmt = stmt.where(PerformanceMetric.status != "ok")
    rows = await session.execute(stmt.order_by(PerformanceMetric.created_at.desc()).limit(MAX_ROWS))
    return list(rows.scalars().all())


def _metric_key(row: PerformanceMetric) -> str:
    operation = f"/{row.operation}" if row.operation else ""
    return f"{row.metric_type}:{row.name}{operation}"


async def fetch_failure_triage(session: AsyncSession, _ctx) -> str:
    """Falhas de LLM/ferramentas das últimas 24h, agrupadas, de `performance_metrics`."""
    rows = await _recent_metrics(session, failures_only=True)
    if not rows:
        return f"## Falhas recentes ({WINDOW_HOURS}h)\nNenhuma falha de LLM ou ferramenta registrada no período."
    counts = Counter(_metric_key(row) for row in rows)
    kinds: dict[str, str] = {}
    for row in rows:
        kind = (row.metadata_json or {}).get("error_kind")
        if kind:
            kinds.setdefault(_metric_key(row), str(kind))
    lines = [
        f"- {key}: {count} falha(s)" + (f", último tipo de erro {kinds[key]}" if key in kinds else "")
        for key, count in counts.most_common(TOP_N)
    ]
    return f"## Falhas recentes ({WINDOW_HOURS}h, performance_metrics)\n" + "\n".join(lines)


def _p95(values: list[int]) -> int:
    ordered = sorted(values)
    return ordered[max(0, -(-len(ordered) * 95 // 100) - 1)]


async def fetch_latency_trace(session: AsyncSession, _ctx) -> str:
    """Operações mais lentas das últimas 24h (p95/máximo), de `performance_metrics`."""
    rows = await _recent_metrics(session, failures_only=False)
    if not rows:
        return ""
    durations: dict[str, list[int]] = defaultdict(list)
    for row in rows:
        durations[_metric_key(row)].append(row.duration_ms)
    ranked = sorted(durations.items(), key=lambda item: -_p95(item[1]))[:TOP_N]
    lines = [f"- {key}: p95 {_p95(values)} ms, máx {max(values)} ms, n={len(values)}" for key, values in ranked]
    return f"## Latência por operação ({WINDOW_HOURS}h, performance_metrics)\n" + "\n".join(lines)


# ---------------------------------------------------------------- dependências


def _requirement_name(requirement: str) -> str | None:
    """Nome do pacote de uma linha `Requires-Dist`, ignorando dependências opcionais (extras)."""
    if "extra ==" in requirement:
        return None
    match = _REQ_NAME.match(requirement)
    return match.group(0).lower() if match else None


def _installed_requirements() -> list[tuple[str, str]]:
    """(pacote, versão) das dependências diretas do app; cai para uma lista de pacotes sensíveis."""
    try:
        declared = importlib.metadata.requires(APP_DISTRIBUTION) or []
        names = sorted({name for req in declared if (name := _requirement_name(req))})
    except importlib.metadata.PackageNotFoundError:
        names = list(SECURITY_PACKAGES)
    found: list[tuple[str, str]] = []
    for name in names:
        try:
            found.append((name, importlib.metadata.version(name)))
        except importlib.metadata.PackageNotFoundError:
            continue
    return found


def _frontend_dependencies() -> list[str]:
    path = PROJECT_ROOT / "frontend" / "package.json"
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 1_000_000:
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    deps = data.get("dependencies") if isinstance(data, dict) else None
    if not isinstance(deps, dict):
        return []
    return [f"{name}@{version}" for name, version in sorted(deps.items())]


def _dependency_inventory() -> str:
    python_deps = _installed_requirements()
    web_deps = _frontend_dependencies()
    if not python_deps and not web_deps:
        return ""
    lines = []
    if python_deps:
        lines.append("Python instalado: " + ", ".join(f"{name}=={version}" for name, version in python_deps[:40]))
    if web_deps:
        lines.append("Frontend (package.json): " + ", ".join(web_deps[:25]))
    lines.append("Sem consulta a base de CVE: cruze as versões com avisos conhecidos antes de afirmar vulnerabilidade.")
    return "## Inventário de dependências\n" + "\n".join(lines)


async def fetch_dependency_inventory(_session: AsyncSession, _ctx) -> str:
    return await asyncio.to_thread(_dependency_inventory)
