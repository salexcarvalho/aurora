"""Contratos da API `/api/local-agents` (ADR 0026). Pydantic v2, `extra=forbid` nas entradas."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.host_local.models import LocalActionResult

MAX_TEXT_CHARS = 500
MAX_SPOKEN_CHARS = 300


class ResolveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=MAX_TEXT_CHARS)
    conversation_id: str | None = Field(default=None, max_length=64)


class PendingOut(BaseModel):
    id: str
    agent: str
    verb: str
    preview: str
    speech: str
    expires_at: str
    requires_phrase: str | None = None


class ResolveResponse(BaseModel):
    enabled: bool = True
    handled: bool
    speech: str = ""
    result: LocalActionResult | None = None
    pending: PendingOut | None = None
    options: list[str] = Field(default_factory=list)


class DecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    approve: bool
    spoken: str | None = Field(default=None, max_length=MAX_SPOKEN_CHARS)


class DecisionResponse(BaseModel):
    state: str
    speech: str
    result: LocalActionResult | None = None
    pending: PendingOut | None = None


class PendingResponse(BaseModel):
    pending: PendingOut | None = None


class CatalogResponse(BaseModel):
    enabled: bool
    agents: list[dict[str, Any]]
    errors: dict[str, str]
