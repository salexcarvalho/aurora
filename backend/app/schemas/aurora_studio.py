"""Schemas do Estúdio de Prompt da Aurora (ADR 0027). Nenhum campo aciona execução."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

InputMode = Literal["text", "voice"]
Ide = Literal["orca", "vscode"]
# Quem entrega o prompt no VS Code: o host agent (abre a janela) ou a extensão da própria IDE (recebe o texto).
Delivery = Literal["host", "extension"]
RoundKind = Literal["initial", "revision", "corp_adapt"]
RoundStatus = Literal["running", "completed", "failed", "cancelled"]
FailureKind = Literal["quota", "auth", "timeout", "invalid_output", "error"]

INPUT_MAX_CHARS = 4000
INSTRUCTION_MAX_CHARS = 2000
PROMPT_MAX_CHARS = 7000
# O limite de produto (PROMPT_MAX_CHARS) é validado no serviço, para devolver `prompt_too_long` com `code`.
_PROMPT_BODY_MAX = 20_000


class StudioSessionCreate(BaseModel):
    input_text: str = Field(min_length=1, max_length=INPUT_MAX_CHARS)
    input_mode: InputMode = "text"
    project_id: str | None = Field(default=None, max_length=100)
    use_speckit: bool = False


class StudioRoundCreate(BaseModel):
    """`revision` (padrão) roda a squad inteira; `corp_adapt` (v2, D-08) só o Opus e exige `project_id` Corp."""

    instruction: str | None = Field(default=None, max_length=INSTRUCTION_MAX_CHARS)
    prompt_text: str | None = Field(default=None, max_length=_PROMPT_BODY_MAX)
    kind: Literal["revision", "corp_adapt"] = "revision"
    project_id: str | None = Field(default=None, max_length=100)


class StudioApprove(BaseModel):
    round_id: str = Field(min_length=1, max_length=100)
    prompt_text: str = Field(min_length=1, max_length=_PROMPT_BODY_MAX)


class StudioStarted(BaseModel):
    session_id: str
    round_id: str


class StudioRoundStarted(BaseModel):
    round_id: str


class StudioApproved(BaseModel):
    prompt_hash: str


class FindingItem(BaseModel):
    """Apontamento da squad: texto, papel de origem e, quando existir, a regra da rubrica Karpathy (`rubric_rule`)."""

    text: str
    role: str
    rubric_rule: str | None = None


class Findings(BaseModel):
    gaps: list[FindingItem] = Field(default_factory=list)
    risks: list[FindingItem] = Field(default_factory=list)
    open_questions: list[FindingItem] = Field(default_factory=list)


class ReviewerOut(BaseModel):
    role: str
    model: str
    ok: bool
    kind: str | None = None
    duration_ms: int = 0
    tokens_in: int = 0
    tokens_out: int = 0


class SkillMeta(BaseModel):
    name: str
    version: str
    hash: str


class RoundSummary(BaseModel):
    id: str
    round_no: int
    kind: RoundKind
    status: RoundStatus
    failure_kind: FailureKind | None = None
    prompt_hash: str | None = None
    duration_ms: int | None = None
    created_at: datetime
    finished_at: datetime | None = None


class RoundOut(RoundSummary):
    model_config = ConfigDict(from_attributes=True)

    session_id: str
    instruction: str | None = None
    prompt_text: str | None = None
    findings: Findings = Field(default_factory=Findings)
    reviewers: list[ReviewerOut] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    skill: SkillMeta | None = None
    use_speckit: bool = False
    failure_message: str | None = None


class ApprovedOut(BaseModel):
    round_id: str
    round_no: int
    prompt_hash: str
    approved_at: datetime


class StudioSessionSummary(BaseModel):
    id: str
    title: str
    status: str
    project_id: str | None = None
    rounds: int
    last_round_status: RoundStatus | None = None
    approved: bool
    created_at: datetime
    updated_at: datetime


class StudioSessionDetail(BaseModel):
    id: str
    title: str
    status: str
    project_id: str | None = None
    created_at: datetime
    updated_at: datetime
    rounds: list[RoundSummary]
    approved: ApprovedOut | None = None
    # Último lançamento confirmado (fase 3): `{ide, project_id, task_id, launch_hash, confirmed_at}`; nulo se não houve.
    launch: dict | None = None


# --------------------------------------------------------------------------- lançamento (fase 3)


class LaunchProject(BaseModel):
    """Projeto do catálogo com o que o painel precisa para escolher a IDE (nunca expõe `path`)."""

    id: str
    name: str
    group: str | None = None
    restricted: bool
    default_ide: Ide
    orca_available: bool
    orca_reason: str | None = None


class IdeOption(BaseModel):
    available: bool
    reason: str | None = None
    workspace: str | None = None


class LaunchIdes(BaseModel):
    orca: IdeOption
    vscode: IdeOption


class LaunchOptions(BaseModel):
    project: LaunchProject | None = None
    suggested_projects: list[LaunchProject] = Field(default_factory=list)
    projects: list[LaunchProject] = Field(default_factory=list)
    default_ide: Ide | None = None
    ides: LaunchIdes
    requires_us_id: bool = False
    us_candidates: list[dict] = Field(default_factory=list)
    execution_enabled: bool = False
    use_speckit: bool = False
    # O prompt aprovado já foi escrito no modo Corp (rodada gerada com projeto Corp ou `corp_adapt`).
    approved_corp: bool = False
    prompt_hash: str


class LaunchPreviewRequest(BaseModel):
    project_id: str = Field(min_length=1, max_length=100)
    ide: Ide
    new_worktree: bool = True
    use_speckit: bool = False
    us_id: int | None = Field(default=None, ge=1, le=99_999_999)
    use_workspace: bool = False


class LaunchPreviewBody(BaseModel):
    summary: str
    project: LaunchProject
    ide: Ide
    base_branch: str = ""
    branch_pattern: str = ""
    executor_model: str = ""
    prompt_hash: str
    prompt_len: int
    acceptance_criteria: list[str]
    prohibitions: list[str]
    use_speckit: bool
    warnings: list[str] = Field(default_factory=list)
    execution_enabled: bool
    command: str | None = None
    # VS Code (fase 4): `use_workspace`/`us_id` congelados na prévia; o texto do contexto nunca vai em `command`.
    use_workspace: bool = False
    us_id: int | None = None
    # Worktree nova no VS Code (v3): a branch exata (`aurora/estudio-*`) e a base vão na prévia; nada disso vai a log.
    new_worktree: bool = False


class LaunchPreview(BaseModel):
    preview: LaunchPreviewBody
    launch_hash: str
    # Sinal de capacidade: só backend com `delivery="extension"` devolve o campo; a extensão do VS Code recusa enviar
    # `confirmed: true` sem ele (um backend antigo ignoraria `delivery` e abriria o VS Code pelo host agent).
    delivery_supported: bool = True


class LaunchOrcaRequest(BaseModel):
    launch_hash: str = Field(min_length=8, max_length=64)


class LaunchVscodeRequest(BaseModel):
    launch_hash: str = Field(min_length=8, max_length=64)
    # Gesto humano explícito (botão "Aprovar e executar"); sem ele o lançamento é recusado (`approval_required`).
    confirmed: bool = False
    # `host` (padrão): fluxo atual, o host agent abre o VS Code. `extension`: a extensão da IDE entrega o texto na
    # janela atual; o backend valida tudo igual, não chama o host agent e devolve `launch_text`.
    delivery: Delivery = "host"


class LaunchVscodeOut(BaseModel):
    status: str
    launcher: str
    project_id: str
    target: str
    workspace: str | None = None
    reused: bool = False
    # Worktree nova (v3): branch criada/reaproveitada no host (nunca registrada em evento, log ou AuditLog).
    branch: str | None = None
    delivery: Delivery = "host"
    # Só com `delivery="extension"`: mensagem final (Corp já composta, no máximo PROMPT_MAX_CHARS). Nunca vai a
    # evento, AuditLog ou log; sai só para o cliente autenticado que já lê o prompt na rodada.
    launch_text: str | None = None


class LaunchOrcaOut(BaseModel):
    task_id: str
    packet_hash: str
    project_id: str
    branch: str
    reused: bool = False
