from __future__ import annotations

import asyncio
import time

from app.models import Agent
from app.services import briefing, chief_agent
from app.services.agent_registry import AgentResult, DayContext


def _agent(agent_id: str, order: int) -> Agent:
    return Agent(
        id=agent_id,
        name=agent_id,
        role="Teste",
        color="blue",
        enabled=True,
        order=order,
    )


def _turns() -> list[briefing.AgentTurn]:
    return [
        briefing.AgentTurn(_agent("bussola", 1), DayContext(today="2026-06-11")),
        briefing.AgentTurn(_agent("pilar", 2), DayContext(today="2026-06-11")),
        briefing.AgentTurn(_agent("eco", 3), DayContext(today="2026-06-11")),
    ]


def test_parallel_policy_requires_independent_assignments():
    independent = chief_agent.ChiefPlan(
        objective="daily_briefing",
        selected_agents=[
            chief_agent.AgentAssignment(_agent("bussola", 1), reason="test", priority=1),
            chief_agent.AgentAssignment(_agent("pilar", 2), reason="test", priority=1),
        ],
    )
    dependent = chief_agent.ChiefPlan(
        objective="daily_briefing",
        selected_agents=[
            chief_agent.AgentAssignment(_agent("bussola", 1), reason="test", priority=1),
            chief_agent.AgentAssignment(
                _agent("pilar", 2),
                reason="test",
                priority=1,
                depends_on=("bussola",),
            ),
        ],
    )

    assert briefing._can_run_turns_parallel(independent) is True
    assert briefing._can_run_turns_parallel(dependent) is False


async def test_agent_turns_run_concurrently_and_return_agent_order(monkeypatch):
    active = 0
    max_active = 0

    async def fake_run(agent, ctx, user_command, *, scoped, chat=False, history=None, tool_context=""):
        nonlocal active, max_active
        active += 1
        max_active = max(max_active, active)
        await asyncio.sleep(0.05)
        active -= 1
        return AgentResult(agent.id, "OK", agent.id, [], duration_ms=50)

    monkeypatch.setattr(briefing, "_run_agent_resilient", fake_run)

    started = time.perf_counter()
    results = await briefing._run_agent_turns(
        _turns(),
        "bom dia",
        scoped=False,
        chat=False,
        history=[],
        parallel=True,
    )
    elapsed = time.perf_counter() - started

    assert max_active == 3
    assert elapsed < 0.12
    assert [result.agent_id for result in results] == ["bussola", "pilar", "eco"]


async def test_agent_turns_fall_back_to_sequential_when_parallel_disabled(monkeypatch):
    active = 0
    max_active = 0

    async def fake_run(agent, ctx, user_command, *, scoped, chat=False, history=None, tool_context=""):
        nonlocal active, max_active
        active += 1
        max_active = max(max_active, active)
        await asyncio.sleep(0.01)
        active -= 1
        return AgentResult(agent.id, "OK", agent.id, [], duration_ms=10)

    monkeypatch.setattr(briefing, "_run_agent_resilient", fake_run)

    results = await briefing._run_agent_turns(
        _turns(),
        "bom dia",
        scoped=False,
        chat=False,
        history=[],
        parallel=False,
    )

    assert max_active == 1
    assert [result.agent_id for result in results] == ["bussola", "pilar", "eco"]


async def test_agent_turn_timeout_returns_fallback(monkeypatch):
    from app.services import agent_registry

    async def slow_run_agent(**kwargs):
        await asyncio.sleep(0.05)
        return AgentResult(kwargs["agent_id"], "OK", "tarde demais", [])

    monkeypatch.setattr(briefing._settings, "agent_turn_timeout_seconds", 0.01)
    monkeypatch.setattr(agent_registry, "run_agent", slow_run_agent)

    result = await briefing._run_agent_resilient(
        _agent("acervo", 1),
        DayContext(today="2026-06-11"),
        "bom dia",
        scoped=False,
    )

    assert result.status == "Pendente"
    assert result.error_type == "TimeoutError"
