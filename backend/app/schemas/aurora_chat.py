"""Schemas do chat da Aurora (V2): POST /api/aurora/chat, /api/aurora/checkin e GET .../updates."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Channel = Literal["cockpit", "voz", "telegram"]


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str | None = Field(default=None, max_length=64)
    # Vazio e teto (AURORA_CHAT_MAX_CHARS) são validados no serviço, que responde {detail: string}.
    text: str
    channel: Channel = "cockpit"


class ToolCallOut(BaseModel):
    name: str
    args_resumo: str
    ok: bool


class CostOut(BaseModel):
    usd: float | None
    input_tokens: int
    output_tokens: int
    source: Literal["api", "cli", "claude_cli"]


class PlanCard(BaseModel):
    """Cartão do plano pendente de aprovação (Tarefa B): o frontend decide pelo endpoint de decisão."""

    id: str
    titulo: str
    projeto: str | None
    status: str
    restricted: bool
    passos: list[str]
    expires_at: str
    expired: bool


class ChatResponse(BaseModel):
    session_id: str
    reply: str
    tool_calls: list[ToolCallOut]
    plan_id: str | None
    plan: PlanCard | None = None
    cost: CostOut


class RunUpdateOut(BaseModel):
    id: int
    text: str
    run_id: str | None
    run_state: str | None
    pr_url: str | None
    created_at: str


class UpdatesResponse(BaseModel):
    messages: list[RunUpdateOut]


class CheckinRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CheckinResponse(BaseModel):
    text: str
    lines: list[str]
    cached: bool
    generated_at: str
