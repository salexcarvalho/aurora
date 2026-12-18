"""Schemas Pydantic (request/response) — ver docs/specs/02-api-contracts.md."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Priority = Literal["high", "medium", "low"]
ProjectStatus = Literal["active", "planning", "idea", "mvp"]
TaskStatus = Literal["open", "done"]
AgentStatus = Literal["OK", "Atenção", "Crítico", "Pendente"]
MemoryType = Literal["short_term", "working", "long_term", "project", "user", "agent"]
MemoryScope = Literal["agent", "global", "user", "project"]


# ---- Agents ----
class AgentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    role: str
    color: str
    enabled: bool
    order: int


# ---- Auth ----
class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    email: str
    name: str
    active: bool
    permissions: list[str] = Field(default_factory=list)


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=1024)


class BootstrapRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=8, max_length=1024)
    name: str = Field(default="Owner", max_length=120)
    bootstrap_token: str | None = Field(default=None, max_length=512)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut


# ---- Projects ----
class ProjectCreate(BaseModel):
    name: str
    priority: Priority = "medium"
    status: ProjectStatus = "active"
    next_action: str | None = None


class ProjectUpdate(BaseModel):
    priority: Priority | None = None
    status: ProjectStatus | None = None
    next_action: str | None = None


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    priority: str
    status: str
    next_action: str | None = None
    # Catálogo Aurora v1 (aditivo; defaults mantêm compatibilidade).
    path: str | None = None
    aliases: list[str] = Field(default_factory=list)
    remote: str | None = None
    provider: str | None = None
    default_branch: str | None = None
    test_cmd: str | None = None
    lint_cmd: str | None = None
    risk: str = "normal"
    orca_repo: str | None = None
    project_group: str | None = None
    # Descoberta pelo disco (aditivo): `disk_status` é de disco, `status` é de negócio.
    disk_status: str | None = None
    discovered_source: str | None = None
    last_seen_at: datetime | None = None
    git_branch: str | None = None
    last_commit_at: datetime | None = None
    git: dict | None = None
    git_error: str | None = None


class ProjectSyncOut(BaseModel):
    """Resumo da sincronização de projetos com o disco (`POST /api/projects/sync`)."""

    status: str
    trigger: str
    reason: str | None = None
    repos_total: int = 0
    novos: int = 0
    atualizados: int = 0
    ausentes: int = 0
    voltaram: int = 0
    worktrees: int = 0
    orfas: int = 0
    total: int = 0
    truncated: bool = False
    elapsed_ms: int = 0
    roots: dict[str, dict] = Field(default_factory=dict)
    novos_nomes: list[str] = Field(default_factory=list)
    ausentes_nomes: list[str] = Field(default_factory=list)
    novos_restritos: int = 0
    ausentes_restritos: int = 0


class LocalProjectOut(BaseModel):
    id: str
    name: str
    root: str
    relative_path: str
    project_type: str
    branch: str | None = None
    modified_at: datetime
    technologies: list[str] = Field(default_factory=list)
    documentation: str | None = None


class LocalProjectCatalogOut(BaseModel):
    roots: list[str] = Field(default_factory=list)
    projects: list[LocalProjectOut] = Field(default_factory=list)


class LocalProjectSummaryOut(BaseModel):
    project: LocalProjectOut
    summary: str
    summary_source: Literal["documentation", "metadata"]


class OpenLocalProjectRequest(BaseModel):
    confirmed: bool = False


# ---- Tasks ----
class TaskCreate(BaseModel):
    project_id: str | None = None
    project_name: str | None = None
    title: str
    description: str = ""
    start_date: date | None = None
    end_date: date | None = None
    requester_user_id: str | None = None
    assignee_user_id: str | None = None
    assignee_agent_id: str | None = None
    priority: Priority = "medium"


class TaskUpdate(BaseModel):
    title: str | None = None
    description: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    project_id: str | None = None
    project_name: str | None = None
    requester_user_id: str | None = None
    assignee_user_id: str | None = None
    assignee_agent_id: str | None = None
    priority: Priority | None = None
    status: TaskStatus | None = None


class TaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    project_id: str | None = None
    project_name: str | None = None
    title: str
    description: str = ""
    start_date: date
    end_date: date
    requester_user_id: str | None = None
    assignee_user_id: str | None = None
    assignee_agent_id: str | None = None
    priority: str
    status: str


# ---- Memories ----
class MemoryCreate(BaseModel):
    agent_id: str | None = None
    project_id: str | None = None
    memory_type: MemoryType = "agent"
    scope: MemoryScope = "agent"
    content: str = Field(min_length=2, max_length=2000)
    tags: list[str] = Field(default_factory=list)
    importance: int = Field(default=3, ge=1, le=5)
    source_type: str | None = None
    source_id: str | None = None


class MemoryUpdate(BaseModel):
    agent_id: str | None = None
    project_id: str | None = None
    memory_type: MemoryType | None = None
    scope: MemoryScope | None = None
    content: str | None = Field(default=None, min_length=2, max_length=2000)
    tags: list[str] | None = None
    importance: int | None = Field(default=None, ge=1, le=5)
    active: bool | None = None


class MemoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    agent_id: str | None = None
    project_id: str | None = None
    user_id: str | None = None
    memory_type: str = "agent"
    scope: str
    content: str
    summary: str | None = None
    tags: list[str] = Field(default_factory=list)
    importance: int
    active: bool
    source_type: str | None = None
    source_id: str | None = None
    tokens_estimate: int = 0
    access_count: int = 0
    compressed_count: int = 0
    last_accessed_at: datetime | None = None
    expires_at: datetime | None = None
    created_by_user_id: str | None = None
    created_at: datetime
    updated_at: datetime


class MemoryRetrieveRequest(BaseModel):
    agent_id: str | None = None
    query: str = ""
    limit: int = Field(default=8, ge=1, le=24)


class MemoryRetrieveOut(BaseModel):
    memory_type: str
    scope: str
    content: str
    summary: str
    importance: int
    score: float
    source_type: str | None = None
    source_id: str | None = None


class MemoryCompressionOut(BaseModel):
    scanned: int
    compressed: int
    deduplicated: int


# ---- Briefing ----
class HistoryLine(BaseModel):
    role: Literal["user", "agent"]
    text: str = Field(max_length=500)


class BriefingRunRequest(BaseModel):
    command: str | None = None
    target_agent_id: str | None = None
    # "full" = protocolo completo com consolidação; "feedback" = rodada coletiva
    # em que cada agente relata apenas as próprias tarefas, sem consolidação;
    # "chat" = conversa direcionada com o agente ativo (sem relatório de tarefas).
    mode: Literal["full", "feedback", "chat"] = "full"
    # Memória de curto prazo da conversa (últimas trocas), usada apenas no chat.
    history: list[HistoryLine] = Field(default_factory=list, max_length=8)


class BriefingRunResponse(BaseModel):
    briefing_id: str
    status: str


class BriefingMessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    agent_id: str
    order: int
    status: AgentStatus
    summary: str
    suggested_actions: list[str] = Field(default_factory=list)
    duration_ms: int | None = None
    error_type: str | None = None


class BriefingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    user_id: str | None = None
    status: str
    mode: Literal["full", "feedback", "chat"] = "full"
    checkpoint: str = "queued"
    attempt_count: int = 0
    last_event_sequence: int = 0
    error_type: str | None = None
    user_command: str | None = None
    consolidation: str | None = None
    report_id: str | None = None
    messages: list[BriefingMessageOut] = Field(default_factory=list)


class BriefingSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    status: str
    mode: Literal["full", "feedback", "chat"] = "full"
    checkpoint: str = "queued"
    attempt_count: int = 0
    error_type: str | None = None
    started_at: datetime
    finished_at: datetime | None = None


# ---- Reports ----
class ReportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    kind: str
    date: date
    markdown: str
    path: str | None = None


# ---- Prompts ----
class PromptRequest(BaseModel):
    contexto: str
    objetivo: str
    arquivos: list[str] = Field(default_factory=list)
    regras: list[str] = Field(default_factory=list)
    plano: str | None = None
    criterios_aceite: str | None = None
    testes: str | None = None
    como_validar: str | None = None


class PromptResponse(BaseModel):
    prompt: str


# ---- Knowledge / Obsidian ----
KnowledgeKind = Literal[
    "Projects",
    "Clients",
    "Meetings",
    "Knowledge",
    "Automations",
    "Prompts",
    "Reports",
    "Agents",
    "Memories",
]


class KnowledgeVaultStatus(BaseModel):
    enabled: bool
    path: str
    folders: list[str]
    notes: int


class ExternalKnowledgeVaultStatus(BaseModel):
    configured: bool
    available: bool
    read_only: bool = True
    name: str | None = None
    notes: int = 0
    truncated: bool = False
    message: str


class ExternalKnowledgeSearchOut(BaseModel):
    path: str
    title: str
    summary: str
    tags: list[str] = Field(default_factory=list)
    score: float
    modified_at: str


class KnowledgeNoteCreate(BaseModel):
    kind: KnowledgeKind = "Knowledge"
    title: str = Field(min_length=1, max_length=160)
    body: str = ""
    agent_id: str | None = None
    project_id: str | None = None
    tags: list[str] = Field(default_factory=list)
    metadata: dict = Field(default_factory=dict)


class KnowledgeNoteUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=160)
    body: str | None = None
    tags: list[str] | None = None
    metadata: dict | None = None


class KnowledgeNoteOut(BaseModel):
    path: str
    kind: str
    title: str
    body: str
    frontmatter: dict = Field(default_factory=dict)
    backlinks: list[str] = Field(default_factory=list)
    summary: str | None = None


class KnowledgeSearchOut(BaseModel):
    path: str
    kind: str
    title: str
    summary: str
    score: float
    frontmatter: dict = Field(default_factory=dict)


class KnowledgeBacklinkRequest(BaseModel):
    target_path: str
    label: str | None = None


class KnowledgeSummaryOut(BaseModel):
    path: str
    summary: str


class KnowledgeSyncOut(BaseModel):
    exported: int
    imported: int
    updated: int
    skipped: int
    path: str


# ---- Voice / TTS ----
class TTSRequest(BaseModel):
    text: str = Field(min_length=1, max_length=1200)
    agent_id: str = Field(
        default="aurora",
        min_length=1,
        max_length=80,
        pattern=r"^[a-z0-9][a-z0-9-]*$",
    )

    @field_validator("text")
    @classmethod
    def _text_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("O texto não pode ser só espaços.")
        return value


class VoiceProfileOut(BaseModel):
    agent_id: str
    voice: str
    rate: str
    pitch: str


class TTSEngineOut(BaseModel):
    engine: str
    healthy: bool
    voice: str


class TTSStatusOut(BaseModel):
    enabled: bool
    engine: str
    default_voice: str
    profiles: list[VoiceProfileOut]
    cache_entries: int
    problems: list[str]
    primary: TTSEngineOut
    fallback: TTSEngineOut


class STTGPUOut(BaseModel):
    name: str
    vram_total_mb: int
    vram_used_mb: int | None = None


class STTStatusOut(BaseModel):
    enabled: bool
    available: bool
    engine: Literal["faster-whisper", "unavailable"]
    model: str
    device: str
    device_requested: str = "auto"
    compute_type: str
    gpu: STTGPUOut | None = None
    avg_transcribe_ms: float | None = None
    transcribe_samples: int = 0
    fallback_reason: str | None = None
    language: str
    model_loaded: bool
    max_audio_bytes: int
    max_concurrency: int
    problems: list[str]


class STTTranscriptionOut(BaseModel):
    text: str
    language: str
    duration_seconds: float


# ---- AI providers ----
AIProviderName = Literal["openai", "openrouter", "anthropic", "nvidia", "compatible"]


class AIProviderUpsert(BaseModel):
    display_name: str = Field(min_length=1, max_length=120)
    base_url: str = Field(min_length=8, max_length=500)
    api_key: str | None = Field(default=None, min_length=8, max_length=500)
    clear_api_key: bool = False
    enabled: bool = False
    is_primary: bool = False
    priority: int = Field(default=100, ge=0, le=1000)
    chief_model: str = Field(min_length=1, max_length=200, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]*$")
    agent_model: str = Field(min_length=1, max_length=200, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]*$")
    consolidation_model: str = Field(min_length=1, max_length=200, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]*$")
    timeout_seconds: float = Field(default=60, ge=1, le=300)
    max_attempts: int = Field(default=2, ge=1, le=5)
    max_output_tokens: int = Field(default=4096, ge=16, le=131072)
    input_cost_per_million: float | None = Field(default=None, ge=0)
    output_cost_per_million: float | None = Field(default=None, ge=0)
    monthly_budget_usd: float | None = Field(default=None, ge=0)


class AIProviderOut(BaseModel):
    provider: AIProviderName
    display_name: str
    base_url: str
    enabled: bool
    is_primary: bool
    priority: int
    chief_model: str
    agent_model: str
    consolidation_model: str
    timeout_seconds: float
    max_attempts: int
    max_output_tokens: int
    input_cost_per_million: float | None
    output_cost_per_million: float | None
    monthly_budget_usd: float | None
    month_spend_usd: float = 0
    credential_configured: bool
    credential_hint: str | None
    credential_source: Literal["database", "environment", "none"]
    config_error: str | None = None
    circuit_open: bool = False
    circuit_retry_in_seconds: float = 0


class AIProviderProbeOut(BaseModel):
    ok: bool
    provider: AIProviderName
    model: str
    latency_ms: int
    error_kind: str | None = None
    message: str


# ---- Personal integrations ----
IntegrationProvider = Literal["google", "microsoft", "outlook-web"]
IntegrationCapability = Literal["mail", "calendar", "both"]
EmailBucket = Literal["acao", "info", "ruido"]


class OAuthStartRequest(BaseModel):
    capability: IntegrationCapability = "mail"


class OAuthStartOut(BaseModel):
    authorization_url: str


class IntegrationAccountUpdate(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=160)
    color: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    ai_triage_enabled: bool | None = None
    sync_interval_minutes: int | None = Field(default=None, ge=5, le=1440)


class IntegrationAccountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    provider: IntegrationProvider
    email: str
    display_name: str
    color: str
    capabilities_json: list[str] = Field(default_factory=list)
    status: str
    error_code: str | None = None
    error_message: str | None = None
    ai_triage_enabled: bool
    sync_interval_minutes: int
    last_sync_at: datetime | None = None
    next_sync_at: datetime | None = None


class IntegrationSyncOut(BaseModel):
    account_id: str
    status: str
    messages: int = 0
    events: int = 0
    error_code: str | None = None
    message: str


class EmailMessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    account_id: str
    sender_name: str
    sender_address: str
    subject: str
    received_at: datetime
    snippet: str
    is_read: bool
    bucket: EmailBucket | None = None
    summary: str | None = None
    triage_source: str | None = None
    resolved_at: datetime | None = None


class EmailResolveRequest(BaseModel):
    resolved: bool = True


class CalendarEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    account_id: str
    calendar_name: str
    calendar_color: str
    title: str
    location: str | None = None
    starts_at: datetime
    ends_at: datetime
    all_day: bool
    status: str
    web_url: str | None = None


class NewsTopicCreate(BaseModel):
    query: str = Field(min_length=2, max_length=200)
    display_name: str | None = Field(default=None, max_length=120)
    language: str = Field(default="pt-BR", max_length=16)
    region: str = Field(default="BR", min_length=2, max_length=8)
    color: str = Field(default="#a78bfa", pattern=r"^#[0-9A-Fa-f]{6}$")
    max_headlines: int = Field(default=5, ge=1, le=20)


class NewsTopicOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    query: str
    display_name: str
    language: str
    region: str
    color: str
    enabled: bool
    max_headlines: int
    last_sync_at: datetime | None = None


class NewsItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    topic_id: str
    title: str
    source: str
    url: str
    published_at: datetime | None = None


class PersonalSettingsUpdate(BaseModel):
    timezone: str = Field(default="America/Sao_Paulo", min_length=1, max_length=80)
    weather_city: str | None = Field(default=None, max_length=160)
    digest_auto: bool = True
    digest_speak: bool = True
    digest_length: Literal["short", "medium"] = "short"


class PersonalSettingsOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    timezone: str
    weather_city: str | None = None
    digest_auto: bool
    digest_speak: bool
    digest_length: Literal["short", "medium"]


class DigestRequest(BaseModel):
    force: bool = False


class DigestOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    digest_date: date
    content: str
    source: Literal["ai", "local"]
    created_at: datetime


# ---- Squads ----
SquadRunStatus = Literal["queued", "running", "waiting_approval", "completed", "error", "cancelled"]
SquadStepStatus = Literal["pending", "running", "completed", "error", "skipped"]


class SquadStepDefinitionOut(BaseModel):
    id: str
    title: str
    agent_id: str
    checkpoint_after: bool
    max_attempts: int


class SquadDefinitionOut(BaseModel):
    id: str
    version: int
    name: str
    description: str
    category: str
    color: str
    max_steps: int
    max_output_tokens: int
    agent_ids: list[str] = Field(default_factory=list)
    steps: list[SquadStepDefinitionOut] = Field(default_factory=list)


class SquadRunCreate(BaseModel):
    definition_id: str = Field(min_length=1, max_length=80, pattern=r"^[a-z0-9-]+$")
    objective: str = Field(min_length=5, max_length=2000)


class SquadCheckpointDecision(BaseModel):
    note: str | None = Field(default=None, max_length=1000)


class SquadStepRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    step_id: str
    sequence: int
    title: str
    agent_id: str | None = None
    status: SquadStepStatus
    attempt_count: int
    max_attempts: int
    checkpoint_after: bool
    approved_at: datetime | None = None
    output_json: dict = Field(default_factory=dict)
    output_tokens_estimate: int
    error_type: str | None = None
    error_message: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None


class SquadArtifactOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    step_run_id: str | None = None
    kind: str
    name: str
    version: int
    content: str
    metadata_json: dict = Field(default_factory=dict)
    created_at: datetime


class SquadEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    sequence: int
    event_type: str
    payload_json: dict = Field(default_factory=dict)
    created_at: datetime


class SquadRunSummary(BaseModel):
    id: str
    definition_id: str
    definition_name: str
    definition_version: int
    objective: str
    status: SquadRunStatus
    current_step: int
    total_steps: int
    output_tokens_estimate: int
    pending_checkpoint: str | None = None
    error_type: str | None = None
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime
    finished_at: datetime | None = None


class SquadRunDetail(SquadRunSummary):
    checkpoint_payload_json: dict = Field(default_factory=dict)
    steps: list[SquadStepRunOut] = Field(default_factory=list)
    artifacts: list[SquadArtifactOut] = Field(default_factory=list)
    events: list[SquadEventOut] = Field(default_factory=list)


class SquadRunActionResponse(BaseModel):
    run_id: str
    status: SquadRunStatus


# ---- Automations ----
class OpenUrlRequest(BaseModel):
    url: str
    confirmed: bool = False


class AutomationResponse(BaseModel):
    action_id: str
    status: Literal["approved", "requires_confirmation", "blocked"]
    url: str | None = None
    reason: str | None = None


class OpenAppRequest(BaseModel):
    app_id: str


class OpenNativeAppRequest(BaseModel):
    name_or_path: str = Field(min_length=1, max_length=500)
    cwd: str | None = Field(default=None, max_length=1000)
    prefer_wsl: bool = False
    confirmed: bool = False
    agent_id: str | None = None


class ScreenCaptureRegion(BaseModel):
    left: int = 0
    top: int = 0
    width: int = Field(gt=0)
    height: int = Field(gt=0)


class ScreenCaptureReadRequest(BaseModel):
    region: ScreenCaptureRegion | None = None
    confirmed: bool = False
    agent_id: str | None = None


class ExportDocumentRequest(BaseModel):
    content: str | None = None
    filename: str = Field(min_length=1, max_length=120)
    format: Literal["txt", "pdf", "xlsx"]
    data: list[dict] | None = None


class ScreenDescribeRequest(BaseModel):
    image_base64: str
    media_type: Literal["image/jpeg", "image/png"] = "image/jpeg"
    agent_id: str | None = None
    question: str | None = None


class ScreenDescribeResponse(BaseModel):
    description: str
    agent_id: str


BrowserAction = Literal[
    "open",
    "new_window",
    "new_tab",
    "close_tab",
    "close_session",
    "navigate",
    "type",
    "click",
    "press",
    "search",
    "back",
    "reload",
    "read",
]


class BrowserActRequest(BaseModel):
    session_id: str = Field(min_length=8, max_length=64)
    action: BrowserAction
    url: str | None = None
    text: str | None = Field(default=None, max_length=2000)
    target: str | None = Field(default=None, max_length=300)
    confirmed: bool = False


class BrowserActResponse(BaseModel):
    ok: bool
    action: str
    url: str | None = None
    title: str | None = None
    detail: str | None = None


class OperationalToolOut(BaseModel):
    id: str
    domain: str
    capability: str
    risk: str
    confirmation: str
    enabled: bool


class ToolExecuteRequest(BaseModel):
    tool_id: str = Field(min_length=1, max_length=120)
    params: dict = Field(default_factory=dict)
    confirmed: bool = False
    agent_id: str | None = None
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=120)


class ToolExecuteResponse(BaseModel):
    ok: bool
    tool_id: str
    status: Literal["approved", "requires_confirmation", "blocked", "error"]
    evidence: dict = Field(default_factory=dict)
    reason: str | None = None
    execution_id: str | None = None
    replayed: bool = False


class UserToolShortcutCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    kind: Literal["url", "application"]
    target: str = Field(min_length=1, max_length=2000)


class UserToolShortcutUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    target: str | None = Field(default=None, min_length=1, max_length=2000)


class UserToolShortcutExecute(BaseModel):
    confirmed: bool = False


class UserToolShortcutOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    kind: Literal["url", "application"]
    target: str
    permission_code: str
    risk: Literal["external", "state"]
    created_at: datetime
    updated_at: datetime


class AutomationExecutionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    agent_id: str | None = None
    tool_id: str
    status: Literal[
        "running",
        "approved",
        "requires_confirmation",
        "blocked",
        "error",
        "interrupted",
    ]
    params_metadata_json: dict = Field(default_factory=dict)
    result_json: dict = Field(default_factory=dict)
    error_type: str | None = None
    started_at: datetime
    finished_at: datetime | None = None
    duration_ms: int | None = None


# ---- Telemetria de processos autônomos ----
class AgentRunActionOut(BaseModel):
    url: str
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"]
    body: dict | None = None


class AgentEntryOut(BaseModel):
    id: str
    nome: str
    icon: str
    faz: str
    every_min: float | None = None
    last: datetime | None = None
    age_min: float | None = None
    next_in_min: float | None = None
    phase: float | None = None
    state: Literal["ok", "stale", "error", "idle", "off"]
    metric: str | None = None
    detail: str
    run: AgentRunActionOut | None = None
    arquivo: str


class AgentResumoOut(BaseModel):
    total: int
    ok: int
    atencao: int
    off: int
    pior: str | None = None


class AgentSnapshotOut(BaseModel):
    ok: bool
    now: datetime
    agents: list[AgentEntryOut]
    resumo: AgentResumoOut
