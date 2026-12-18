from __future__ import annotations

from datetime import date

from app.models import Agent, Task
from app.services import chief_agent
from app.services.agent_registry import DayContext


def _agents():
    return [
        Agent(id="aurora", name="Aurora", role="Orquestrador", color="blue", enabled=True, order=0),
        Agent(id="bussola", name="Bússola", role="Prioridades", color="slate", enabled=True, order=1),
        Agent(id="pilar", name="Pilar", role="Arquitetura", color="red", enabled=True, order=2),
        Agent(id="eco", name="Eco", role="Redes", color="red-blue", enabled=True, order=3),
        Agent(id="engrenagem", name="Engrenagem", role="Automações", color="red-black", enabled=True, order=4),
    ]


def _ctx(*tasks: dict) -> DayContext:
    return DayContext(today="2026-06-11", open_tasks=list(tasks))


def test_chief_routes_eco_without_confusing_pilar_or_engrenagem():
    agents = _agents()
    objective = chief_agent.identify_objective(
        command="Aurora, acionar Eco",
        mode="full",
        target_agent_id=None,
        explicit_agent_ids=["aurora", "eco"],
    )
    selected, conflicts, scoped, consolidate = chief_agent.select_agents(
        agents=agents,
        ctx=_ctx(),
        objective=objective,
        mode="full",
        target_agent_id=None,
        explicit_agent_ids=["aurora", "eco"],
    )

    assert [item.agent.id for item in selected] == ["eco"]
    assert conflicts == []
    assert scoped is True
    assert consolidate is False


def test_chief_routes_engrenagem_without_falling_to_pilar():
    selected, *_ = chief_agent.select_agents(
        agents=_agents(),
        ctx=_ctx(),
        objective="targeted_agent_status",
        mode="full",
        target_agent_id=None,
        explicit_agent_ids=["aurora", "engrenagem"],
    )
    assert [item.agent.id for item in selected] == ["engrenagem"]


def test_chief_feedback_selects_only_agents_with_open_assigned_tasks_when_any_exist():
    selected, conflicts, scoped, consolidate = chief_agent.select_agents(
        agents=_agents(),
        ctx=_ctx(
            {"title": "Revisar prioridades", "priority": "medium", "assignee_agent_id": "bussola"},
            {"title": "Publicar campanha", "priority": "high", "assignee_agent_id": "eco"},
        ),
        objective="task_feedback",
        mode="feedback",
        target_agent_id=None,
        explicit_agent_ids=["aurora"],
    )

    assert [item.agent.id for item in selected] == ["eco", "bussola"]
    assert [item.task_count for item in selected] == [1, 1]
    assert conflicts == []
    assert scoped is True
    assert consolidate is False


def test_chief_daily_briefing_keeps_all_specialists_and_consolidates():
    selected, conflicts, scoped, consolidate = chief_agent.select_agents(
        agents=_agents(),
        ctx=_ctx(),
        objective="daily_briefing",
        mode="full",
        target_agent_id=None,
        explicit_agent_ids=["aurora"],
    )

    assert [item.agent.id for item in selected] == ["bussola", "pilar", "eco", "engrenagem"]
    assert conflicts == []
    assert scoped is True
    assert consolidate is True


def test_chief_budget_keeps_agents_visible_but_caps_llm_turns(monkeypatch):
    ctx = _ctx(
        {"title": "Publicar campanha", "priority": "high", "assignee_agent_id": "eco"},
        {"title": "Revisar arquitetura", "priority": "medium", "assignee_agent_id": "pilar"},
    )
    assignments, *_ = chief_agent.select_agents(
        agents=_agents(),
        ctx=ctx,
        objective="daily_briefing",
        mode="full",
        target_agent_id=None,
        explicit_agent_ids=["aurora"],
    )
    monkeypatch.setattr(chief_agent.settings, "briefing_max_llm_agent_calls", 1)

    budget, estimated = chief_agent.apply_llm_budget(assignments, ctx=ctx, command=None, objective="daily_briefing")

    assert len(assignments) == 4
    assert budget == estimated == 1
    assert sum(item.execution_policy == "llm" for item in assignments) == 1


def test_chief_budget_avoids_llm_without_relevant_context(monkeypatch):
    assignments, *_ = chief_agent.select_agents(
        agents=_agents(),
        ctx=_ctx(),
        objective="daily_briefing",
        mode="full",
        target_agent_id=None,
        explicit_agent_ids=["aurora"],
    )
    monkeypatch.setattr(chief_agent.settings, "briefing_max_llm_agent_calls", 8)
    _, estimated = chief_agent.apply_llm_budget(assignments, ctx=_ctx(), command=None, objective="daily_briefing")
    assert estimated == 0
    assert all(item.execution_policy == "deterministic" for item in assignments)


async def test_chief_plan_recovers_and_updates_memory(session_factory):
    agents = _agents()
    async with session_factory() as s:
        s.add_all(agents)
        s.add(
            Task(
                title="Publicar campanha",
                priority="high",
                status="open",
                assignee_agent_id="eco",
                start_date=date.today(),
                end_date=date.today(),
            )
        )
        await s.commit()

        plan = await chief_agent.plan(
            s,
            briefing_id="briefing-1",
            agents=agents,
            ctx=_ctx({"title": "Publicar campanha", "priority": "high", "assignee_agent_id": "eco"}),
            command="Aurora, dê um feedback",
            mode="feedback",
            target_agent_id=None,
            history=[],
            user_id="user-1",
        )
        await s.commit()

    assert plan.objective == "task_feedback"
    assert plan.agent_ids == ["eco"]
    assert plan.routing_memory is not None
    assert plan.routing_memory.source_type == "chief_plan"
