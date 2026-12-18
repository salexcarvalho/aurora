"""Falha de provider não pode virar prioridade do dia (Spec 04/13)."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

from app.services import agent_registry
from app.services.agent_registry import LLM_FAILURE_SUMMARY, AgentResult
from app.services.briefing import _consolidate


def _ok(agent_id: str, summary: str, status: str = "OK") -> AgentResult:
    return AgentResult(agent_id, status, summary, [])


def _failed(agent_id: str) -> AgentResult:
    """Exatamente o que `agent_registry` devolve quando o provider cai."""
    return AgentResult(agent_id, "Pendente", LLM_FAILURE_SUMMARY, [])


async def test_failed_agent_is_excluded_from_llm_digest():
    complete = AsyncMock(return_value="1. a\n2. b\n3. c")
    results = [
        _failed("farol"),
        _ok("lume", "Validar acessibilidade do MVP"),
        _ok("engrenagem", "Automatizar o briefing"),
    ]

    with (
        patch("app.services.briefing.llm.llm_enabled", return_value=True),
        patch("app.services.briefing.llm.complete", complete),
    ):
        await _consolidate(results)

    digest = complete.await_args.kwargs["user"]
    assert "farol" not in digest
    assert LLM_FAILURE_SUMMARY not in digest
    assert "lume" in digest and "engrenagem" in digest


async def test_failed_agent_is_excluded_from_deterministic_ranking():
    """Regressão do bug observado: 'Pendente' vencia o ranking sobre os 'OK'."""
    results = [
        _ok("lume", "Validar acessibilidade do MVP"),
        _failed("farol"),
        _ok("engrenagem", "Automatizar o briefing"),
    ]

    consolidation = await _consolidate(results, allow_llm=False)

    assert LLM_FAILURE_SUMMARY not in consolidation
    assert "Validar acessibilidade do MVP" in consolidation
    assert "Automatizar o briefing" in consolidation


async def test_real_critical_status_still_wins_the_ranking():
    """O filtro remove só falha de infra — achado crítico real continua no topo."""
    results = [
        _ok("lume", "Melhoria cosmética"),
        _failed("farol"),
        _ok("sentinela", "Segredo exposto em log", status="Crítico"),
    ]

    consolidation = await _consolidate(results, allow_llm=False)

    assert consolidation.splitlines()[0] == "1. Segredo exposto em log"


async def test_keeps_failures_when_every_agent_failed():
    """Sem este fallback a consolidação viria vazia e esconderia o incidente."""
    results = [_failed("farol"), _failed("alicerce")]

    consolidation = await _consolidate(results, allow_llm=False)

    assert LLM_FAILURE_SUMMARY in consolidation


async def test_falls_back_to_deterministic_when_llm_unavailable():
    results = [_ok("lume", "Validar acessibilidade"), _failed("farol")]

    with (
        patch("app.services.briefing.llm.llm_enabled", return_value=True),
        patch(
            "app.services.briefing.llm.complete",
            AsyncMock(side_effect=agent_registry.llm.LLMUnavailable("off")),
        ),
    ):
        consolidation = await _consolidate(results)

    assert "Validar acessibilidade" in consolidation
    assert LLM_FAILURE_SUMMARY not in consolidation
