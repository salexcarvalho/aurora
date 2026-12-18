"""Quality gate determinístico dos resultados dos agentes.

O responsável é resolvido pelo manifesto (atualmente o agente de QA), mas a
validação não faz uma chamada LLM adicional. Isso mantém o gate previsível,
barato e disponível mesmo em modo degradado.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.config import get_settings
from app.services import agent_manifests
from app.services.agent_registry import NO_CONTENT_MESSAGE, AgentResult

settings = get_settings()


def reviewer_agent_id() -> str:
    return agent_manifests.quality_gate_agent_id()


@dataclass(frozen=True)
class QualityVerdict:
    approved: bool
    reviewer_agent_id: str
    failed_criteria: tuple[str, ...] = field(default_factory=tuple)


def review_result(result: AgentResult) -> QualityVerdict:
    failed: list[str] = []
    summary = (result.summary or "").strip()
    if not summary:
        failed.append("summary_empty")
    if len(summary) > settings.agent_summary_max_chars:
        failed.append("summary_too_long")
    if result.status not in {"OK", "Atenção", "Crítico", "Pendente"}:
        failed.append("status_invalid")
    if any(not str(action).strip() for action in result.suggested_actions):
        failed.append("action_empty")
    if any(len(str(action)) > settings.agent_action_max_chars for action in result.suggested_actions):
        failed.append("action_too_long")
    if len(set(result.suggested_actions)) != len(result.suggested_actions):
        failed.append("action_duplicate")
    manifest = agent_manifests.load_manifests().get(result.agent_id)
    if manifest and len(result.suggested_actions) > manifest.max_actions:
        failed.append("too_many_actions")
    return QualityVerdict(
        approved=not failed,
        reviewer_agent_id=reviewer_agent_id(),
        failed_criteria=tuple(failed),
    )


def review_batch(results: list[AgentResult], similarity) -> list[tuple[str, str, float]]:
    """Retorna sobreposições suspeitas; não altera resultados já validados."""
    candidates = [result for result in results if result.summary != NO_CONTENT_MESSAGE]
    overlaps: list[tuple[str, str, float]] = []
    for index, first in enumerate(candidates):
        for second in candidates[index + 1 :]:
            score = similarity(first.summary, second.summary)
            if score >= 0.8:
                overlaps.append((first.agent_id, second.agent_id, score))
    return overlaps
