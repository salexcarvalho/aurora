from app.services import agent_quality
from app.services.agent_registry import AgentResult


def test_quality_gate_approves_structured_result():
    verdict = agent_quality.review_result(
        AgentResult("acervo", "OK", "Decisão registrada.", ["Atualizar documentação"])
    )
    assert verdict.approved is True
    assert verdict.reviewer_agent_id == "crivo"


def test_quality_gate_rejects_duplicate_actions():
    verdict = agent_quality.review_result(AgentResult("acervo", "OK", "Decisão registrada.", ["Revisar", "Revisar"]))
    assert verdict.approved is False
    assert "action_duplicate" in verdict.failed_criteria
