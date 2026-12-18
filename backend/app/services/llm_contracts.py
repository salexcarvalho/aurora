"""Contratos neutros usados pelo roteador de modelos de IA."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


class LLMErrorKind(StrEnum):
    AUTHENTICATION = "authentication"
    RATE_LIMIT = "rate_limit"
    QUOTA = "quota"
    TIMEOUT = "timeout"
    CONNECTION = "connection"
    INVALID_REQUEST = "invalid_request"
    UNAVAILABLE = "unavailable"
    PROVIDER_ERROR = "provider_error"
    CONFIGURATION = "configuration"


@dataclass(frozen=True)
class LLMUsage:
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    cost_usd: float | None = None
    # Prompt caching (Anthropic): leitura e escrita de cache são cobradas com
    # multiplicadores próprios, por isso ficam separadas de input_tokens.
    cache_read_tokens: int | None = None
    cache_write_tokens: int | None = None


@dataclass(frozen=True)
class LLMResult:
    text: str
    provider: str
    model: str
    usage: LLMUsage = field(default_factory=LLMUsage)
    request_id: str | None = None
    first_token_ms: int | None = None
    attempts: int = 1
    fallbacks: tuple[str, ...] = ()
    status_code: int | None = None


class ProviderCallError(RuntimeError):
    def __init__(
        self,
        *,
        provider: str,
        kind: LLMErrorKind,
        message: str,
        retryable: bool,
        status_code: int | None = None,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message)
        self.provider = provider
        self.kind = kind
        self.safe_message = message
        self.retryable = retryable
        self.status_code = status_code
        self.retry_after = retry_after


class BudgetExceededError(ProviderCallError):
    """Teto mensal da API atingido: o provedor é pulado sem ser chamado."""

    def __init__(self, *, provider: str, message: str) -> None:
        super().__init__(provider=provider, kind=LLMErrorKind.QUOTA, message=message, retryable=False)


class RoutingError(RuntimeError):
    def __init__(self, errors: list[ProviderCallError]) -> None:
        self.errors = errors
        if errors:
            summary = "; ".join(f"{error.provider} ({error.kind.value}): {error.safe_message}" for error in errors[-4:])
        else:
            summary = "nenhum provedor habilitado"
        super().__init__(summary)
