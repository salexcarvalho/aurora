"""Gates humanos do catálogo da Aurora: `risk.human_gate` (capacidade) e `human_gates` (squad).

Squad/capacidade com gate força aprovação humana no plano. O gate mais restritivo vence e a
decisão passa pela política R0-R3 (`aurora_policy.gate_decision`): gate é R2 (precisa de aprovação
assinada); em projeto restrito, gate de escrita/publicação é negado para o modelo.

Somente planejamento: nada aqui executa ação.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.schemas.aurora_orchestrator import GateKind, GateRequirement, PlanStep, Squad
from app.services import aurora_policy

# Do mais restritivo ao menos restritivo: define a ordem dos passos de gate no plano.
GATE_ORDER: tuple[GateKind, ...] = ("always", "before_publish", "before_write", "squad")
MAX_LISTED_SOURCES = 3
DENIED_SUFFIX = " [negado pela política: repositório restrito é somente leitura]"


def _squad_sources(squad: Squad) -> list[str]:
    return [f"squad:{text}" for text in squad.human_gates]


def _capability_sources(squad: Squad, project_restricted: bool) -> dict[str, list[str]]:
    grouped: dict[str, list[str]] = {}
    for capability in squad.gated_capabilities:
        if capability.restricted and not project_restricted:
            continue
        grouped.setdefault(capability.gate, []).append(f"capability:{capability.id}")
    return grouped


def required_gates(squad: Squad, project_restricted: bool = False) -> list[GateRequirement]:
    """Gates exigidos pelo squad selecionado, do mais restritivo ao menos, resolvidos pela política R0-R3."""
    sources_by_gate = _capability_sources(squad, project_restricted)
    if squad.human_gates:
        sources_by_gate["squad"] = _squad_sources(squad)
    requirements: list[GateRequirement] = []
    for gate in GATE_ORDER:
        sources = sources_by_gate.get(gate)
        if not sources:
            continue
        decision = aurora_policy.gate_decision(gate, restricted_project=project_restricted)
        requirements.append(
            GateRequirement(
                gate=gate,
                sources=sorted(sources),
                risk=decision.risk.value,
                policy_decision=decision.decision,
                reason=decision.reason,
            )
        )
    return requirements


def _listed(sources: list[str]) -> str:
    shown = [source.split(":", 1)[1] for source in sources[:MAX_LISTED_SOURCES]]
    extra = len(sources) - len(shown)
    return ", ".join(shown) + (f" (+{extra})" if extra > 0 else "")


def gate_step(position: int, squad_id: str, requirement: GateRequirement, model: str) -> PlanStep:
    """Passo sensível que exige aprovação explícita para o gate (sempre `requires_approval=True`)."""
    denied = DENIED_SUFFIX if requirement.policy_decision == aurora_policy.DENY else ""
    return PlanStep(
        position=position,
        title=f"Gate humano ({requirement.gate}): {_listed(requirement.sources)}{denied}",
        kind="sensitive_action",
        model=model,
        squad_id=squad_id,
        sensitive=True,
        requires_approval=True,
        action_type=f"gate_{requirement.gate}",
    )


def denied_gates(selection: Mapping[str, Any] | None, project_restricted: bool = False) -> list[str]:
    """Gates do plano que a política NEGA, na ordem de `GATE_ORDER` (vazio = nada negado).

    Fail-closed: vale o `deny` gravado no plano OU a decisão recalculada agora (o projeto pode ter virado
    restrito depois do plano). Aprovação humana não reabilita gate negado: quem despacha consulta isto.
    """
    data = selection or {}
    restricted = project_restricted or bool(data.get("project_restricted"))
    denied: set[str] = set()
    for entry in data.get("gates") or []:
        gate = str(entry.get("gate", "")) if isinstance(entry, Mapping) else ""
        if gate not in GATE_ORDER:
            continue
        stored_denied = entry.get("policy_decision") == aurora_policy.DENY
        if stored_denied or aurora_policy.gate_decision(gate, restricted_project=restricted).denied:
            denied.add(gate)
    return [gate for gate in GATE_ORDER if gate in denied]


def denial_message(gates: list[str]) -> str:
    """Mensagem clara para recusa de aprovação/despacho por gate negado."""
    listed = ", ".join(gates)
    return (
        f"Política negou o plano (gate: {listed}): repositório restrito é somente leitura. "
        "A aprovação humana não reabilita ação negada."
    )
