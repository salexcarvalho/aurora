"""Resultado tipado de uma ação local (igual nos dois lados: host agent e backend)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

Status = Literal["ok", "started", "needs_approval", "denied", "unavailable", "unverified", "error", "timeout"]

# Códigos de erro estáveis (o backend traduz em fala honesta).
HOST_UNAVAILABLE = "HOST_UNAVAILABLE"
APP_NOT_FOUND = "APP_NOT_FOUND"
INVALID_PARAMS = "INVALID_PARAMS"
POLICY_DENIED = "POLICY_DENIED"
TIMEOUT = "TIMEOUT"
BUSY = "BUSY"
UNVERIFIED = "UNVERIFIED"
INTERNAL = "INTERNAL"


class LocalActionError(Exception):
    """Falha esperada de um executor. `status` e `code` viram o `LocalActionResult`."""

    def __init__(self, code: str, message: str, *, status: Status = "error") -> None:
        super().__init__(message)
        self.code = code
        self.status: Status = status
        self.message = message


class LocalActionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent: str
    verb: str
    status: Status
    risk: str
    evidence: dict[str, Any] = {}
    untrusted: bool = False
    speech: str = ""
    job_id: str | None = None
    pending_id: str | None = None
    elapsed_ms: int = 0
    error_code: str | None = None


@dataclass
class Outcome:
    """O que um executor devolve quando a ação foi tentada com sucesso aparente."""

    evidence: dict[str, Any] = field(default_factory=dict)
    speech: str = ""
