"""Domain-specific tools per agent.

Each agent gets a list of DomainTools with:
- keywords: used by chief_agent for capability-based routing
- fetch: async callable that returns live context text (optional)

Usage:
    ctx_text = await build_tool_context("alicerce", session, day_ctx)
    # inject ctx_text into run_agent(..., tool_context=ctx_text)
"""

from __future__ import annotations

import asyncio
import logging
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Awaitable, Callable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import PROJECT_ROOT
from app.models import AgentMemory, Task
from app.services import agent_manifests, agent_sources

logger = logging.getLogger(__name__)

# Async fetcher type: (session, ctx) -> str
Fetcher = Callable[..., Awaitable[str]]


@dataclass
class DomainTool:
    id: str
    domain: str
    description: str
    keywords: list[str] = field(default_factory=list)
    fetch: Fetcher | None = None
    side_effect: str = "read"


# ---------------------------------------------------------------------------
# Fetchers — return live context as formatted text
# ---------------------------------------------------------------------------


async def _fetch_security_scan(_session: AsyncSession, _ctx) -> str:
    """Varre o código-fonte do backend por segredos literais; nunca devolve o valor detectado."""
    issues: list[str] = []
    backend = (PROJECT_ROOT / "backend" / "app").resolve()
    if not backend.is_dir():
        # Imagem de produção instala o pacote em site-packages: sem código-fonte não há o que varrer.
        return ""
    pattern = re.compile(r"(?i)\b(password|passwd|secret|api[_-]?key|token)\s*=\s*['\"]([^'\"]{8,})['\"]")
    try:
        files = sorted(backend.rglob("*.py"))[:2000]
        for path in files:
            if path.is_symlink() or not path.is_file() or path.stat().st_size > 1_000_000:
                continue
            for line_number, line in enumerate(
                path.read_text(encoding="utf-8", errors="replace").splitlines(), start=1
            ):
                match = pattern.search(line)
                if not match or any(skip in line.lower() for skip in ("example", "mock_", "getenv", "environ")):
                    continue
                relative = path.relative_to(PROJECT_ROOT).as_posix()
                issues.append(f"- {relative}:{line_number}: possível {match.group(1).lower()} literal")
                if len(issues) >= 5:
                    break
            if len(issues) >= 5:
                break
    except (OSError, PermissionError, ValueError):
        return ""
    if issues:
        return "## Potential secret exposure\n" + "\n".join(issues)
    return "## Security scan: no hardcoded secrets detected"


async def _fetch_failed_tasks(session: AsyncSession, _ctx) -> str:
    try:
        result = await session.execute(select(Task).where(Task.status == "blocked").limit(10))
        tasks = result.scalars().all()
        if not tasks:
            return ""
        lines = [f"- [{t.priority}] {t.title} ({t.id})" for t in tasks]
        return "## Blocked tasks\n" + "\n".join(lines)
    except Exception:
        return ""


async def _fetch_error_memories(session: AsyncSession, _ctx) -> str:
    try:
        result = await session.execute(
            select(AgentMemory)
            .where(AgentMemory.memory_type == "error")
            .order_by(AgentMemory.created_at.desc())
            .limit(5)
        )
        memories = result.scalars().all()
        if not memories:
            return ""
        lines = [f"- {m.content[:120]}" for m in memories]
        return "## Recent error memories\n" + "\n".join(lines)
    except Exception:
        return ""


async def _fetch_system_load(_session: AsyncSession, _ctx) -> str:
    try:
        with open("/proc/loadavg") as f:
            load = f.read().strip()
        with open("/proc/meminfo") as f:
            lines = {line.split(":")[0]: line.split(":")[1].strip() for line in f.readlines()[:5]}
        mem_total = lines.get("MemTotal", "?")
        mem_free = lines.get("MemFree", "?")
        mem_avail = lines.get("MemAvailable", "?")
        return f"## System load\nLoad avg: {load}\nMem total: {mem_total} | free: {mem_free} | available: {mem_avail}"
    except Exception:
        return ""


async def _fetch_local_projects(_session: AsyncSession, _ctx) -> str:
    """Projetos reais descobertos no disco, via host agent.

    Sem isto, os agentes de projeto só enxergam a tabela `projects`, que é
    curada à mão e envelhece. Aqui vem o que existe de fato no disco: tipo,
    branch, tecnologias e data de modificação. Nenhum conteúdo de arquivo é
    lido — só metadados.
    """
    from app.services import desktop_host

    try:
        evidence = await desktop_host.list_local_projects()
    except Exception:
        # Host agent fora do ar ou controle desabilitado: o agente segue sem
        # este contexto em vez de falhar o turno.
        return ""

    projects = evidence.get("projects") or []
    if not projects:
        return ""

    def _recency(project: dict) -> str:
        return str(project.get("modified_at") or "")

    lines = []
    for project in sorted(projects, key=_recency, reverse=True)[:15]:
        parts = [f"- {project.get('name', '?')}"]
        if project.get("project_type"):
            parts.append(f"tipo={project['project_type']}")
        if project.get("branch"):
            parts.append(f"branch={project['branch']}")
        technologies = project.get("technologies") or []
        if technologies:
            parts.append("stack=" + ",".join(str(t) for t in technologies[:5]))
        if project.get("modified_at"):
            parts.append(f"modificado={str(project['modified_at'])[:10]}")
        lines.append(" | ".join(parts))

    header = f"## Projetos no disco ({len(projects)} encontrados, 15 mais recentes)"
    return header + "\n" + "\n".join(lines)


async def _fetch_obsidian_recent(_session: AsyncSession, _ctx) -> str:
    try:
        from app.services import obsidian_kb

        status = obsidian_kb.vault_status()
        folders = status.get("folders", [])
        recent: list[str] = []
        for folder in folders:
            notes = obsidian_kb.list_notes(folder)
            recent.extend(f"- {n.path}: {n.title}" for n in notes[-3:])
        if recent:
            return "## Obsidian vault (recent notes)\n" + "\n".join(recent[:15])
        return ""
    except Exception:
        return ""


async def _fetch_memory_conclave(session: AsyncSession, ctx) -> str:
    try:
        result = await session.execute(select(AgentMemory).order_by(AgentMemory.last_accessed_at.desc()).limit(8))
        memories = result.scalars().all()
        if not memories:
            return ""
        lines = [f"- [{m.memory_type}] {m.content[:100]}" for m in memories]
        return "## Memory Conclave (most accessed)\n" + "\n".join(lines)
    except Exception:
        return ""


# ---------------------------------------------------------------------------
# Agent → Tools map (all 16 agents)
# ---------------------------------------------------------------------------

AGENT_TOOL_MAP: dict[str, list[DomainTool]] = {
    "aurora": [
        DomainTool(
            id="orchestration",
            domain="orchestration",
            description="Plan and delegate tasks across all 15 specialist agents",
            keywords=["orquestração", "delegação", "planejamento", "orchestration", "planning", "chief", "briefing"],
        ),
        DomainTool(
            id="priority_scoring",
            domain="orchestration",
            description="Score and rank daily priorities by impact and urgency",
            keywords=["prioridade", "priority", "ranking", "urgência", "consolidar"],
        ),
    ],
    "bussola": [
        DomainTool(
            id="project_oversight",
            domain="management",
            description="Track project KPIs, blockers, and team coordination",
            keywords=["projeto", "project", "kpi", "bloqueio", "blocker", "coordenação"],
            fetch=_fetch_failed_tasks,
        ),
        DomainTool(
            id="strategic_alignment",
            domain="management",
            description="Align team efforts with strategic goals",
            keywords=["estratégia", "strategy", "meta", "goal", "alinhamento", "objetivos"],
        ),
    ],
    "atlas": [
        DomainTool(
            id="local_project_catalog",
            domain="projects",
            description="Projetos reais no disco: tipo, branch, stack e recência",
            keywords=["repositório", "repo", "projeto local", "disco", "workspace", "branch"],
            fetch=_fetch_local_projects,
        ),
        DomainTool(
            id="task_tracking",
            domain="delivery",
            description="Tarefas abertas ordenadas por prazo, com atraso e vencimento explícitos",
            keywords=["tarefa", "task", "prazo", "deadline", "entrega", "delivery", "responsável"],
            fetch=agent_sources.fetch_deadline_tasks,
        ),
        DomainTool(
            id="progress_review",
            domain="delivery",
            description="Review daily progress against sprint commitments",
            keywords=["progresso", "progress", "sprint", "commit", "done", "concluído"],
        ),
        DomainTool(
            id="agenda_overview",
            domain="delivery",
            description="Agenda interna do Aurora de hoje e amanhã: eventos, conflitos e janelas livres",
            keywords=["agenda interna", "janela livre", "conflito de horário"],
            fetch=agent_sources.fetch_agenda,
        ),
    ],
    "pilar": [
        DomainTool(
            id="local_project_catalog",
            domain="projects",
            description="Projetos reais no disco: tipo, branch, stack e recência",
            keywords=["repositório", "repo", "projeto local", "disco", "workspace", "branch"],
            fetch=_fetch_local_projects,
        ),
        DomainTool(
            id="architecture_review",
            domain="engineering",
            description="Assess system design, ADRs, and technical debt",
            keywords=["arquitetura", "architecture", "design", "dívida técnica", "adr", "refactor"],
        ),
        DomainTool(
            id="code_quality",
            domain="engineering",
            description="Code review, patterns, and anti-pattern detection",
            keywords=["código", "code", "review", "qualidade", "pattern", "antipattern", "smell"],
        ),
    ],
    "crivo": [
        DomainTool(
            id="test_quality",
            domain="quality",
            description="Acceptance criteria, test coverage, and output quality gates",
            keywords=["teste", "testes", "testing", "qa", "qualidade", "quality", "cobertura", "coverage", "aceitação"],
        ),
        DomainTool(
            id="regression_review",
            domain="quality",
            description="Regression risks, reproducibility, and validation evidence",
            keywords=[
                "regressão",
                "regression",
                "reproduzir",
                "reproduce",
                "critério",
                "criterion",
                "evidência",
                "evidence",
            ],
        ),
    ],
    "farol": [
        DomainTool(
            id="marketing_strategy",
            domain="marketing",
            description="Marketing positioning, acquisition, conversion, and campaign strategy",
            keywords=[
                "marketing",
                "campanha",
                "campaign",
                "aquisição",
                "acquisition",
                "conversão",
                "conversion",
                "posicionamento",
                "positioning",
            ],
        ),
        DomainTool(
            id="campaign_review",
            domain="marketing",
            description="Campaign brief, audience, offer, channel, and experiment review",
            keywords=[
                "briefing",
                "público",
                "audience",
                "oferta",
                "offer",
                "canal",
                "channel",
                "experimento",
                "experiment",
            ],
        ),
    ],
    "eco": [
        DomainTool(
            id="social_planning",
            domain="social",
            description="Planejamento de canais; última análise de pesquisa de Instagram (outliers, temas, ideias)",
            keywords=[
                "rede social",
                "redes sociais",
                "social media",
                "instagram",
                "linkedin",
                "youtube",
                "tiktok",
                "engajamento",
                "engagement",
            ],
            fetch=agent_sources.fetch_instagram_analysis,
        ),
        DomainTool(
            id="content_review",
            domain="social",
            description="Editorial format, copy, publishing cadence, and content consistency",
            keywords=[
                "conteúdo",
                "content",
                "post",
                "publicar",
                "publish",
                "calendário editorial",
                "copy",
                "legenda",
                "carrossel",
                "carrosel",
                "carousel",
                "sequência de cards",
                "sequência de posts",
                "sequência de publicações",
                "cards para instagram",
                "slides para instagram",
                "várias imagens",
                "várias páginas",
                "passar para o lado",
            ],
        ),
    ],
    "cume": [
        DomainTool(
            id="weekly_deliveries",
            domain="career",
            description="Entregas dos últimos 7 dias: tarefas concluídas e execuções do Orca com PR",
            keywords=[
                "carreira",
                "career",
                "entregas da semana",
                "entrega semanal",
                "o que entreguei",
                "conquistas",
                "promoção",
                "promotion",
            ],
            fetch=agent_sources.fetch_weekly_deliveries,
        ),
        DomainTool(
            id="review_pending",
            domain="career",
            description="Pendências de review e itens atribuídos recebidos dos sinais Azure/GitHub (14 dias)",
            keywords=[
                "pull request",
                "review pendente",
                "pendência de review",
                "aguardando review",
                "work item",
                "item atribuído",
            ],
            fetch=agent_sources.fetch_review_pending,
        ),
        DomainTool(
            id="project_milestones",
            domain="career",
            description="Marcos dos projetos ativos: próxima ação cadastrada e prazos das tarefas abertas",
            keywords=["marco", "marcos", "milestone", "marcos de projeto", "projetos ativos"],
            fetch=agent_sources.fetch_project_milestones,
        ),
        DomainTool(
            id="career_visibility",
            domain="career",
            description="1 ação de visibilidade (post, ADR, demo, doc) ancorada em entrega registrada",
            keywords=["visibilidade", "visibility", "portfólio", "portfolio", "reputação", "marca pessoal"],
        ),
    ],
    "alicerce": [
        DomainTool(
            id="infra_status",
            domain="infrastructure",
            description="Disponibilidade, latência e incidentes dos serviços monitorados (uptime checks); sem docker",
            keywords=["infraestrutura", "infra", "docker", "container", "deploy", "serviço", "service"],
            fetch=agent_sources.fetch_service_health,
        ),
        DomainTool(
            id="failure_triage",
            domain="infrastructure",
            description="Falhas recentes de LLM e ferramentas (performance_metrics); não lê logs de container",
            keywords=["log", "erro", "error", "crash", "restart", "reiniciar", "down", "caiu"],
            fetch=agent_sources.fetch_failure_triage,
        ),
        # Nenhuma fonte acima depende do binário `docker`, ausente na imagem do backend.
        DomainTool(
            id="system_load",
            domain="infrastructure",
            description="Host load average and memory pressure",
            keywords=["carga", "load", "memória", "memory", "cpu", "recurso", "resource"],
            fetch=_fetch_system_load,
        ),
    ],
    "sentinela": [
        DomainTool(
            id="secret_scan",
            domain="security",
            description="Varredura de segredos literais no código do backend (não audita RBAC nem permissões)",
            keywords=[
                "segredo",
                "secret",
                "senha",
                "password",
                "token",
                "credencial",
                "credential",
                "acesso",
                "access",
                "rbac",
                "permissão",
                "permission",
                "papel",
                "role",
                "compliance",
            ],
            fetch=_fetch_security_scan,
        ),
        DomainTool(
            id="dependency_inventory",
            domain="security",
            description="Versões das dependências instaladas para triagem de CVEs; não consulta base de CVE",
            keywords=["cve", "vulnerabilidade", "vulnerability", "patch", "dependência", "dependency", "exploit"],
            fetch=agent_sources.fetch_dependency_inventory,
        ),
    ],
    "vigia": [
        DomainTool(
            id="trend_research",
            domain="research",
            description="Tendências e mudanças externas: relatório mais recente do Radar IA (notícias de IA)",
            keywords=[
                "pesquisa",
                "research",
                "tendência",
                "trend",
                "mercado",
                "market",
                "concorrente",
                "competitor",
                "novidade",
                "radar",
            ],
            fetch=agent_sources.fetch_radar_ia,
        ),
        DomainTool(
            id="scenario_analysis",
            domain="research",
            description="Scenarios, assumptions, uncertainty, and future risks",
            keywords=[
                "cenário",
                "scenario",
                "hipótese",
                "hypothesis",
                "previsão",
                "forecast",
                "incerteza",
                "uncertainty",
                "tendência",
            ],
        ),
    ],
    "acervo": [
        DomainTool(
            id="memory_retrieval",
            domain="knowledge",
            description="Query Memory Conclave for relevant past decisions and context",
            keywords=["memória", "memory", "conclave", "contexto", "context", "recall", "lembrar"],
            fetch=_fetch_memory_conclave,
        ),
        DomainTool(
            id="obsidian_search",
            domain="knowledge",
            description="Search and synthesize Obsidian KB notes",
            keywords=["obsidian", "nota", "note", "conhecimento", "knowledge", "decisão", "decision"],
            fetch=_fetch_obsidian_recent,
        ),
    ],
    "lume": [
        DomainTool(
            id="ux_review",
            domain="experience",
            description="UX, accessibility, interaction, and frontend experience review",
            keywords=[
                "ux",
                "ui",
                "experiência",
                "experience",
                "acessibilidade",
                "accessibility",
                "interface",
                "frontend",
                "usabilidade",
            ],
        ),
        DomainTool(
            id="innovation_review",
            domain="innovation",
            description="Low-risk prototypes, technical innovation, and developer experience",
            keywords=[
                "inovação",
                "innovation",
                "protótipo",
                "prototype",
                "experimento",
                "experiment",
                "dx",
                "onboarding",
                "developer experience",
            ],
        ),
    ],
    "sonda": [
        DomainTool(
            id="debug_session",
            domain="debugging",
            description="Exception analysis, stack traces, and root cause identification",
            keywords=["debug", "erro", "error", "exception", "traceback", "stack", "bug", "crash", "falha"],
            fetch=_fetch_error_memories,
        ),
        DomainTool(
            id="latency_trace",
            domain="debugging",
            description="Operações mais lentas de LLM e ferramentas (p95, máx.); não é tracing distribuído",
            keywords=["tracing", "trace", "latência", "latency", "request", "slow", "lento", "timeout"],
            fetch=agent_sources.fetch_latency_trace,
        ),
    ],
    "orbita": [
        DomainTool(
            id="status_report",
            domain="communication",
            description="Generate status updates and progress reports",
            keywords=["relatório", "report", "status", "atualização", "update", "comunicação", "communication"],
        ),
        DomainTool(
            id="follow_up",
            domain="communication",
            description="Track follow-ups, owners, responses, and communication deadlines",
            keywords=[
                "follow up",
                "retorno",
                "resposta",
                "responsável",
                "owner",
                "comunicação",
                "communication",
                "avisar",
                "notificar",
            ],
        ),
        DomainTool(
            id="agenda_overview",
            domain="communication",
            description="Agenda interna do Aurora de hoje e amanhã: eventos, conflitos e janelas livres",
            keywords=["agenda interna", "janela livre", "conflito de horário"],
            fetch=agent_sources.fetch_agenda,
        ),
        DomainTool(
            id="email_inbox",
            domain="communication",
            description=(
                "E-mails do Gmail/Outlook (somente leitura): pendências de resposta e não lidos, só assunto, "
                "remetente e trecho curto"
            ),
            keywords=["e-mail", "email", "caixa de entrada", "inbox", "gmail", "outlook", "não lidos"],
            fetch=agent_sources.fetch_emails,
        ),
    ],
    "engrenagem": [
        DomainTool(
            id="small_automation",
            domain="automation",
            description="Automações pequenas, reversíveis e idempotentes; atalhos de ferramentas já cadastrados",
            keywords=[
                "automação",
                "automation",
                "automatizar",
                "script",
                "tarefa repetitiva",
                "repetitive task",
                "idempotente",
                "idempotent",
            ],
            fetch=agent_sources.fetch_tool_shortcuts,
        ),
        DomainTool(
            id="workflow_simplification",
            domain="automation",
            description="Fluxos repetitivos com validação e rollback; histórico de execuções de automação (7 dias)",
            keywords=[
                "workflow",
                "fluxo",
                "simplificar",
                "simplify",
                "produtividade",
                "productivity",
                "integração",
                "integration",
            ],
            fetch=agent_sources.fetch_automation_runs,
        ),
    ],
}


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def tools_for_agent(agent_id: str) -> list[DomainTool]:
    tools = AGENT_TOOL_MAP.get(agent_id, [])
    manifest = agent_manifests.load_manifests().get(agent_id)
    if manifest is None:
        return tools
    actual = tuple(tool.id for tool in tools)
    if actual != manifest.tool_ids:
        raise agent_manifests.AgentManifestError(f"{agent_id}: ferramentas do código divergem do manifesto")
    return tools


def _normalize(value: str) -> str:
    decomposed = unicodedata.normalize("NFD", value.lower())
    plain = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", plain)).strip()


def capability_score(command: str, agent_id: str) -> int:
    """Conta palavras/frases com limite de token; evita falsos positivos como ``ci`` em ``social``."""
    normalized = _normalize(command)
    if not normalized:
        return 0
    padded = f" {normalized} "
    matches: set[str] = set()
    for tool in tools_for_agent(agent_id):
        for keyword in tool.keywords:
            normalized_keyword = _normalize(keyword)
            if normalized_keyword and f" {normalized_keyword} " in padded:
                matches.add(normalized_keyword)
    return len(matches)


def route_by_capability(command: str, agent_ids: list[str]) -> list[str]:
    """Return agent_ids that match command keywords, ordered by keyword hit count."""
    scores = {agent_id: capability_score(command, agent_id) for agent_id in agent_ids}
    return sorted(
        (agent_id for agent_id, score in scores.items() if score),
        key=lambda agent_id: (-scores[agent_id], agent_ids.index(agent_id)),
    )


async def build_tool_context(
    agent_id: str,
    session: AsyncSession,
    ctx,
    *,
    timeout: float = 8.0,
) -> str:
    """Build domain-specific context string for injection into agent prompt.

    Runs all fetchers for the agent concurrently; skips any that fail or time out.
    Returns empty string if agent has no tools with fetchers.
    """
    tools = tools_for_agent(agent_id)
    fetchers = [(t.description, t.fetch) for t in tools if t.fetch is not None]
    if not fetchers:
        return _tool_manifest(agent_id, tools)

    async def _run(description: str, fetch: Fetcher) -> str:
        try:
            result = await asyncio.wait_for(fetch(session, ctx), timeout=timeout)
            return result or ""
        except Exception as exc:
            logger.debug("agent_tools: fetcher '%s' for %s failed: %s", description, agent_id, exc)
            return ""

    parts = await asyncio.gather(*(_run(d, f) for d, f in fetchers))
    live_data = "\n\n".join(p for p in parts if p)

    manifest = _tool_manifest(agent_id, tools)
    if live_data:
        return manifest + "\n\n" + live_data
    return manifest


def _tool_manifest(agent_id: str, tools: list[DomainTool]) -> str:
    if not tools:
        return ""
    lines = [f"## Domain tools — {agent_id}"]
    for t in tools:
        lines.append(f"- **{t.id}** ({t.domain}, efeito={t.side_effect}): {t.description}")
    return "\n".join(lines)
