"""Schemas da sessão persistente orquestrada (Opus). Nenhum campo aciona execução."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

SessionStatus = Literal["active", "paused", "closed"]
ContextKind = Literal["goal", "fact", "constraint", "note"]
DecisionStatus = Literal["proposed", "accepted", "rejected", "superseded"]
TaskStatus = Literal["pending_approval", "ready", "in_progress", "handed_off", "done", "failed", "blocked"]
Risk = Literal["low", "medium", "high"]
SensitiveAction = Literal["push", "merge", "deploy", "delete", "open_pr", "external"]
ArtifactKind = Literal["commit", "file", "pr_draft", "report", "link"]
ExecutorModel = Literal["claude-sonnet-5-5", "claude-haiku-5-5", "claude-opus-5-5"]
TaskDecision = Literal["approved", "rejected"]
TaskOutcome = Literal["done", "failed", "blocked"]

_TEXT = 8000
_LINE = 1000


def _clean_items(items: list[str]) -> list[str]:
    cleaned = [item.strip() for item in items if item and item.strip()]
    if any(len(item) > _LINE for item in cleaned):
        raise ValueError(f"item excede {_LINE} caracteres")
    return cleaned


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class SessionCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    project_id: str | None = Field(default=None, max_length=100)


class SessionStatusUpdate(BaseModel):
    status: Literal["active", "paused", "closed"]


class ContextCreate(BaseModel):
    kind: ContextKind
    content: str = Field(min_length=1, max_length=_TEXT)


class DecisionCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    rationale: str = Field(default="", max_length=_TEXT)
    alternatives: list[str] = Field(default_factory=list, max_length=20)
    status: DecisionStatus = "proposed"

    @field_validator("alternatives")
    @classmethod
    def clean_alternatives(cls, value: list[str]) -> list[str]:
        return _clean_items(value)


class TaskCreate(BaseModel):
    objective: str = Field(min_length=1, max_length=_TEXT)
    minimal_context: str = Field(default="", max_length=_TEXT)
    limits: list[str] = Field(default_factory=list, max_length=30)
    acceptance_criteria: list[str] = Field(min_length=1, max_length=30)
    worktree: str | None = Field(default=None, max_length=300)
    executor_model: ExecutorModel | None = None
    risk: Risk = "medium"
    mechanical: bool = False
    sensitive_actions: list[SensitiveAction] = Field(default_factory=list)

    @field_validator("limits", "acceptance_criteria")
    @classmethod
    def clean_lists(cls, value: list[str]) -> list[str]:
        return _clean_items(value)

    @field_validator("acceptance_criteria")
    @classmethod
    def at_least_one_criterion(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("informe ao menos um critério de aceite")
        return value


class TaskDecisionIn(BaseModel):
    decision: TaskDecision
    note: str = Field(default="", max_length=2000)


class TaskCompleteIn(BaseModel):
    outcome: TaskOutcome
    note: str = Field(default="", max_length=2000)


class ArtifactCreate(BaseModel):
    task_id: str | None = None
    kind: ArtifactKind
    label: str = Field(min_length=1, max_length=200)
    uri: str = Field(min_length=1, max_length=1000)


class HandoffCreate(BaseModel):
    from_role: str = Field(default="executor", min_length=1, max_length=60)
    to_role: str = Field(default="orchestrator", min_length=1, max_length=60)
    summary: str = Field(min_length=1, max_length=_TEXT)
    next_steps: list[str] = Field(default_factory=list, max_length=30)
    artifacts: list[ArtifactCreate] = Field(default_factory=list, max_length=50)

    @field_validator("next_steps")
    @classmethod
    def clean_steps(cls, value: list[str]) -> list[str]:
        return _clean_items(value)


class ResumeRequest(BaseModel):
    suggest: bool = False


class SessionOut(_Out):
    id: str
    title: str
    project_id: str | None
    orchestrator_model: str
    status: str
    owner_user_id: str | None
    # Sessão do Estúdio de Prompt (tem rodadas em `aurora_studio_rounds`); só a listagem preenche (v2, D-09).
    studio: bool = False
    created_at: datetime
    updated_at: datetime


class ContextOut(_Out):
    id: str
    kind: str
    content: str
    active: bool
    created_at: datetime


class DecisionOut(_Out):
    id: str
    title: str
    rationale: str
    alternatives: list[str]
    status: str
    created_at: datetime


class TaskOut(_Out):
    id: str
    session_id: str
    objective: str
    minimal_context: str
    limits: list[str]
    acceptance_criteria: list[str]
    worktree: str | None
    executor_model: str
    risk: str
    mechanical: bool
    sensitive_actions: list[str]
    status: str
    created_at: datetime
    updated_at: datetime


class ArtifactOut(_Out):
    id: str
    task_id: str | None
    kind: str
    label: str
    uri: str
    created_at: datetime


class HandoffOut(_Out):
    id: str
    task_id: str
    from_role: str
    to_role: str
    summary: str
    artifacts: list[dict[str, Any]]
    next_steps: list[str]
    created_at: datetime


class TaskRunOut(_Out):
    """Run do Orca ligado a uma tarefa (estado espelhado do host; sem conteúdo de terminal)."""

    id: str
    session_task_id: str | None
    state: str
    branch: str
    worktree_path: str | None
    pr_url: str | None
    created_at: datetime
    finished_at: datetime | None


class ExecuteApprovalOut(BaseModel):
    """Aprovação humana de uso único para executar ESTE pacote (enviar em `X-Aurora-Approval`)."""

    task_id: str
    packet_hash: str
    approval_token: str
    header: str
    expires_at: datetime


class ExecuteOut(BaseModel):
    task: TaskOut
    run: TaskRunOut


class EventOut(_Out):
    id: int
    type: str
    payload: dict[str, Any]
    actor: str
    created_at: datetime


class SessionDetail(SessionOut):
    context: list[ContextOut]
    decisions: list[DecisionOut]
    tasks: list[TaskOut]
    handoffs: list[HandoffOut]
    artifacts: list[ArtifactOut]
    runs: list[TaskRunOut] = Field(default_factory=list)


class Suggestion(BaseModel):
    requested: bool = False
    model: str | None = None
    text: str | None = None
    error: str | None = None


class ResumeOut(BaseModel):
    session: SessionOut
    active_context: list[ContextOut]
    tasks_by_status: dict[str, list[TaskOut]]
    decisions: list[DecisionOut]
    recent_handoffs: list[HandoffOut]
    artifacts: list[ArtifactOut]
    runs: list[TaskRunOut] = Field(default_factory=list)
    suggestion: Suggestion


class DispatchPacket(BaseModel):
    task_id: str
    session_id: str
    orchestrator_model: str
    executor_model: str
    objective: str
    minimal_context: str
    limits: list[str]
    acceptance_criteria: list[str]
    worktree: str | None
    risk: str
    sensitive_actions: list[str]
    approval: Literal["not_required", "approved"]
    forbidden_actions: list[str]
    rules: list[str]
    executes_automatically: Literal[False] = False
    packet_hash: str
