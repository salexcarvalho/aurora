"""Schemas do núcleo orquestrador Aurora (planejamento e aprovação; sem execução)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

MODEL_ORCHESTRATOR = "claude-opus-5-5"
MODEL_SUBAGENT = "claude-sonnet-5-5"
MODEL_MECHANICAL = "claude-haiku-5-5"

ModelId = Literal["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"]
StepKind = Literal[
    "routing",
    "synthesis",
    "conflict_resolution",
    "mechanical",
    "analysis",
    "architecture",
    "review_final",
    "sensitive_action",
    "human_triage",
]
PlanStatus = Literal["pending_approval", "approved", "rejected"]
ApprovalStatus = Literal["pending", "approved", "rejected"]

ORCHESTRATOR_KINDS = frozenset({"routing", "synthesis", "conflict_resolution"})
HAIKU_FORBIDDEN_KINDS = frozenset({"architecture", "review_final", "sensitive_action"})


class Capability(BaseModel):
    id: str
    label: str
    keywords: list[str] = Field(default_factory=list)


GateKind = Literal["before_write", "before_publish", "always", "squad"]


class CapabilityGate(BaseModel):
    """Capacidade do catálogo com `human_gate` diferente de `none`."""

    id: str
    gate: Literal["before_write", "before_publish", "always"]
    risk_level: str | None = None
    restricted: bool = False  # só vale em projeto Corp restrito (restricted_extensions)


class GateRequirement(BaseModel):
    """Aprovação humana exigida por um gate de squad/capacidade (resolvida pela política R0-R3)."""

    gate: GateKind
    sources: list[str]
    risk: str
    policy_decision: str
    reason: str


class Squad(BaseModel):
    id: str
    name: str
    description: str = ""
    domains: list[str]
    capabilities: list[Capability] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    restricted: bool = False
    scope: str = "general"
    external_context: bool = False
    sensitive_actions: list[str] = Field(default_factory=list)
    enabled: bool = True
    lead: str | None = None
    human_gates: list[str] = Field(default_factory=list)
    gated_capabilities: list[CapabilityGate] = Field(default_factory=list)

    @property
    def is_restricted(self) -> bool:
        return self.restricted or self.scope == "corp"


def validate_step_model(kind: str, model: str | None, sensitive: bool, requires_approval: bool) -> None:
    """Regras de modelo por etapa. Levanta ValueError se violadas."""
    if kind == "human_triage":
        if model is not None:
            raise ValueError("etapa de triagem humana não usa modelo")
        return
    if model is None:
        raise ValueError("modelo obrigatório para etapa automatizada")
    if kind in ORCHESTRATOR_KINDS:
        if model != MODEL_ORCHESTRATOR:
            raise ValueError(f"etapa '{kind}' exige o modelo da orquestradora ({MODEL_ORCHESTRATOR})")
    elif model == MODEL_ORCHESTRATOR:
        raise ValueError("opus é exclusivo da orquestradora Aurora")
    if model == MODEL_MECHANICAL and (kind != "mechanical" or sensitive):
        raise ValueError("haiku só é permitido em etapa mecânica de baixo risco")
    if kind in HAIKU_FORBIDDEN_KINDS and model == MODEL_MECHANICAL:
        raise ValueError(f"haiku proibido em etapa '{kind}'")
    if (sensitive or kind == "sensitive_action") and not requires_approval:
        raise ValueError("etapa sensível exige requires_approval=True")


class PlanStep(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    position: int
    title: str
    kind: StepKind
    model: ModelId | None = None
    squad_id: str | None = None
    sensitive: bool = False
    requires_approval: bool = False
    action_type: str | None = None
    status: Literal["planned"] = "planned"

    @model_validator(mode="after")
    def _check_model_policy(self) -> "PlanStep":
        validate_step_model(self.kind, self.model, self.sensitive, self.requires_approval)
        return self


class RankedSquad(BaseModel):
    squad_id: str
    name: str
    score: float
    reasons: list[str]


class ExcludedSquad(BaseModel):
    squad_id: str
    reason: str


class SelectionResult(BaseModel):
    domain: str | None
    domain_scores: dict[str, int]
    intent: str
    sensitive_actions: list[str]
    project_restricted: bool
    ranking: list[RankedSquad]
    excluded: list[ExcludedSquad]
    selected_squad_id: str | None
    confidence: float
    human_fallback: bool
    fallback_reason: str | None = None
    gates: list[GateRequirement] = Field(default_factory=list)
    criteria: dict[str, float | int | str]
    catalog_version: str


class SelectionRequest(BaseModel):
    request_text: str = Field(min_length=3, max_length=4000)
    project_id: str | None = None


class SquadListOut(BaseModel):
    catalog_version: str
    squads: list[Squad]


class CatalogReloadOut(BaseModel):
    catalog_version: str
    squads: int


class ApprovalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    status: ApprovalStatus
    requested_by: str | None
    decided_by: str | None
    decision_note: str | None
    requested_at: datetime
    decided_at: datetime | None
    audit_trail: list[dict]


class PlanOut(BaseModel):
    id: str
    request_id: str
    status: PlanStatus
    request_text: str
    project_id: str | None
    project_restricted: bool
    squad_id: str | None
    human_fallback: bool
    catalog_version: str
    selection: SelectionResult
    steps: list[PlanStep]
    approval: ApprovalOut
    created_at: datetime
    # V3: preenchidos só na resposta da aprovação quando a Aurora despachou uma execução no Orca.
    run_id: str | None = None
    run_state: str | None = None
    # V5: preenchidos só quando o plano aprovado era um push de branch.
    push_ok: bool | None = None
    push_reason: str | None = None


class ApprovalDecision(BaseModel):
    decision: Literal["approved", "rejected"]
    note: str = Field(default="", max_length=1000)
