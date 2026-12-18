"""Briefing orchestrator — ver docs/specs/04-briefing-engine.md.

Coordena: contexto → agentes independentes (paralelo) → SecurityGuard → consolidação
→ relatório. Publica eventos para o stream SSE via um broker em memória.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Awaitable, Callable

from sqlalchemy import select

import app.db as db_module
from app.config import get_settings
from app.models import Agent, Briefing, BriefingMessage, Project, Report, Task
from app.services import (
    agenda_digest,
    agent_identity,
    agent_quality,
    agent_registry,
    agent_runtime,
    agent_tools,
    branding,
    briefing_jobs,
    chief_agent,
    llm,
    memory_conclave,
    obsidian_kb,
    performance,
    report_generator,
    security_guard,
)
from app.services.agent_registry import DayContext
from app.services.project_visibility import curated_clause

_settings = get_settings()

logger = logging.getLogger(__name__)


@dataclass
class BriefingContext(DayContext):
    """`DayContext` com a agenda interna de hoje/amanhã (texto já delimitado como dado não confiável).

    `agenda` vazio = usuário sem acesso à agenda ou falha de leitura; nesse caso o texto é o do `DayContext`.
    """

    agenda: str = field(default="")
    user_id: str = field(default="")

    def as_text(self, compact: bool = False) -> str:
        text = super().as_text(compact=compact)
        if not self.agenda:
            return text
        return f"{text}\nAgenda interna (hoje e amanhã):\n{self.agenda}\n"


@dataclass
class AgentTurn:
    agent: Agent
    ctx: DayContext
    tool_context: str = ""
    execution_policy: str = "llm"


TurnCallback = Callable[[Agent, agent_runtime.RuntimeTurnResult], Awaitable[agent_registry.AgentResult]]


# ---------------------------------------------------------------------------
# Notificação em memória para reduzir polling. O evento durável vive no banco.
# ---------------------------------------------------------------------------
class _Broker:
    def __init__(self) -> None:
        self._signals: dict[str, asyncio.Event] = {}

    def signal_for(self, briefing_id: str) -> asyncio.Event:
        return self._signals.setdefault(briefing_id, asyncio.Event())

    async def publish(self, briefing_id: str, event: str, data: dict) -> None:
        del event, data
        self.signal_for(briefing_id).set()

    async def wait(self, briefing_id: str, timeout: float = 1.0) -> None:
        signal = self.signal_for(briefing_id)
        try:
            await asyncio.wait_for(signal.wait(), timeout=timeout)
        except asyncio.TimeoutError:
            return
        signal.clear()

    def close(self, briefing_id: str) -> None:
        self._signals.pop(briefing_id, None)


broker = _Broker()


def _load_goals() -> list[dict]:
    """Lê metas do nucleus (referência) se existir; senão lista vazia."""
    path = _settings.reference_path / "nucleus" / "GOALS.json"
    if path.exists():
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f).get("goals", [])
        except (json.JSONDecodeError, OSError):
            return []
    return []


async def _load_agenda(session, user_id: str | None) -> str:
    """Resumo da agenda interna; falha de leitura não derruba o briefing."""
    try:
        return await agenda_digest.owner_digest(session, user_id, datetime.now(timezone.utc))
    except Exception:
        logger.warning("briefing: agenda interna indisponível para o contexto do dia", exc_info=True)
        return ""


async def _gather_context(session, user_id: str | None = None) -> DayContext:
    projects = (await session.execute(select(Project).where(curated_clause()))).scalars().all()
    tasks = (await session.execute(select(Task).where(Task.status == "open"))).scalars().all()
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return BriefingContext(
        agenda=await _load_agenda(session, user_id),
        user_id=user_id or "",
        today=today,
        projects=[
            {
                "name": p.name,
                "id": p.id,
                "priority": p.priority,
                "status": p.status,
                "next_action": p.next_action,
            }
            for p in projects
        ],
        open_tasks=[
            {
                "title": t.title,
                "id": t.id,
                "description": t.description,
                "priority": t.priority,
                "project_name": t.project_name,
                "project_id": t.project_id,
                "start_date": t.start_date.isoformat(),
                "end_date": t.end_date.isoformat(),
                "assignee_agent_id": t.assignee_agent_id,
                "status": t.status,
            }
            for t in tasks
        ],
        goals=_load_goals(),
        memories=[],
    )


def _normalize_text(value: str) -> str:
    return agent_identity.normalize_text(value)


def _agent_task_markers(agent: Agent) -> list[str]:
    return agent_identity.aliases_for(agent)


def _filter_context_for_agent(ctx: DayContext, agent: Agent) -> DayContext:
    """Isola o contexto por domínio do agente ANTES da chamada ao modelo.

    Tarefas: vínculo real (assignee_agent_id) ou menção explícita ao agente.
    Projetos: apenas os referenciados pelas tarefas do agente ou que mencionam
    o agente. Metas: apenas as que mencionam o agente. Nada de contexto global
    compartilhado — é isso que gerava feedbacks iguais entre áreas.
    """
    markers = [marker for marker in _agent_task_markers(agent) if marker]

    def mentions_agent(text: str) -> bool:
        normalized = _normalize_text(text)
        return any(marker in normalized for marker in markers)

    def matches_capability(text: str) -> bool:
        return agent_tools.capability_score(text, agent.id) > 0

    scoped_tasks = [
        task
        for task in ctx.open_tasks
        if task.get("assignee_agent_id") == agent.id
        or mentions_agent(f"{task.get('title', '')} {task.get('description', '')} {task.get('project_name') or ''}")
        or matches_capability(f"{task.get('title', '')} {task.get('description', '')} {task.get('project_name') or ''}")
    ]
    task_projects = {task["project_name"] for task in scoped_tasks if task.get("project_name")}
    scoped_projects = [
        project
        for project in ctx.projects
        if project["name"] in task_projects
        or mentions_agent(f"{project['name']} {project.get('next_action') or ''}")
        or matches_capability(f"{project['name']} {project.get('next_action') or ''}")
    ]
    scoped_goals = [
        goal
        for goal in ctx.goals
        if mentions_agent(f"{goal.get('name', '')} {goal.get('description', '')}")
        or matches_capability(f"{goal.get('name', '')} {goal.get('description', '')}")
    ]
    return BriefingContext(
        agenda=getattr(ctx, "agenda", ""),
        user_id=getattr(ctx, "user_id", ""),
        today=ctx.today,
        projects=scoped_projects,
        open_tasks=scoped_tasks,
        goals=scoped_goals,
        memories=ctx.memories,
    )


# Acima deste limiar de Jaccard, dois feedbacks são considerados suspeitos de
# reutilização de conteúdo entre áreas (validação leve, sem dependências).
SIMILARITY_THRESHOLD = 0.8


def _token_set(text: str) -> set[str]:
    return set(_normalize_text(text).split())


def _similarity(a: str, b: str) -> float:
    """Similaridade Jaccard de tokens — barata e suficiente para diagnóstico."""
    ta, tb = _token_set(a), _token_set(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def _log_suspicious_similarity(results: list[agent_registry.AgentResult], *, enabled: bool = True) -> None:
    """Sinaliza feedbacks de áreas diferentes que parecem o mesmo texto reescrito.

    A mensagem canônica de "sem conteúdo" é coincidência legítima e é ignorada.
    Só loga ids e score — nunca o conteúdo.
    """
    if not enabled:
        return
    for first_id, second_id, score in agent_quality.review_batch(results, _similarity):
        logger.warning(
            "quality gate %s: feedback suspeito de repetição entre %s e %s (jaccard=%.2f)",
            agent_quality.reviewer_agent_id(),
            first_id,
            second_id,
            score,
        )


async def _consolidate(results: list[agent_registry.AgentResult], *, allow_llm: bool = True) -> str:
    """Top 3 prioridades pelo orquestrador ou por fallback determinístico."""
    # Agente que caiu por falha de provider é incidente de infraestrutura, não
    # prioridade do dia. Sem este filtro, um erro transitório do LLM vira o
    # item 1 do briefing ("recuperar o LLM") e empurra o trabalho real pra fora.
    usable = [r for r in results if r.summary != agent_registry.LLM_FAILURE_SUMMARY]
    if not usable:
        # Tudo falhou: não há o que consolidar. Manter os originais evita
        # devolver uma consolidação vazia que esconderia o incidente.
        usable = results
    results = usable

    if allow_llm and llm.llm_enabled():
        digest = "\n".join(f"- {r.agent_id} [{r.status}]: {r.summary}" for r in results)
        system = (
            f"Você é {branding.active_profile().orchestrator_name}. "
            "Consolide os relatórios dos agentes em exatamente "
            "as TOP 3 prioridades do dia, numeradas (1., 2., 3.), objetivas, em português."
        )
        try:
            return (
                await llm.complete(
                    system=system,
                    user=f"Relatórios:\n{digest}\n\nGere as top 3 prioridades.",
                    model=_settings.active_consolidation_model,
                    max_tokens=400,
                    model_role="consolidation",
                )
            ).strip()
        except llm.LLMUnavailable:
            pass
    # Degradado: prioriza por status crítico/atenção e prioridade.
    ranked = sorted(
        results,
        key=lambda r: {"Crítico": 0, "Atenção": 1, "Pendente": 2, "OK": 3}.get(r.status, 4),
    )
    top = ranked[:3] or results[:3]
    return "\n".join(f"{i}. {r.summary}" for i, r in enumerate(top, 1))


async def _execute_agent_resilient(
    agent: Agent,
    ctx: DayContext,
    user_command: str | None,
    *,
    scoped: bool,
    chat: bool = False,
    history: list[dict] | None = None,
    tool_context: str = "",
    force_degraded: bool = False,
    on_stream_event: Callable[[str, dict], Awaitable[None]] | None = None,
) -> agent_registry.AgentResult:
    """Executa um agente sem deixar a falha dele derrubar a rodada inteira."""
    start = time.perf_counter()
    try:
        result = await asyncio.wait_for(
            agent_registry.run_agent(
                agent_id=agent.id,
                name=agent.name,
                role=agent.role,
                system_prompt=agent.system_prompt,
                ctx=ctx,
                command=user_command,
                targeted=scoped,
                chat=chat,
                history=history,
                tool_context=tool_context,
                force_degraded=force_degraded,
                on_stream_event=on_stream_event,
            ),
            timeout=_settings.agent_turn_timeout_seconds,
        )
        result.duration_ms = int((time.perf_counter() - start) * 1000)
        return result
    except asyncio.TimeoutError:
        logger.warning("turno do agente %s excedeu timeout", agent.id)
        return agent_registry.AgentResult(
            agent.id,
            "Pendente",
            "Meu turno excedeu o tempo limite. Posso tentar novamente com um escopo menor.",
            [],
            duration_ms=int((time.perf_counter() - start) * 1000),
            error_type="TimeoutError",
        )
    except Exception as exc:  # noqa: BLE001 — a rodada continua com os demais
        # Log seguro: apenas id do agente e tipo do erro, sem conteúdo de tarefas.
        logger.warning("turno do agente %s falhou: %s", agent.id, type(exc).__name__)
        return agent_registry.AgentResult(
            agent.id,
            "Pendente",
            "Não foi possível consultar meu status agora.",
            [],
            duration_ms=int((time.perf_counter() - start) * 1000),
            error_type=type(exc).__name__,
        )


async def _run_agent_resilient(
    agent: Agent,
    ctx: DayContext,
    user_command: str | None,
    *,
    scoped: bool,
    chat: bool = False,
    history: list[dict] | None = None,
    tool_context: str = "",
    on_stream_event: Callable[[str, dict], Awaitable[None]] | None = None,
) -> agent_registry.AgentResult:
    """Boundary estável para turnos LLM/degradados, mantido testável."""
    return await _execute_agent_resilient(
        agent,
        ctx,
        user_command,
        scoped=scoped,
        chat=chat,
        history=history,
        tool_context=tool_context,
        on_stream_event=on_stream_event,
    )


async def _run_deterministic_resilient(
    agent: Agent,
    ctx: DayContext,
    user_command: str | None,
    *,
    scoped: bool,
    chat: bool = False,
    history: list[dict] | None = None,
) -> agent_registry.AgentResult:
    """Executa o mesmo boundary sem permitir consumo acidental de LLM."""
    return await _execute_agent_resilient(
        agent,
        ctx,
        user_command,
        scoped=scoped,
        chat=chat,
        history=history,
        force_degraded=True,
    )


def _can_run_turns_parallel(plan: chief_agent.ChiefPlan) -> bool:
    """Turnos só rodam em paralelo quando o Chief não declarou dependências."""
    return len(plan.selected_agents) > 1 and all(not assignment.depends_on for assignment in plan.selected_agents)


async def _prepare_agent_turns(
    session,
    *,
    briefing_id: str,
    assignments: list[chief_agent.AgentAssignment],
    ctx: DayContext,
    user_command: str | None,
    scoped: bool,
    chat: bool,
    history: list[dict] | None,
    user_id: str | None,
) -> list[AgentTurn]:
    """Prepara contexto/memória antes dos turnos paralelos.

    A recuperação de memória atualiza contadores de acesso; por isso permanece
    serializada na sessão do briefing. A chamada LLM do agente acontece depois.
    """
    turns: list[AgentTurn] = []
    for assignment in assignments:
        agent = assignment.agent
        agent_ctx = _filter_context_for_agent(ctx, agent) if scoped else ctx
        if assignment.execution_policy == "llm":
            agent_ctx.memories = await memory_conclave.retrieve_for_agent(
                session,
                agent=agent,
                ctx=agent_ctx,
                command=user_command,
                history=history if chat else None,
                user_id=user_id,
            )
        logger.info(
            "briefing %s: turno de %s preparado (tasks=%d, projects=%d, goals=%d, memories=%d)",
            briefing_id,
            agent.id,
            len(agent_ctx.open_tasks),
            len(agent_ctx.projects),
            len(agent_ctx.goals),
            len(agent_ctx.memories),
        )
        tool_ctx = (
            await agent_tools.build_tool_context(agent.id, session, agent_ctx)
            if assignment.execution_policy == "llm"
            else ""
        )
        turns.append(
            AgentTurn(
                agent=agent,
                ctx=agent_ctx,
                tool_context=tool_ctx,
                execution_policy=assignment.execution_policy,
            )
        )
    return turns


async def _run_one_turn(
    turn: AgentTurn,
    user_command: str | None,
    *,
    scoped: bool,
    chat: bool,
    history: list[dict] | None,
    on_stream_event: Callable[[Agent, str, dict], Awaitable[None]] | None = None,
) -> tuple[Agent, agent_runtime.RuntimeTurnResult]:
    async def execute_attempt(command: str | None, attempt: int) -> agent_registry.AgentResult:
        if turn.execution_policy == "deterministic":
            return await _run_deterministic_resilient(
                turn.agent,
                turn.ctx,
                command,
                scoped=scoped,
                chat=chat,
                history=history,
            )
        turn_kwargs = {
            "scoped": scoped,
            "chat": chat,
            "history": history,
            "tool_context": turn.tool_context,
        }
        if on_stream_event is not None:
            turn_kwargs["on_stream_event"] = lambda event, payload: on_stream_event(turn.agent, event, payload)
        return await _run_agent_resilient(
            turn.agent,
            turn.ctx,
            command,
            **turn_kwargs,
        )

    runtime = await agent_runtime.run_cycle(
        objective=turn.agent.role,
        command=user_command,
        execute_attempt=execute_attempt,
        max_attempts=(_settings.agent_runtime_max_attempts if turn.execution_policy == "llm" else 1),
    )
    runtime.execution_policy = turn.execution_policy
    return turn.agent, runtime


async def _run_agent_turns(
    turns: list[AgentTurn],
    user_command: str | None,
    *,
    scoped: bool,
    chat: bool,
    history: list[dict] | None,
    parallel: bool,
    on_result: TurnCallback | None = None,
    on_stream_event: Callable[[Agent, str, dict], Awaitable[None]] | None = None,
) -> list[agent_registry.AgentResult]:
    """Executa turnos independentes e devolve resultados na ordem dos agentes."""
    order = {turn.agent.id: index for index, turn in enumerate(turns)}
    results: list[agent_registry.AgentResult] = []
    if not turns:
        return results

    async def finish(agent: Agent, runtime: agent_runtime.RuntimeTurnResult) -> agent_registry.AgentResult:
        if on_result:
            return await on_result(agent, runtime)
        return runtime.result

    started = time.perf_counter()
    if not parallel or len(turns) == 1:
        for turn in turns:
            logger.info("turno de %s iniciado em modo sequencial", turn.agent.id)
            agent, runtime = await _run_one_turn(
                turn,
                user_command,
                scoped=scoped,
                chat=chat,
                history=history,
                on_stream_event=on_stream_event,
            )
            results.append(await finish(agent, runtime))
        return sorted(results, key=lambda r: order.get(r.agent_id, 10_000))

    logger.info("executando %d turno(s) de agente em paralelo", len(turns))
    tasks = [
        asyncio.create_task(
            _run_one_turn(
                turn,
                user_command,
                scoped=scoped,
                chat=chat,
                history=history,
                on_stream_event=on_stream_event,
            ),
            name=f"agent-turn:{turn.agent.id}",
        )
        for turn in turns
    ]
    try:
        for done in asyncio.as_completed(tasks):
            agent, runtime = await done
            results.append(await finish(agent, runtime))
    except Exception:
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise

    elapsed_ms = int((time.perf_counter() - started) * 1000)
    summed_ms = sum(result.duration_ms or 0 for result in results)
    logger.info(
        "turnos paralelos concluídos: agents=%d wall_ms=%d sum_agent_ms=%d speedup_est=%.2f",
        len(turns),
        elapsed_ms,
        summed_ms,
        (summed_ms / elapsed_ms) if elapsed_ms > 0 else 0,
    )
    return sorted(results, key=lambda r: order.get(r.agent_id, 10_000))


async def _persist_and_publish_turn(
    session,
    briefing_id: str,
    agent: Agent,
    result: agent_registry.AgentResult,
    user_id: str | None = None,
) -> agent_registry.AgentResult:
    """Aplica o SecurityGuard, persiste a mensagem e publica no SSE."""
    existing = (
        await session.execute(
            select(BriefingMessage).where(
                BriefingMessage.briefing_id == briefing_id,
                BriefingMessage.agent_id == agent.id,
            )
        )
    ).scalar_one_or_none()
    if existing:
        return _result_from_message(existing)

    review = security_guard.review(result.suggested_actions)
    safe_actions = [a.text if not a.blocked else f"⚠️ {a.text} — {security_guard.BLOCK_MESSAGE}" for a in review.actions]
    safe_result = agent_registry.AgentResult(
        result.agent_id,
        result.status,
        result.summary,
        safe_actions,
        duration_ms=result.duration_ms,
        error_type=result.error_type,
    )
    message = BriefingMessage(
        briefing_id=briefing_id,
        agent_id=agent.id,
        order=agent.order,
        status=result.status,
        summary=result.summary,
        suggested_actions=safe_actions,
        duration_ms=result.duration_ms,
        error_type=result.error_type,
    )
    session.add(message)
    await session.flush()
    if _normalize_text(result.summary) != _normalize_text(agent_registry.NO_CONTENT_MESSAGE):
        memories = await memory_conclave.record_briefing_memory(session, message, user_id=user_id)
        await obsidian_kb.export_memories(session, memories)
    payload = {
        "agent_id": agent.id,
        "order": agent.order,
        "status": result.status,
        "summary": result.summary,
        "suggested_actions": safe_actions,
        "duration_ms": result.duration_ms,
        "error_type": result.error_type,
    }
    briefing = await session.get(Briefing, briefing_id)
    if not briefing:
        raise RuntimeError("Briefing removido durante a execução.")
    briefing.checkpoint = f"agent:{agent.id}"
    await briefing_jobs.append_event(session, briefing, "agent", payload)
    await session.commit()
    await broker.publish(briefing_id, "agent", payload)
    return safe_result


def _build_report(
    agent_names: dict[str, str],
    results: list[agent_registry.AgentResult],
    consolidation: str | None,
) -> Report:
    markdown = report_generator.render_markdown(
        agent_names=agent_names,
        messages=[
            {
                "agent_id": r.agent_id,
                "status": r.status,
                "summary": r.summary,
                "suggested_actions": r.suggested_actions,
            }
            for r in results
        ],
        consolidation=consolidation or "",
    )
    path = report_generator.write_to_disk(markdown)
    return Report(
        kind="daily",
        date=datetime.now(timezone.utc).date(),
        markdown=markdown,
        path=path,
    )


def _result_from_message(message: BriefingMessage) -> agent_registry.AgentResult:
    return agent_registry.AgentResult(
        message.agent_id,
        message.status,
        message.summary,
        list(message.suggested_actions or []),
        duration_ms=message.duration_ms,
        error_type=message.error_type,
    )


def _serialize_plan(plan: chief_agent.ChiefPlan) -> dict:
    return {
        "objective": plan.objective,
        "scoped": plan.scoped,
        "consolidate": plan.consolidate,
        "conflicts": list(plan.conflicts),
        "assignments": [
            {
                "agent_id": item.agent.id,
                "reason": item.reason,
                "priority": item.priority,
                "task_count": item.task_count,
                "context_policy": item.context_policy,
                "depends_on": list(item.depends_on),
                "execution_policy": item.execution_policy,
                "relevance_score": item.relevance_score,
            }
            for item in plan.selected_agents
        ],
        "llm_call_budget": plan.llm_call_budget,
        "estimated_llm_calls": plan.estimated_llm_calls,
    }


def _restore_plan(payload: dict, agents: list[Agent]) -> chief_agent.ChiefPlan | None:
    if not payload or not payload.get("assignments"):
        return None
    by_id = {agent.id: agent for agent in agents}
    assignments: list[chief_agent.AgentAssignment] = []
    for item in payload["assignments"]:
        agent = by_id.get(str(item.get("agent_id") or ""))
        if not agent:
            return None
        assignments.append(
            chief_agent.AgentAssignment(
                agent=agent,
                reason=str(item.get("reason") or "persisted_plan"),
                priority=int(item.get("priority") or 0),
                task_count=int(item.get("task_count") or 0),
                context_policy=str(item.get("context_policy") or "scoped"),
                depends_on=tuple(item.get("depends_on") or ()),
                execution_policy=str(item.get("execution_policy") or "llm"),
                relevance_score=int(item.get("relevance_score") or 0),
            )
        )
    return chief_agent.ChiefPlan(
        objective=str(payload.get("objective") or "daily_briefing"),
        selected_agents=assignments,
        conflicts=list(payload.get("conflicts") or []),
        scoped=bool(payload.get("scoped", True)),
        consolidate=bool(payload.get("consolidate", False)),
        llm_call_budget=int(payload.get("llm_call_budget") or 0),
        estimated_llm_calls=int(payload.get("estimated_llm_calls") or 0),
    )


def _visible_stream_summary(raw: str) -> str:
    """Extrai o summary de um JSON ainda incompleto sem expor o envelope."""
    marker = '"summary"'
    start = raw.find(marker)
    if start < 0:
        return ""
    colon = raw.find(":", start + len(marker))
    quote = raw.find('"', colon + 1) if colon >= 0 else -1
    if quote < 0:
        return ""
    value = raw[quote + 1 :]
    output: list[str] = []
    escaped = False
    for character in value:
        if escaped:
            output.append({"n": "\n", "t": "\t"}.get(character, character))
            escaped = False
        elif character == "\\":
            escaped = True
        elif character == '"':
            break
        else:
            output.append(character)
    return "".join(output).strip()[:1200]


async def run_briefing(briefing_id: str, *, worker_id: str) -> None:
    """Executa o briefing inteiro. Resiliente a falhas de um agente.

    Os parâmetros do job e o plano ficam no banco. Em uma retomada, mensagens
    já persistidas funcionam como checkpoint e seus agentes não são cobrados
    nem executados novamente.

    mode="feedback": rodada coletiva — cada agente habilitado responde em
    sequência (ordem `Agent.order`, fonte oficial) apenas sobre as próprias
    tarefas; sem consolidação ao final (o controle volta ao Aurora na UI).
    mode="chat" (com target_agent_id): conversa direcionada — a mensagem atual
    tem prioridade, sem relatório de tarefas não solicitado; `history` é a
    memória de curto prazo para evitar repetição.
    """
    if not await briefing_jobs.claim(briefing_id, worker_id):
        return

    heartbeat_task = asyncio.create_task(
        briefing_jobs.heartbeat_loop(briefing_id, worker_id),
        name=f"briefing-heartbeat:{briefing_id}",
    )
    try:
        async with db_module.SessionLocal() as session:
            briefing = await session.get(Briefing, briefing_id)
            if not briefing:
                return
            mode = briefing.mode or "full"
            target_agent_id = briefing.target_agent_id
            history = list(briefing.history_json or [])
            user_id = briefing.user_id
            user_command = briefing.user_command
            chat = mode == "chat" and bool(target_agent_id)
            ctx = await _gather_context(session, user_id)
            agents = (
                (
                    await session.execute(
                        select(Agent)
                        .where(
                            Agent.enabled.is_(True),
                        )
                        .order_by(Agent.order)
                    )
                )
                .scalars()
                .all()
            )
            plan = _restore_plan(briefing.plan_json or {}, agents)
            if plan is None:
                routing_started = time.perf_counter()
                plan = await chief_agent.plan(
                    session,
                    briefing_id=briefing_id,
                    agents=agents,
                    ctx=ctx,
                    command=user_command,
                    mode=mode,
                    target_agent_id=target_agent_id,
                    history=history,
                    user_id=user_id,
                )
                if plan.routing_memory:
                    await obsidian_kb.export_memory(session, plan.routing_memory)
                briefing.plan_json = _serialize_plan(plan)
                briefing.checkpoint = "planned"
                route_payload = {
                    "internal_agent_id": plan.agent_ids[0] if plan.agent_ids else "aurora",
                    "selected_agent_ids": plan.agent_ids[:5],
                    "source": (
                        "semantic"
                        if any(item.reason == "semantic_fallback" for item in plan.selected_agents)
                        else "local"
                    ),
                    "objective": plan.objective,
                    "routing_ms": int((time.perf_counter() - routing_started) * 1000),
                }
                await briefing_jobs.append_event(session, briefing, "backend_routing_completed", route_payload)
                await session.commit()
                await broker.publish(briefing_id, "backend_routing_completed", route_payload)
            if target_agent_id and target_agent_id != "aurora" and not plan.selected_agents:
                raise ValueError(f"Agente não encontrado ou desativado: {target_agent_id}")
            selected_agents = [assignment.agent for assignment in plan.selected_agents]
            agent_names = {agent.id: agent.name for agent in selected_agents}
            logger.info(
                "briefing %s iniciado/retomado: mode=%s objective=%s agentes=%s conflicts=%s",
                briefing_id,
                mode,
                plan.objective,
                [agent.id for agent in selected_agents],
                plan.conflicts,
            )

            existing_messages = list(
                (
                    await session.execute(
                        select(BriefingMessage)
                        .where(BriefingMessage.briefing_id == briefing_id)
                        .order_by(BriefingMessage.order)
                    )
                ).scalars()
            )
            completed_agent_ids = {message.agent_id for message in existing_messages}
            remaining_assignments = [
                assignment for assignment in plan.selected_agents if assignment.agent.id not in completed_agent_ids
            ]
            turns = await _prepare_agent_turns(
                session,
                briefing_id=briefing_id,
                assignments=remaining_assignments,
                ctx=ctx,
                user_command=user_command,
                scoped=plan.scoped,
                chat=chat,
                history=history,
                user_id=user_id,
            )

            async def persist_result(
                agent: Agent,
                runtime: agent_runtime.RuntimeTurnResult,
            ) -> agent_registry.AgentResult:
                safe_result = await _persist_and_publish_turn(
                    session, briefing_id, agent, runtime.result, user_id=user_id
                )
                if runtime.execution_policy == "llm" or runtime.final_status == "failed":
                    await agent_runtime.record_outcome(
                        session,
                        briefing_id=briefing_id,
                        agent=agent,
                        objective=plan.objective,
                        runtime=runtime,
                        user_id=user_id,
                    )
                await performance.flush_to_db(session)
                await session.commit()
                logger.info(
                    "briefing %s: turno de %s concluído (status=%s runtime=%s attempts=%d)",
                    briefing_id,
                    agent.id,
                    safe_result.status,
                    runtime.final_status,
                    len(runtime.attempts),
                )
                return safe_result

            stream_raw: dict[str, str] = {}
            stream_visible: dict[str, str] = {}

            async def publish_stream_event(agent: Agent, event: str, payload: dict) -> None:
                # Streaming de token é reservado a uma conversa simples. Em
                # rodadas paralelas, evita concorrência na mesma AsyncSession.
                if not chat or len(turns) != 1:
                    return
                event_type: str | None = None
                safe_payload: dict = {"agent_id": agent.id}
                if event == "provider_selected":
                    event_type = "provider_selected"
                    safe_payload.update(
                        {
                            "provider": str(payload.get("provider") or ""),
                            "model": str(payload.get("model") or ""),
                        }
                    )
                elif event == "first_token":
                    event_type = "first_token_received"
                    safe_payload.update(
                        {
                            "provider": str(payload.get("provider") or ""),
                            "model": str(payload.get("model") or ""),
                            "first_token_ms": int(payload.get("first_token_ms") or 0),
                        }
                    )
                elif event == "delta":
                    raw = stream_raw.get(agent.id, "") + str(payload.get("text") or "")
                    stream_raw[agent.id] = raw
                    visible = _visible_stream_summary(raw)
                    previous = stream_visible.get(agent.id, "")
                    if not visible or (
                        len(visible) - len(previous) < 24 and not visible.endswith((".", "!", "?", ":", ";"))
                    ):
                        return
                    stream_visible[agent.id] = visible
                    event_type = "partial"
                    safe_payload["text"] = visible
                elif event == "complete":
                    visible = _visible_stream_summary(stream_raw.get(agent.id, ""))
                    if visible and visible != stream_visible.get(agent.id):
                        partial_payload = {"agent_id": agent.id, "text": visible}
                        current = await session.get(Briefing, briefing_id)
                        if current:
                            await briefing_jobs.append_event(session, current, "partial", partial_payload)
                            await session.commit()
                            await broker.publish(briefing_id, "partial", partial_payload)
                    event_type = "llm_response_completed"
                    safe_payload.update(
                        {
                            "provider": str(payload.get("provider") or ""),
                            "model": str(payload.get("model") or ""),
                            "duration_ms": int(payload.get("duration_ms") or 0),
                            "first_token_ms": int(payload.get("first_token_ms") or 0),
                            "input_tokens": payload.get("input_tokens"),
                            "output_tokens": payload.get("output_tokens"),
                        }
                    )
                elif event in {"routing_completed", "routing_failed"}:
                    event_type = "llm_diagnostics"
                    safe_payload.update(
                        {
                            "status": "error" if event == "routing_failed" else "completed",
                            "provider": str(payload.get("provider") or ""),
                            "model": str(payload.get("model") or ""),
                            "duration_ms": int(payload.get("duration_ms") or 0),
                            "first_token_ms": int(payload.get("first_token_ms") or 0),
                            "input_tokens": payload.get("input_tokens"),
                            "output_tokens": payload.get("output_tokens"),
                            "tokens_per_second": payload.get("tokens_per_second"),
                            "attempts": int(payload.get("attempts") or 0),
                            "fallbacks": [str(item)[:40] for item in payload.get("fallbacks", [])[:5]],
                            "status_code": payload.get("status_code"),
                            "strategy": str(payload.get("strategy") or "balanced"),
                            "context_chars": int(payload.get("context_chars") or 0),
                            "error_kind": str(payload.get("error_kind") or ""),
                            "error_message": str(payload.get("message") or "")[:240],
                            "retry_after": payload.get("retry_after"),
                        }
                    )
                elif event == "cache_hit":
                    event_type = "provider_selected"
                    safe_payload.update({"provider": "cache", "model": str(payload.get("model") or "")})

                if not event_type:
                    return
                current = await session.get(Briefing, briefing_id)
                if not current:
                    return
                await briefing_jobs.append_event(session, current, event_type, safe_payload)
                await session.commit()
                await broker.publish(briefing_id, event_type, safe_payload)

            new_results = await _run_agent_turns(
                turns,
                user_command,
                scoped=plan.scoped,
                chat=chat,
                history=history,
                parallel=_can_run_turns_parallel(plan),
                on_result=persist_result,
                on_stream_event=publish_stream_event,
            )
            order = {agent.id: index for index, agent in enumerate(selected_agents)}
            results = sorted(
                [_result_from_message(message) for message in existing_messages] + new_results,
                key=lambda result: order.get(result.agent_id, 10_000),
            )

            _log_suspicious_similarity(results, enabled=mode == "feedback")

            # O Chief decide se haverá consolidação. Rodadas direcionadas e
            # feedback retornam o controle ao Aurora sem falar pelos agentes.
            consolidation = briefing.consolidation if plan.consolidate else None
            if plan.consolidate and not consolidation:
                consolidation = await _consolidate(
                    results,
                    allow_llm=plan.estimated_llm_calls > 0,
                )
                briefing.consolidation = consolidation
                briefing.checkpoint = "consolidated"
                await performance.flush_to_db(session)
                await briefing_jobs.append_event(
                    session,
                    briefing,
                    "consolidation",
                    {"consolidation": consolidation},
                )
                await session.commit()
                await broker.publish(briefing_id, "consolidation", {"consolidation": consolidation})

            report = await session.get(Report, briefing.report_id) if briefing.report_id else None
            if report is None:
                report = _build_report(agent_names, results, consolidation)
                session.add(report)
                await session.flush()
                await obsidian_kb.export_report(report)
            briefing.status = "completed"
            briefing.checkpoint = "completed"
            briefing.consolidation = consolidation
            briefing.report_id = report.id
            briefing.finished_at = datetime.now(timezone.utc)
            briefing.lease_owner = None
            briefing.lease_expires_at = None
            briefing.heartbeat_at = None
            await briefing_jobs.append_event(
                session,
                briefing,
                "done",
                {"status": "completed", "report_id": report.id},
            )
            await session.commit()

            logger.info("briefing %s concluído (mode=%s)", briefing_id, mode)
            await broker.publish(briefing_id, "done", {"status": "completed", "report_id": report.id})
    except asyncio.CancelledError:
        await briefing_jobs.release(briefing_id, worker_id)
        raise
    except Exception as exc:  # noqa: BLE001
        error_type = type(exc).__name__
        logger.exception("briefing %s falhou (%s)", briefing_id, error_type)
        payload = {
            "message": "O briefing foi interrompido por uma falha interna.",
            "error_type": error_type,
        }
        async with db_module.SessionLocal() as session:
            briefing = await session.get(Briefing, briefing_id)
            if briefing and briefing.lease_owner == worker_id:
                briefing.status = "error"
                briefing.checkpoint = "error"
                briefing.error_type = error_type
                briefing.finished_at = datetime.now(timezone.utc)
                briefing.lease_owner = None
                briefing.lease_expires_at = None
                briefing.heartbeat_at = None
                await briefing_jobs.append_event(session, briefing, "error", payload)
                await session.commit()
        await broker.publish(briefing_id, "error", payload)
    finally:
        heartbeat_task.cancel()
        await asyncio.gather(heartbeat_task, return_exceptions=True)
