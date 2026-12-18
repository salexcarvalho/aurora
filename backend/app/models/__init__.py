"""Modelos SQLAlchemy — ver docs/specs/01-data-model.md."""

from __future__ import annotations

import uuid
from datetime import date, datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    event,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base

# JSONB no Postgres; JSON genérico em outros bancos (ex.: SQLite nos testes).
JSONType = JSON().with_variant(JSONB(), "postgresql")


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Agent(Base):
    __tablename__ = "agents"

    id: Mapped[str] = mapped_column(String, primary_key=True)  # slug
    name: Mapped[str] = mapped_column(String, nullable=False)
    role: Mapped[str] = mapped_column(String, nullable=False)
    color: Mapped[str] = mapped_column(String, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    order: Mapped[int] = mapped_column(Integer, default=0)
    system_prompt: Mapped[str] = mapped_column(Text, default="")


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    priority: Mapped[str] = mapped_column(String, default="medium")  # high/medium/low
    status: Mapped[str] = mapped_column(String, default="active")
    next_action: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Catálogo Aurora v1 (semeado de config/projects.yaml; ver services/project_aliases.py).
    path: Mapped[str | None] = mapped_column(String, nullable=True)
    aliases: Mapped[list] = mapped_column(JSONType, default=list, server_default="[]")
    remote: Mapped[str | None] = mapped_column(String, nullable=True)
    provider: Mapped[str | None] = mapped_column(String(20), nullable=True)  # github | azure
    default_branch: Mapped[str | None] = mapped_column(String, nullable=True)
    test_cmd: Mapped[str | None] = mapped_column(Text, nullable=True)
    lint_cmd: Mapped[str | None] = mapped_column(Text, nullable=True)
    risk: Mapped[str] = mapped_column(String(20), default="normal", server_default="normal")  # normal | restricted
    orca_repo: Mapped[str | None] = mapped_column(String, nullable=True)
    project_group: Mapped[str | None] = mapped_column(String(40), nullable=True)  # pessoal | corp
    # Override opcional do `.code-workspace` do VS Code (Estúdio v2, D-07): caminho RELATIVO à raiz do projeto.
    workspace: Mapped[str | None] = mapped_column(String(300), nullable=True)
    # Descoberta pelo disco (spec descoberta-projetos-disco, Fase 2). `disk_status` é de DISCO (ativo | nao_encontrado;
    # nulo = não rastreado) e não se confunde com `status`, que é de negócio.
    path_canonical: Mapped[str | None] = mapped_column(String(1024), unique=True, nullable=True)
    host_project_id: Mapped[str | None] = mapped_column(String(24), nullable=True)
    disk_status: Mapped[str | None] = mapped_column(String(20), nullable=True, index=True)
    discovered_source: Mapped[str | None] = mapped_column(String(10), nullable=True)  # yaml | disco | manual
    first_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    missing_scans: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    git_branch: Mapped[str | None] = mapped_column(String(200), nullable=True)
    last_commit_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)

    tasks: Mapped[list["Task"]] = relationship(back_populates="project")


class ProjectWorktree(Base):
    """Worktree git associada ao projeto pai (D-07); nunca vira linha em `projects`."""

    __tablename__ = "project_worktrees"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True)
    path_canonical: Mapped[str] = mapped_column(String(1024), unique=True, nullable=False)
    branch: Mapped[str | None] = mapped_column(String(200), nullable=True)
    disk_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Task(Base):
    __tablename__ = "tasks"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    project_id: Mapped[str | None] = mapped_column(ForeignKey("projects.id", ondelete="SET NULL"), nullable=True)
    project_name: Mapped[str | None] = mapped_column(String, nullable=True)
    title: Mapped[str] = mapped_column(String, nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    start_date: Mapped[date] = mapped_column(Date, default=lambda: _now().date())
    end_date: Mapped[date] = mapped_column(Date, default=lambda: _now().date())
    requester_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    assignee_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    assignee_agent_id: Mapped[str | None] = mapped_column(ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)
    priority: Mapped[str] = mapped_column(String, default="medium")
    status: Mapped[str] = mapped_column(String, default="open")  # open/done
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)

    project: Mapped["Project | None"] = relationship(back_populates="tasks")


class AgentMemory(Base):
    __tablename__ = "agent_memories"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    agent_id: Mapped[str | None] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), nullable=True, index=True)
    project_id: Mapped[str | None] = mapped_column(
        ForeignKey("projects.id", ondelete="SET NULL"), nullable=True, index=True
    )
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    memory_type: Mapped[str] = mapped_column(String, default="agent", index=True)
    scope: Mapped[str] = mapped_column(String, default="agent")  # agent/global/user/project
    content: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    tags: Mapped[list] = mapped_column(JSONType, default=list)
    importance: Mapped[int] = mapped_column(Integer, default=3)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    source_type: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    source_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    fingerprint: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    metadata_json: Mapped[dict] = mapped_column(JSONType, default=dict)
    tokens_estimate: Mapped[int] = mapped_column(Integer, default=0)
    access_count: Mapped[int] = mapped_column(Integer, default=0)
    compressed_count: Mapped[int] = mapped_column(Integer, default=0)
    last_accessed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    email: Mapped[str] = mapped_column(String, unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    password_hash: Mapped[str] = mapped_column(String, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)

    roles: Mapped[list["UserRole"]] = relationship(back_populates="user", cascade="all, delete-orphan")


class Role(Base):
    __tablename__ = "roles"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")

    users: Mapped[list["UserRole"]] = relationship(back_populates="role", cascade="all, delete-orphan")
    permissions: Mapped[list["RolePermission"]] = relationship(back_populates="role", cascade="all, delete-orphan")


class Permission(Base):
    __tablename__ = "permissions"

    code: Mapped[str] = mapped_column(String, primary_key=True)
    description: Mapped[str] = mapped_column(Text, default="")


class UserRole(Base):
    __tablename__ = "user_roles"

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    role_id: Mapped[str] = mapped_column(ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True)

    user: Mapped["User"] = relationship(back_populates="roles")
    role: Mapped["Role"] = relationship(back_populates="users")


class RolePermission(Base):
    __tablename__ = "role_permissions"

    role_id: Mapped[str] = mapped_column(ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True)
    permission_code: Mapped[str] = mapped_column(ForeignKey("permissions.code", ondelete="CASCADE"), primary_key=True)

    role: Mapped["Role"] = relationship(back_populates="permissions")


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    actor_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    action: Mapped[str] = mapped_column(String, nullable=False, index=True)
    resource: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(String, default="ok")
    metadata_json: Mapped[dict] = mapped_column(JSONType, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Briefing(Base):
    __tablename__ = "briefings"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    user_command: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String, default="queued", index=True)
    mode: Mapped[str] = mapped_column(String(20), default="full")
    target_agent_id: Mapped[str | None] = mapped_column(String, nullable=True)
    history_json: Mapped[list] = mapped_column(JSONType, default=list)
    plan_json: Mapped[dict] = mapped_column(JSONType, default=dict)
    checkpoint: Mapped[str] = mapped_column(String(40), default="queued")
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    lease_owner: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_event_sequence: Mapped[int] = mapped_column(Integer, default=0)
    error_type: Mapped[str | None] = mapped_column(String(120), nullable=True)
    consolidation: Mapped[str | None] = mapped_column(Text, nullable=True)
    report_id: Mapped[str | None] = mapped_column(ForeignKey("reports.id", ondelete="SET NULL"), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    messages: Mapped[list["BriefingMessage"]] = relationship(
        back_populates="briefing",
        cascade="all, delete-orphan",
        order_by="BriefingMessage.order",
    )
    events: Mapped[list["BriefingEvent"]] = relationship(
        back_populates="briefing",
        cascade="all, delete-orphan",
        order_by="BriefingEvent.sequence",
    )


class BriefingMessage(Base):
    __tablename__ = "briefing_messages"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    briefing_id: Mapped[str] = mapped_column(ForeignKey("briefings.id", ondelete="CASCADE"), nullable=False)
    agent_id: Mapped[str] = mapped_column(String, nullable=False)
    order: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String, default="OK")
    summary: Mapped[str] = mapped_column(Text, default="")
    suggested_actions: Mapped[list] = mapped_column(JSONType, default=list)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_type: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    briefing: Mapped["Briefing"] = relationship(back_populates="messages")


class BriefingEvent(Base):
    __tablename__ = "briefing_events"
    __table_args__ = (UniqueConstraint("briefing_id", "sequence", name="uq_briefing_events_sequence"),)

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    briefing_id: Mapped[str] = mapped_column(ForeignKey("briefings.id", ondelete="CASCADE"), nullable=False, index=True)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(String(40), nullable=False)
    payload_json: Mapped[dict] = mapped_column(JSONType, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    briefing: Mapped["Briefing"] = relationship(back_populates="events")


class AutomationExecution(Base):
    """Ledger sanitizado para idempotência e diagnóstico operacional."""

    __tablename__ = "automation_executions"
    __table_args__ = (UniqueConstraint("user_id", "idempotency_key", name="uq_automation_executions_user_key"),)

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    agent_id: Mapped[str | None] = mapped_column(ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(120), nullable=True)
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    tool_id: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    params_metadata_json: Mapped[dict] = mapped_column(JSONType, default=dict)
    result_json: Mapped[dict] = mapped_column(JSONType, default=dict)
    error_type: Mapped[str | None] = mapped_column(String(120), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)


class PerformanceMetric(Base):
    __tablename__ = "performance_metrics"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    metric_type: Mapped[str] = mapped_column(String, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String, nullable=False, index=True)
    operation: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String, default="ok", index=True)
    input_tokens_est: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens_est: Mapped[int] = mapped_column(Integer, default=0)
    context_chars: Mapped[int] = mapped_column(Integer, default=0)
    cache_hit: Mapped[bool] = mapped_column(Boolean, default=False)
    metadata_json: Mapped[dict] = mapped_column(JSONType, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)


class AIProviderConfig(Base):
    """Configuração operacional; a chave nunca é armazenada em texto puro."""

    __tablename__ = "ai_provider_configs"

    provider: Mapped[str] = mapped_column(String(40), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    base_url: Mapped[str] = mapped_column(String(500), nullable=False)
    api_key_ciphertext: Mapped[str | None] = mapped_column(Text, nullable=True)
    api_key_hint: Mapped[str | None] = mapped_column(String(20), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    priority: Mapped[int] = mapped_column(Integer, default=100)
    chief_model: Mapped[str] = mapped_column(String(200), nullable=False)
    agent_model: Mapped[str] = mapped_column(String(200), nullable=False)
    consolidation_model: Mapped[str] = mapped_column(String(200), nullable=False)
    timeout_seconds: Mapped[float] = mapped_column(Float, default=60.0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=2)
    max_output_tokens: Mapped[int] = mapped_column(Integer, default=4096)
    input_cost_per_million: Mapped[float | None] = mapped_column(Float, nullable=True)
    output_cost_per_million: Mapped[float | None] = mapped_column(Float, nullable=True)
    monthly_budget_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class OAuthFlow(Base):
    """Estado efêmero e de uso único para callbacks OAuth sem bearer token."""

    __tablename__ = "oauth_flows"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    capability: Mapped[str] = mapped_column(String(20), nullable=False)
    state_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    code_verifier_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    redirect_uri: Mapped[str] = mapped_column(String(500), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class IntegrationAccount(Base):
    __tablename__ = "integration_accounts"
    __table_args__ = (
        UniqueConstraint("user_id", "provider", "external_account_id", name="uq_integration_account_external"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    external_account_id: Mapped[str] = mapped_column(String(320), nullable=False)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    display_name: Mapped[str] = mapped_column(String(160), nullable=False)
    color: Mapped[str] = mapped_column(String(20), default="#38bdf8")
    capabilities_json: Mapped[list] = mapped_column(JSONType, default=list)
    scopes_json: Mapped[list] = mapped_column(JSONType, default=list)
    token_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    token_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(40), default="connected", index=True)
    error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)
    ai_triage_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    sync_interval_minutes: Mapped[int] = mapped_column(Integer, default=15)
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    next_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    sync_lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class EmailMessage(Base):
    __tablename__ = "email_messages"
    __table_args__ = (UniqueConstraint("account_id", "provider_message_id", name="uq_email_account_message"),)

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    account_id: Mapped[str] = mapped_column(
        ForeignKey("integration_accounts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider_message_id: Mapped[str] = mapped_column(String(500), nullable=False)
    internet_message_id: Mapped[str | None] = mapped_column(String(500), nullable=True)
    sender_name: Mapped[str] = mapped_column(String(320), default="")
    sender_address: Mapped[str] = mapped_column(String(320), default="")
    subject: Mapped[str] = mapped_column(String(1000), default="")
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    snippet: Mapped[str] = mapped_column(Text, default="")
    is_read: Mapped[bool] = mapped_column(Boolean, default=False)
    bucket: Mapped[str | None] = mapped_column(String(20), nullable=True, index=True)
    summary: Mapped[str | None] = mapped_column(String(500), nullable=True)
    triage_source: Mapped[str | None] = mapped_column(String(20), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class CalendarEvent(Base):
    __tablename__ = "calendar_events"
    __table_args__ = (UniqueConstraint("account_id", "provider_event_id", name="uq_calendar_account_event"),)

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    account_id: Mapped[str] = mapped_column(
        ForeignKey("integration_accounts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider_event_id: Mapped[str] = mapped_column(String(500), nullable=False)
    calendar_id: Mapped[str] = mapped_column(String(500), default="primary")
    calendar_name: Mapped[str] = mapped_column(String(300), default="Agenda")
    calendar_color: Mapped[str] = mapped_column(String(20), default="#38bdf8")
    title: Mapped[str] = mapped_column(String(1000), default="Sem título")
    location: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    all_day: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(40), default="confirmed")
    web_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class NewsTopic(Base):
    __tablename__ = "news_topics"
    __table_args__ = (UniqueConstraint("user_id", "query", name="uq_news_user_query"),)

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    query: Mapped[str] = mapped_column(String(200), nullable=False)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    language: Mapped[str] = mapped_column(String(16), default="pt-BR")
    region: Mapped[str] = mapped_column(String(8), default="BR")
    color: Mapped[str] = mapped_column(String(20), default="#a78bfa")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    max_headlines: Mapped[int] = mapped_column(Integer, default=5)
    refresh_interval_minutes: Mapped[int] = mapped_column(Integer, default=30)
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    next_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class NewsItem(Base):
    __tablename__ = "news_items"
    __table_args__ = (UniqueConstraint("topic_id", "external_id", name="uq_news_topic_item"),)

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    topic_id: Mapped[str] = mapped_column(ForeignKey("news_topics.id", ondelete="CASCADE"), nullable=False, index=True)
    external_id: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(1000), nullable=False)
    source: Mapped[str] = mapped_column(String(300), default="")
    url: Mapped[str] = mapped_column(String(2000), nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class PersonalSettings(Base):
    __tablename__ = "personal_settings"

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    timezone: Mapped[str] = mapped_column(String(80), default="America/Sao_Paulo")
    weather_city: Mapped[str | None] = mapped_column(String(160), nullable=True)
    weather_latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    weather_longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    digest_auto: Mapped[bool] = mapped_column(Boolean, default=True)
    digest_speak: Mapped[bool] = mapped_column(Boolean, default=True)
    digest_length: Mapped[str] = mapped_column(String(20), default="short")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class MorningSettings(Base):
    """Rotina "Aurora, bom dia" por usuário: agenda do worker e credenciais do Azure DevOps (PAT cifrado)."""

    __tablename__ = "morning_settings"

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    run_at: Mapped[str] = mapped_column(String(5), default="07:10", server_default="07:10")
    weekdays: Mapped[list] = mapped_column(JSONType, default=lambda: [0, 1, 2, 3, 4])
    speak_on_greeting: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    azure_organization: Mapped[str | None] = mapped_column(String(120), nullable=True)
    azure_projects: Mapped[list] = mapped_column(JSONType, default=list)
    # AES-GCM (integration_vault); nunca devolvido por API nem logado.
    azure_pat_ciphertext: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Fontes de métricas de negócio: [{id, name, base_url, enabled, token_ciphertext}] (token cifrado, write-only).
    metrics_sources: Mapped[list] = mapped_column(JSONType, default=list, server_default="[]")
    # Token GitHub somente leitura (Actions: read) para avisar deploy/CI com falha; cifrado, write-only.
    github_token_ciphertext: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class MorningBriefingAck(Base):
    """Primeira ativação do dia da rotina de bom dia (por usuário e data local America/Sao_Paulo)."""

    __tablename__ = "morning_briefing_acks"

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    ack_date: Mapped[date] = mapped_column(Date, primary_key=True)
    acknowledged_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class DailyDigest(Base):
    __tablename__ = "daily_digests"
    __table_args__ = (UniqueConstraint("user_id", "digest_date", name="uq_digest_user_date"),)

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    digest_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(String(20), default="local")
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class SquadRun(Base):
    __tablename__ = "squad_runs"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    definition_id: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    definition_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    objective: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(40), nullable=False, default="queued", index=True)
    current_step: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_steps: Mapped[int] = mapped_column(Integer, nullable=False)
    max_output_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    output_tokens_estimate: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pending_checkpoint: Mapped[str | None] = mapped_column(String(80), nullable=True)
    checkpoint_payload_json: Mapped[dict] = mapped_column(JSONType, default=dict)
    last_event_sequence: Mapped[int] = mapped_column(Integer, default=0)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    lease_owner: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_type: Mapped[str | None] = mapped_column(String(120), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    steps: Mapped[list["SquadStepRun"]] = relationship(
        back_populates="run", cascade="all, delete-orphan", order_by="SquadStepRun.sequence"
    )
    artifacts: Mapped[list["SquadArtifact"]] = relationship(
        back_populates="run", cascade="all, delete-orphan", order_by="SquadArtifact.created_at"
    )
    events: Mapped[list["SquadEvent"]] = relationship(
        back_populates="run", cascade="all, delete-orphan", order_by="SquadEvent.sequence"
    )


class SquadStepRun(Base):
    __tablename__ = "squad_step_runs"
    __table_args__ = (
        UniqueConstraint("run_id", "sequence", name="uq_squad_step_run_sequence"),
        UniqueConstraint("run_id", "step_id", name="uq_squad_step_run_id"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    run_id: Mapped[str] = mapped_column(ForeignKey("squad_runs.id", ondelete="CASCADE"), nullable=False, index=True)
    step_id: Mapped[str] = mapped_column(String(80), nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    agent_id: Mapped[str | None] = mapped_column(
        ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    status: Mapped[str] = mapped_column(String(40), nullable=False, default="pending", index=True)
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    checkpoint_after: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approved_by_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    output_json: Mapped[dict] = mapped_column(JSONType, default=dict)
    output_tokens_estimate: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_type: Mapped[str | None] = mapped_column(String(120), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    run: Mapped["SquadRun"] = relationship(back_populates="steps")


class SquadArtifact(Base):
    __tablename__ = "squad_artifacts"
    __table_args__ = (UniqueConstraint("run_id", "name", "version", name="uq_squad_artifact_version"),)

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    run_id: Mapped[str] = mapped_column(ForeignKey("squad_runs.id", ondelete="CASCADE"), nullable=False, index=True)
    step_run_id: Mapped[str | None] = mapped_column(
        ForeignKey("squad_step_runs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    kind: Mapped[str] = mapped_column(String(40), nullable=False, default="agent_output")
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    metadata_json: Mapped[dict] = mapped_column(JSONType, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    run: Mapped["SquadRun"] = relationship(back_populates="artifacts")


class SquadEvent(Base):
    __tablename__ = "squad_events"
    __table_args__ = (UniqueConstraint("run_id", "sequence", name="uq_squad_event_sequence"),)

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    run_id: Mapped[str] = mapped_column(ForeignKey("squad_runs.id", ondelete="CASCADE"), nullable=False, index=True)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(String(40), nullable=False)
    payload_json: Mapped[dict] = mapped_column(JSONType, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    run: Mapped["SquadRun"] = relationship(back_populates="events")


class UserToolShortcut(Base):
    __tablename__ = "user_tool_shortcuts"
    __table_args__ = (UniqueConstraint("user_id", "normalized_name", name="uq_user_tool_shortcut_name"),)

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(120), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    target: Mapped[str] = mapped_column(String(2000), nullable=False)
    permission_code: Mapped[str] = mapped_column(String(120), nullable=False, default="automations.*")
    risk: Mapped[str] = mapped_column(String(20), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class InstagramResearchWorkspace(Base):
    __tablename__ = "instagram_research_workspaces"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True, index=True
    )
    niche: Mapped[str] = mapped_column(String(120), nullable=False)
    sub_niche: Mapped[str | None] = mapped_column(String(120), nullable=True)
    own_handle: Mapped[str] = mapped_column(String(64), nullable=False)
    objectives_json: Mapped[list] = mapped_column(JSONType, default=list)
    win_signals_json: Mapped[list] = mapped_column(JSONType, default=list)
    signal_weights_json: Mapped[dict] = mapped_column(JSONType, default=dict)
    formats_json: Mapped[list] = mapped_column(JSONType, default=list)
    research_frequency: Mapped[str] = mapped_column(String(20), default="weekly")
    suspected_themes_json: Mapped[list] = mapped_column(JSONType, default=list)
    collection_method: Mapped[str] = mapped_column(String(20), default="guided")
    comment_rate_threshold: Mapped[float] = mapped_column(Float, default=0.30)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)

    profiles: Mapped[list["InstagramResearchProfile"]] = relationship(
        back_populates="workspace", cascade="all, delete-orphan"
    )
    posts: Mapped[list["InstagramResearchPost"]] = relationship(
        back_populates="workspace", cascade="all, delete-orphan"
    )
    analyses: Mapped[list["InstagramAnalysisRun"]] = relationship(
        back_populates="workspace", cascade="all, delete-orphan"
    )


class InstagramResearchProfile(Base):
    __tablename__ = "instagram_research_profiles"
    __table_args__ = (UniqueConstraint("workspace_id", "handle", name="uq_instagram_workspace_handle"),)

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("instagram_research_workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    handle: Mapped[str] = mapped_column(String(64), nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    followers: Mapped[int | None] = mapped_column(Integer, nullable=True)
    followers_source_url: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    followers_observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_baseline: Mapped[bool] = mapped_column(Boolean, default=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)

    workspace: Mapped["InstagramResearchWorkspace"] = relationship(back_populates="profiles")
    posts: Mapped[list["InstagramResearchPost"]] = relationship(back_populates="profile", cascade="all, delete-orphan")


class InstagramResearchPost(Base):
    __tablename__ = "instagram_research_posts"
    __table_args__ = (UniqueConstraint("profile_id", "source_key", name="uq_instagram_profile_source_key"),)

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("instagram_research_workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    profile_id: Mapped[str] = mapped_column(
        ForeignKey("instagram_research_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    source_key: Mapped[str] = mapped_column(String(64), nullable=False)
    external_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    format: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    caption_excerpt: Mapped[str] = mapped_column(String(200), default="")
    likes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    comments: Mapped[int | None] = mapped_column(Integer, nullable=True)
    views: Mapped[int | None] = mapped_column(Integer, nullable=True)
    saves: Mapped[int | None] = mapped_column(Integer, nullable=True)
    shares: Mapped[int | None] = mapped_column(Integer, nullable=True)
    dms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    followers_at_post: Mapped[int | None] = mapped_column(Integer, nullable=True)
    link: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    source: Mapped[str] = mapped_column(String(20), default="manual")
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)

    workspace: Mapped["InstagramResearchWorkspace"] = relationship(back_populates="posts")
    profile: Mapped["InstagramResearchProfile"] = relationship(back_populates="posts")


class InstagramAnalysisRun(Base):
    __tablename__ = "instagram_analysis_runs"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("instagram_research_workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    period_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    post_count: Mapped[int] = mapped_column(Integer, default=0)
    mature_post_count: Mapped[int] = mapped_column(Integer, default=0)
    report_json: Mapped[dict] = mapped_column(JSONType, default=dict)
    report_markdown: Mapped[str] = mapped_column(Text, default="")
    engine_version: Mapped[str] = mapped_column(String(20), default="1.0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)

    workspace: Mapped["InstagramResearchWorkspace"] = relationship(back_populates="analyses")


class Report(Base):
    __tablename__ = "reports"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    kind: Mapped[str] = mapped_column(String, default="daily")
    date: Mapped[date] = mapped_column(Date, default=lambda: _now().date())
    markdown: Mapped[str] = mapped_column(Text, default="")
    path: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class LLMUsageRecord(Base):
    """Uma chamada de LLM contabilizada (API ou CLI da assinatura).

    `cost_usd` é calculado localmente para a Anthropic (llm_pricing) e vem do
    provedor quando ele informa (OpenRouter, `claude -p --output-format json`).
    Só linhas `provider="anthropic"` + `source="api"` contam para o teto.
    """

    __tablename__ = "llm_usage"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)
    provider: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    model: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    role: Mapped[str] = mapped_column(String(30), nullable=False, default="agent")
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cache_read_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cache_write_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    source: Mapped[str] = mapped_column(String(10), nullable=False, default="api")  # api|cli
    ok: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class LLMBudgetAlert(Base):
    """Controle de disparo único dos alertas de teto (50/80/100%) por mês."""

    __tablename__ = "llm_budget_alerts"
    __table_args__ = (UniqueConstraint("month", "threshold", name="uq_llm_budget_alert_month_threshold"),)

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    month: Mapped[str] = mapped_column(String(7), nullable=False)  # YYYY-MM (UTC)
    threshold: Mapped[int] = mapped_column(Integer, nullable=False)
    spent_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    budget_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class WeatherAlert(Base):
    """Alerta meteorológico do município (INMET ou Defesa Civil/IDAP).

    `external_id` é único (`inmet:<id_aviso>` / `idap:<identifier>`): o feed do
    IDAP expira em ~12h, então persistimos o que já vimos. `first_seen_at` só é
    gravado na inserção.
    """

    __tablename__ = "weather_alerts"
    __table_args__ = (UniqueConstraint("external_id", name="uq_weather_alerts_external_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source: Mapped[str] = mapped_column(String(20), nullable=False)  # inmet|idap
    external_id: Mapped[str] = mapped_column(String(160), nullable=False)
    event: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    severity: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    color: Mapped[str] = mapped_column(String(10), nullable=False, default="gray")  # yellow|orange|red|gray
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    area: Mapped[str] = mapped_column(Text, nullable=False, default="")
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    instruction: Mapped[str | None] = mapped_column(Text, nullable=True)
    url: Mapped[str | None] = mapped_column(Text, nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AuroraPlan(Base):
    """Plano de execução do núcleo orquestrador Aurora (somente planejamento)."""

    __tablename__ = "aurora_plans"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    request_id: Mapped[str] = mapped_column(String, nullable=False, default=_uuid, index=True)
    requester_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    request_text: Mapped[str] = mapped_column(Text, nullable=False)
    project_id: Mapped[str | None] = mapped_column(String, nullable=True)
    project_restricted: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    squad_id: Mapped[str | None] = mapped_column(String, nullable=True)
    human_fallback: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    status: Mapped[str] = mapped_column(String(30), default="pending_approval", server_default="pending_approval")
    catalog_version: Mapped[str] = mapped_column(String(60), nullable=False)
    selection_json: Mapped[dict] = mapped_column(JSONType, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)

    steps: Mapped[list["AuroraPlanStep"]] = relationship(
        back_populates="plan", cascade="all, delete-orphan", order_by="AuroraPlanStep.position"
    )
    approval: Mapped["AuroraApproval"] = relationship(
        back_populates="plan", cascade="all, delete-orphan", uselist=False
    )


class AuroraPlanStep(Base):
    __tablename__ = "aurora_plan_steps"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    plan_id: Mapped[str] = mapped_column(ForeignKey("aurora_plans.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String, nullable=False)
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    model: Mapped[str | None] = mapped_column(String(40), nullable=True)
    squad_id: Mapped[str | None] = mapped_column(String, nullable=True)
    sensitive: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    requires_approval: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    action_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="planned", server_default="planned")

    plan: Mapped["AuroraPlan"] = relationship(back_populates="steps")


class AuroraApproval(Base):
    __tablename__ = "aurora_approvals"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    plan_id: Mapped[str] = mapped_column(ForeignKey("aurora_plans.id", ondelete="CASCADE"), unique=True)
    status: Mapped[str] = mapped_column(String(20), default="pending", server_default="pending")
    requested_by: Mapped[str | None] = mapped_column(String, nullable=True)
    decided_by: Mapped[str | None] = mapped_column(String, nullable=True)
    decision_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    audit_trail: Mapped[list] = mapped_column(JSONType, default=list)

    plan: Mapped["AuroraPlan"] = relationship(back_populates="approval")


class AuroraConversation(Base):
    """Conversa da Aurora (V2): `session_id` é o identificador público; o resumo cobre o começo."""

    __tablename__ = "aurora_conversations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(String, unique=True, nullable=False, default=_uuid)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    channel: Mapped[str] = mapped_column(String(20), nullable=False, default="cockpit")
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    summarized_upto_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)

    messages: Mapped[list["AuroraMessage"]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan", order_by="AuroraMessage.id"
    )


class AuroraMessage(Base):
    __tablename__ = "aurora_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conversation_id: Mapped[int] = mapped_column(
        ForeignKey("aurora_conversations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(10), nullable=False)  # user | assistant
    content: Mapped[str] = mapped_column(Text, nullable=False)
    tool_calls_json: Mapped[list | None] = mapped_column(JSONType, nullable=True)
    plan_id: Mapped[str | None] = mapped_column(String, nullable=True)
    tokens_est: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    cost_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    conversation: Mapped["AuroraConversation"] = relationship(back_populates="messages")


class UptimeCheck(Base):
    """Resultado de uma checagem de disponibilidade (L5). Retenção de 7 dias."""

    __tablename__ = "uptime_checks"
    __table_args__ = (
        Index("ix_uptime_checks_target_checked", "target_id", "checked_at"),
        Index("ix_uptime_checks_checked_at", "checked_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    target_id: Mapped[str] = mapped_column(String(80), nullable=False)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ok: Mapped[bool] = mapped_column(Boolean, nullable=False)
    status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    tls_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class UptimeIncident(Base):
    """Estado persistente de incidente por alvo.

    `kind="down"`: indisponibilidade (2 falhas seguidas). `kind="tls"`: certificado a
    menos de 14 dias de expirar (aberto uma vez por certificado, fecha na renovação).
    Aberto = `ended_at` nulo.
    """

    __tablename__ = "uptime_incidents"
    __table_args__ = (Index("ix_uptime_incidents_target_ended", "target_id", "ended_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    target_id: Mapped[str] = mapped_column(String(80), nullable=False)
    kind: Mapped[str] = mapped_column(String(10), nullable=False, default="down", server_default="down")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AuroraAlertSeen(Base):
    """Marca de leitura do sino (L7): alertas com `at <= seen_until` contam como vistos."""

    __tablename__ = "aurora_alert_seen"

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    seen_until: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class OrcaRun(Base):
    """Execução de um plano aprovado numa worktree do Orca (V3). Espelha o estado do Orca."""

    __tablename__ = "orca_runs"
    __table_args__ = (Index("ix_orca_runs_state", "state"), Index("ix_orca_runs_created_at", "created_at"))

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    # Run do Chat→Orca tem plano; run de tarefa da sessão orquestradora tem `session_task_id` e plan_id nulo.
    plan_id: Mapped[str | None] = mapped_column(
        ForeignKey("aurora_plans.id", ondelete="CASCADE"), nullable=True, index=True
    )
    session_task_id: Mapped[str | None] = mapped_column(
        ForeignKey("aurora_session_tasks.id", ondelete="SET NULL"), nullable=True, index=True
    )
    project_id: Mapped[str | None] = mapped_column(String, nullable=True)
    worktree_path: Mapped[str | None] = mapped_column(String, nullable=True)
    branch: Mapped[str] = mapped_column(String, nullable=False)
    # dispatched | running | asking | done | error
    state: Mapped[str] = mapped_column(String(20), nullable=False, default="dispatched", server_default="dispatched")
    last_snapshot: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    pr_url: Mapped[str | None] = mapped_column(String, nullable=True)
    # Último estado que gerou alerta (dedupe); zerado quando o run volta a "running".
    alerted_state: Mapped[str | None] = mapped_column(String(20), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TelegramState(Base):
    """Estado do bot do Telegram (chave/valor): offset do getUpdates, sessão por chat, cursor de alertas."""

    __tablename__ = "telegram_state"

    key: Mapped[str] = mapped_column(String(120), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class ApprovalNonce(Base):
    """Nonce de aprovação assinada já consumido (uso único, persistido). Ver approval_token."""

    __tablename__ = "approval_nonces"

    nonce: Mapped[str] = mapped_column(String(64), primary_key=True)
    action: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class LocalActionPending(Base):
    """Pedido de ação local (R2) aguardando aprovação por voz/botão (ADR 0026, RF-17).

    Guarda só o necessário para executar depois do "confirma": agente, verbo, parâmetros validados e o hash do
    preview. Nunca guarda texto lido de terceiros nem a fala do usuário. Um pendente por usuário: novo pedido
    cancela o anterior.
    """

    __tablename__ = "local_action_pending"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    conversation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    agent: Mapped[str] = mapped_column(String(40), nullable=False)
    verb: Mapped[str] = mapped_column(String(60), nullable=False)
    params: Mapped[dict] = mapped_column(JSONType, default=dict)
    preview: Mapped[str] = mapped_column(Text, nullable=False)
    preview_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # pending | approved | denied | expired | executed
    state: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# --- Aurora · sessão persistente orquestrada (Opus) --------------------------------------------


class AuroraSession(Base):
    """Sessão persistente conduzida pelo orquestrador (Opus). Só o dono a enxerga."""

    __tablename__ = "aurora_sessions"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    project_id: Mapped[str | None] = mapped_column(String, nullable=True)
    orchestrator_model: Mapped[str] = mapped_column(String(40), nullable=False, default="claude-opus-5-5")
    status: Mapped[str] = mapped_column(String(20), default="active", server_default="active", index=True)
    owner_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class AuroraSessionContext(Base):
    __tablename__ = "aurora_session_contexts"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    session_id: Mapped[str] = mapped_column(ForeignKey("aurora_sessions.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AuroraSessionDecision(Base):
    __tablename__ = "aurora_session_decisions"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    session_id: Mapped[str] = mapped_column(ForeignKey("aurora_sessions.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False, default="")
    alternatives: Mapped[list] = mapped_column(JSONType, default=list)
    status: Mapped[str] = mapped_column(String(20), default="proposed", server_default="proposed")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AuroraSessionTask(Base):
    """Tarefa a despachar para um subagente. Nunca é executada pelo backend."""

    __tablename__ = "aurora_session_tasks"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    session_id: Mapped[str] = mapped_column(ForeignKey("aurora_sessions.id", ondelete="CASCADE"), index=True)
    objective: Mapped[str] = mapped_column(Text, nullable=False)
    minimal_context: Mapped[str] = mapped_column(Text, nullable=False, default="")
    limits: Mapped[list] = mapped_column(JSONType, default=list)
    acceptance_criteria: Mapped[list] = mapped_column(JSONType, default=list)
    worktree: Mapped[str | None] = mapped_column(String(300), nullable=True)
    executor_model: Mapped[str] = mapped_column(String(40), nullable=False)
    risk: Mapped[str] = mapped_column(String(10), default="medium", server_default="medium")
    mechanical: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    sensitive_actions: Mapped[list] = mapped_column(JSONType, default=list)
    status: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class AuroraSessionArtifact(Base):
    __tablename__ = "aurora_session_artifacts"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    session_id: Mapped[str] = mapped_column(ForeignKey("aurora_sessions.id", ondelete="CASCADE"), index=True)
    task_id: Mapped[str | None] = mapped_column(
        ForeignKey("aurora_session_tasks.id", ondelete="SET NULL"), nullable=True, index=True
    )
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    label: Mapped[str] = mapped_column(String(200), nullable=False)
    uri: Mapped[str] = mapped_column(String(1000), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AuroraSessionHandoff(Base):
    __tablename__ = "aurora_session_handoffs"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    session_id: Mapped[str] = mapped_column(ForeignKey("aurora_sessions.id", ondelete="CASCADE"), index=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("aurora_session_tasks.id", ondelete="CASCADE"), index=True)
    from_role: Mapped[str] = mapped_column(String(60), nullable=False)
    to_role: Mapped[str] = mapped_column(String(60), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    artifacts: Mapped[list] = mapped_column(JSONType, default=list)
    next_steps: Mapped[list] = mapped_column(JSONType, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AuroraSessionEvent(Base):
    """Trilha de auditoria append-only: toda mutação da sessão gera um evento."""

    __tablename__ = "aurora_session_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("aurora_sessions.id", ondelete="CASCADE"), index=True)
    type: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    payload: Mapped[dict] = mapped_column(JSONType, default=dict)
    actor: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AuroraStudioRound(Base):
    """Rodada do Estúdio de Prompt (ADR 0027): versão do prompt e apontamentos da squad.

    Guarda o texto sensível (descrição editada, prompt, apontamentos) fora da trilha append-only; os
    eventos e o `AuditLog` só carregam ids, hashes, tamanhos e durações.
    """

    __tablename__ = "aurora_studio_rounds"
    __table_args__ = (UniqueConstraint("session_id", "round_no", name="uq_aurora_studio_rounds_no"),)

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    session_id: Mapped[str] = mapped_column(ForeignKey("aurora_sessions.id", ondelete="CASCADE"), index=True)
    round_no: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False, default="initial")  # initial|revision|corp_adapt
    user_instruction: Mapped[str | None] = mapped_column(Text, nullable=True)
    base_prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    prompt_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    prompt_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    findings: Mapped[dict] = mapped_column(JSONType, default=dict)
    reviewers: Mapped[list] = mapped_column(JSONType, default=list)
    skill_meta: Mapped[dict] = mapped_column(JSONType, default=dict)
    use_speckit: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="running", index=True)
    failure_kind: Mapped[str | None] = mapped_column(String(20), nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    approved_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    approved_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


@event.listens_for(AuroraSessionEvent, "before_update")
@event.listens_for(AuroraSessionEvent, "before_delete")
def _events_are_append_only(_mapper, _connection, _target) -> None:
    raise RuntimeError("aurora_session_events é append-only")


__all__ = [
    "Agent",
    "Project",
    "Task",
    "AgentMemory",
    "User",
    "Role",
    "Permission",
    "UserRole",
    "RolePermission",
    "RefreshToken",
    "AuditLog",
    "Briefing",
    "BriefingMessage",
    "BriefingEvent",
    "AutomationExecution",
    "PerformanceMetric",
    "AIProviderConfig",
    "OAuthFlow",
    "IntegrationAccount",
    "EmailMessage",
    "CalendarEvent",
    "NewsTopic",
    "NewsItem",
    "PersonalSettings",
    "DailyDigest",
    "SquadRun",
    "SquadStepRun",
    "SquadArtifact",
    "SquadEvent",
    "UserToolShortcut",
    "InstagramResearchWorkspace",
    "InstagramResearchProfile",
    "InstagramResearchPost",
    "InstagramAnalysisRun",
    "Report",
    "LLMUsageRecord",
    "LLMBudgetAlert",
    "WeatherAlert",
    "AuroraPlan",
    "AuroraPlanStep",
    "AuroraApproval",
    "AuroraConversation",
    "AuroraMessage",
    "UptimeCheck",
    "UptimeIncident",
    "AuroraAlertSeen",
    "OrcaRun",
    "ApprovalNonce",
    "TelegramState",
    "AuroraSession",
    "AuroraSessionContext",
    "AuroraSessionDecision",
    "AuroraSessionTask",
    "AuroraSessionArtifact",
    "AuroraSessionHandoff",
    "AuroraSessionEvent",
    "AuroraStudioRound",
    "MorningSettings",
    "MorningBriefingAck",
]
