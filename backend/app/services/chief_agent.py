"""Chief Agent — orquestrador central dos agentes especialistas."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Agent, AgentMemory
from app.services import agent_identity, agent_tools, direct_action, memory_conclave, semantic_router
from app.services.agent_registry import DayContext

settings = get_settings()

TASK_TERMS = {
    "atividade",
    "atividades",
    "feedback",
    "pendencia",
    "pendencias",
    "status",
    "tarefa",
    "tarefas",
}


@dataclass
class AgentAssignment:
    agent: Agent
    reason: str
    priority: int
    task_count: int = 0
    context_policy: str = "scoped"
    depends_on: tuple[str, ...] = ()
    execution_policy: str = "llm"
    relevance_score: int = 0


@dataclass
class ChiefPlan:
    objective: str
    selected_agents: list[AgentAssignment]
    recovered_memories: list[dict] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    routing_memory: AgentMemory | None = None
    scoped: bool = True
    consolidate: bool = False
    priority_summary: str = ""
    llm_call_budget: int = 0
    estimated_llm_calls: int = 0

    @property
    def agent_ids(self) -> list[str]:
        return [assignment.agent.id for assignment in self.selected_agents]


def _has_task_intent(command: str | None) -> bool:
    terms = memory_conclave._keywords(command or "")  # noqa: SLF001 - mesmo scorer local
    normalized = agent_identity.normalize_text(command or "")
    return bool(terms & TASK_TERMS) or any(term in normalized for term in TASK_TERMS)


def _task_priority_value(priority: str | None) -> int:
    return {"high": 100, "medium": 60, "low": 30}.get(priority or "", 40)


def _task_counts(ctx: DayContext) -> dict[str, int]:
    counts: dict[str, int] = {}
    for task in ctx.open_tasks:
        agent_id = task.get("assignee_agent_id")
        if agent_id:
            counts[agent_id] = counts.get(agent_id, 0) + 1
    return counts


def _agent_task_score(ctx: DayContext, agent_id: str) -> int:
    score = 0
    for task in ctx.open_tasks:
        if task.get("assignee_agent_id") == agent_id:
            score += _task_priority_value(task.get("priority"))
    return score


def _agent_relevance_score(ctx: DayContext, agent_id: str, command: str | None) -> int:
    score = _agent_task_score(ctx, agent_id)
    texts = [command or ""]
    texts.extend(
        f"{task.get('title', '')} {task.get('description', '')} {task.get('project_name') or ''}"
        for task in ctx.open_tasks
    )
    texts.extend(f"{project.get('name', '')} {project.get('next_action') or ''}" for project in ctx.projects)
    texts.extend(f"{goal.get('name', '')} {goal.get('description', '')}" for goal in ctx.goals)
    score += sum(agent_tools.capability_score(text, agent_id) * 20 for text in texts)
    return score


def apply_llm_budget(
    assignments: list[AgentAssignment],
    *,
    ctx: DayContext,
    command: str | None,
    objective: str,
) -> tuple[int, int]:
    """Marca turnos LLM sem remover especialistas do briefing visível."""
    budget = max(0, settings.briefing_max_llm_agent_calls)
    for assignment in assignments:
        assignment.relevance_score = _agent_relevance_score(ctx, assignment.agent.id, command)

    # Chamadas explícitas/diretas são relevantes pelo próprio roteamento. Em
    # briefings amplos, relevância zero usa resposta factual determinística.
    direct = objective in {"direct_chat", "targeted_agent_chat", "targeted_agent_status"}
    candidates = [
        assignment
        for assignment in assignments
        if direct
        or assignment.relevance_score > 0
        or assignment.reason in {"explicit_mention", "target_agent_id", "assigned_open_tasks"}
    ]
    ranked = sorted(
        candidates,
        key=lambda item: (-item.priority, -item.relevance_score, item.agent.order),
    )
    llm_ids = {item.agent.id for item in ranked[:budget]}
    for assignment in assignments:
        assignment.execution_policy = "llm" if assignment.agent.id in llm_ids else "deterministic"
        assignment.context_policy = "scoped"
    return budget, len(llm_ids)


async def recover_memory(
    session: AsyncSession,
    *,
    command: str | None,
    history: list[dict] | None,
    user_id: str | None,
    limit: int = 6,
) -> list[dict]:
    """Recupera memória do Chief antes de qualquer roteamento."""
    now = datetime.now(timezone.utc)
    conditions = [
        AgentMemory.scope == "global",
        AgentMemory.agent_id == "aurora",
    ]
    if user_id:
        conditions.append(AgentMemory.user_id == user_id)
    rows = (
        (
            await session.execute(
                select(AgentMemory)
                .where(
                    AgentMemory.active.is_(True),
                    or_(AgentMemory.expires_at.is_(None), AgentMemory.expires_at > now),
                    or_(*conditions),
                )
                .order_by(AgentMemory.importance.desc(), AgentMemory.updated_at.desc())
                .limit(settings.memory_retrieval_pool)
            )
        )
        .scalars()
        .all()
    )
    query_terms = memory_conclave._keywords(command or "", *(line.get("text", "") for line in history or []))  # noqa: SLF001
    ranked = sorted(
        rows,
        key=lambda row: memory_conclave._score_memory(row, query_terms),  # noqa: SLF001
        reverse=True,
    )[:limit]
    for row in ranked:
        row.access_count = (row.access_count or 0) + 1
        row.last_accessed_at = now
    await session.flush()
    return [
        {
            "memory_type": row.memory_type,
            "scope": row.scope,
            "summary": row.summary or memory_conclave.compress_text(row.content),
            "importance": row.importance,
            "source_type": row.source_type,
            "source_id": row.source_id,
        }
        for row in ranked
    ]


def identify_objective(
    *,
    command: str | None,
    mode: str,
    target_agent_id: str | None,
    explicit_agent_ids: list[str],
) -> str:
    if mode == "chat":
        return "direct_chat"
    if target_agent_id and target_agent_id != "aurora":
        return "targeted_agent_status" if _has_task_intent(command) else "targeted_agent_chat"
    explicit_specialists = [agent_id for agent_id in explicit_agent_ids if agent_id != "aurora"]
    if explicit_specialists:
        return "targeted_agent_status" if _has_task_intent(command) else "targeted_agent_chat"
    if mode == "feedback":
        return "task_feedback"
    if _has_task_intent(command):
        return "task_status"
    return "daily_briefing"


def _assignment(agent: Agent, *, reason: str, priority: int, task_count: int = 0) -> AgentAssignment:
    return AgentAssignment(agent=agent, reason=reason, priority=priority, task_count=task_count)


def select_agents(
    *,
    agents: list[Agent],
    ctx: DayContext,
    objective: str,
    mode: str,
    target_agent_id: str | None,
    explicit_agent_ids: list[str],
    command: str | None = None,
    semantic_agent_id: str | None = None,
) -> tuple[list[AgentAssignment], list[str], bool, bool]:
    """Seleciona especialistas e define política de consolidação."""
    specialists = [agent for agent in agents if agent.enabled and agent.order > 0]
    specialists_by_id = {agent.id: agent for agent in specialists}
    chief = next((agent for agent in agents if agent.enabled and agent.id == "aurora"), None)
    conflicts: list[str] = []
    task_counts = _task_counts(ctx)

    if target_agent_id and target_agent_id != "aurora":
        agent = specialists_by_id.get(target_agent_id)
        if not agent:
            conflicts.append(f"target_agent_unavailable:{target_agent_id}")
            return [], conflicts, True, False
        return (
            [
                _assignment(
                    agent,
                    reason="target_agent_id",
                    priority=1000 + _agent_task_score(ctx, agent.id),
                    task_count=task_counts.get(agent.id, 0),
                )
            ],
            conflicts,
            True,
            False,
        )

    explicit_specialists = [
        agent_id for agent_id in explicit_agent_ids if agent_id != "aurora" and agent_id in specialists_by_id
    ]
    if explicit_specialists:
        if len(explicit_specialists) > 1:
            conflicts.append("multiple_explicit_agents:" + ",".join(explicit_specialists))
        assignments = [
            _assignment(
                specialists_by_id[agent_id],
                reason="explicit_mention",
                priority=900 + _agent_task_score(ctx, agent_id),
                task_count=task_counts.get(agent_id, 0),
            )
            for agent_id in explicit_specialists
        ]
        return sorted(assignments, key=lambda item: (-item.priority, item.agent.order)), conflicts, True, False

    # Ação direta: só especialista cuja ferramenta executa o pedido pode receber o handoff.
    requirement = direct_action.required_capability(command)

    if command and objective not in {"daily_briefing", "task_feedback", "task_status"}:
        capable_ids = direct_action.executors(
            requirement, agent_tools.route_by_capability(command, list(specialists_by_id))
        )
        if capable_ids:
            assignments = [
                _assignment(
                    specialists_by_id[agent_id],
                    reason="capability_match",
                    priority=750 + _agent_task_score(ctx, agent_id),
                    task_count=task_counts.get(agent_id, 0),
                )
                for agent_id in capable_ids
                if agent_id in specialists_by_id
            ]
            if assignments:
                return sorted(assignments, key=lambda item: (-item.priority, item.agent.order)), conflicts, True, False

    if (
        semantic_agent_id
        and semantic_agent_id in specialists_by_id
        and direct_action.can_execute(semantic_agent_id, requirement)
    ):
        agent = specialists_by_id[semantic_agent_id]
        return (
            [
                _assignment(
                    agent,
                    reason="semantic_fallback",
                    priority=700 + _agent_task_score(ctx, agent.id),
                    task_count=task_counts.get(agent.id, 0),
                )
            ],
            conflicts,
            True,
            False,
        )

    if objective == "direct_chat" and chief is not None:
        return [_assignment(chief, reason="chief_direct", priority=650)], conflicts, True, False

    if objective in {"task_feedback", "task_status"}:
        task_owner_ids = [agent_id for agent_id in task_counts if agent_id in specialists_by_id]
        if task_owner_ids:
            assignments = [
                _assignment(
                    specialists_by_id[agent_id],
                    reason="assigned_open_tasks",
                    priority=800 + _agent_task_score(ctx, agent_id),
                    task_count=task_counts.get(agent_id, 0),
                )
                for agent_id in task_owner_ids
            ]
            return sorted(assignments, key=lambda item: (-item.priority, item.agent.order)), conflicts, True, False

    assignments = [
        _assignment(
            agent,
            reason="broad_briefing" if mode == "full" else "no_assigned_task_fallback",
            priority=500 + _agent_task_score(ctx, agent.id),
            task_count=task_counts.get(agent.id, 0),
        )
        for agent in specialists
    ]
    consolidate = mode == "full" and objective == "daily_briefing"
    # Mesmo no briefing diário, cada especialista recebe somente fatos do seu
    # domínio. Isso evita respostas duplicadas e permite turnos sem LLM.
    return sorted(assignments, key=lambda item: item.agent.order), conflicts, True, consolidate


def _priority_summary(assignments: list[AgentAssignment]) -> str:
    if not assignments:
        return "Nenhum especialista selecionado."
    top = assignments[:5]
    return "; ".join(
        f"{item.agent.id}:{item.reason}:p{item.priority}:r{item.relevance_score}:"
        f"{item.execution_policy}:tasks{item.task_count}"
        for item in top
    )


async def update_memory(
    session: AsyncSession,
    *,
    briefing_id: str,
    plan: ChiefPlan,
    command: str | None,
    chief_agent_id: str | None,
    user_id: str | None,
) -> AgentMemory:
    content = (
        f"Chief Agent roteou briefing {briefing_id}. "
        f"Objetivo: {plan.objective}. "
        f"Agentes selecionados: {', '.join(plan.agent_ids) or 'nenhum'}. "
        f"Prioridades: {plan.priority_summary}. "
        f"Comando: {command or 'sem comando'}."
    )
    return await memory_conclave.upsert_memory(
        session,
        memory_type="agent",
        agent_id=chief_agent_id,
        scope="agent" if chief_agent_id else "global",
        content=content,
        tags=["chief-agent", "routing", plan.objective],
        importance=4,
        source_type="chief_plan",
        source_id=briefing_id,
        metadata={
            "objective": plan.objective,
            "chief_model": settings.active_chief_model,
            "selected_agents": plan.agent_ids,
            "conflicts": plan.conflicts,
            "consolidate": plan.consolidate,
            "scoped": plan.scoped,
            "llm_call_budget": plan.llm_call_budget,
            "estimated_llm_calls": plan.estimated_llm_calls,
        },
        created_by_user_id=user_id,
    )


async def plan(
    session: AsyncSession,
    *,
    briefing_id: str,
    agents: list[Agent],
    ctx: DayContext,
    command: str | None,
    mode: str,
    target_agent_id: str | None,
    history: list[dict] | None,
    user_id: str | None,
) -> ChiefPlan:
    recovered = await recover_memory(session, command=command, history=history, user_id=user_id)
    explicit = agent_identity.match_agent_ids(command or "", agents)
    objective = identify_objective(
        command=command,
        mode=mode,
        target_agent_id=target_agent_id,
        explicit_agent_ids=explicit,
    )
    semantic_agent_id: str | None = None
    explicit_specialists = [agent_id for agent_id in explicit if agent_id != "aurora"]
    requirement = direct_action.required_capability(command)
    local_capabilities = direct_action.executors(
        requirement,
        agent_tools.route_by_capability(
            command or "",
            [agent.id for agent in agents if agent.enabled and agent.order > 0],
        ),
    )
    if (
        objective == "direct_chat"
        and command
        and requirement is None
        and target_agent_id in {None, "aurora"}
        and not explicit_specialists
        and not local_capabilities
    ):
        semantic = await semantic_router.classify(command, agents)
        semantic_agent_id = semantic.agent_id if semantic else None
    selected, conflicts, scoped, consolidate = select_agents(
        agents=agents,
        ctx=ctx,
        objective=objective,
        mode=mode,
        target_agent_id=target_agent_id,
        explicit_agent_ids=explicit,
        command=command,
        semantic_agent_id=semantic_agent_id,
    )
    llm_budget, estimated_llm_calls = apply_llm_budget(
        selected,
        ctx=ctx,
        command=command,
        objective=objective,
    )
    chief_plan = ChiefPlan(
        objective=objective,
        selected_agents=selected,
        recovered_memories=recovered,
        conflicts=conflicts,
        scoped=scoped,
        consolidate=consolidate,
        llm_call_budget=llm_budget,
        estimated_llm_calls=estimated_llm_calls,
    )
    chief_plan.priority_summary = _priority_summary(selected)
    chief_plan.routing_memory = await update_memory(
        session,
        briefing_id=briefing_id,
        plan=chief_plan,
        command=command,
        chief_agent_id="aurora" if any(agent.id == "aurora" for agent in agents) else None,
        user_id=user_id,
    )
    return chief_plan
