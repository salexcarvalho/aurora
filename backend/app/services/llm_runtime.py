"""Fallback, retry seletivo e circuit breaker dos provedores de IA."""

from __future__ import annotations

import asyncio
import json
import re
import time
from dataclasses import dataclass, replace
from typing import Awaitable, Callable

import httpx

from app.config import Settings
from app.services import performance
from app.services.llm_contracts import (
    BudgetExceededError,
    LLMErrorKind,
    LLMResult,
    LLMUsage,
    ProviderCallError,
    RoutingError,
)

Executor = Callable[[str, str, float], Awaitable[str | LLMResult]]


@dataclass
class _CircuitState:
    failures: int = 0
    open_until: float = 0.0


_circuits: dict[str, _CircuitState] = {}
_SECRET_PATTERN = re.compile(r"(?i)(?:bearer\s+)?(?:sk-[a-z0-9_-]{8,}|nvapi-[a-z0-9_-]{8,}|key-[a-z0-9_-]{8,})")


def reset_circuits() -> None:
    _circuits.clear()


def circuit_status() -> dict[str, dict[str, int | float | bool]]:
    now = time.monotonic()
    return {
        provider: {
            "failures": state.failures,
            "open": state.open_until > now,
            "retry_in_seconds": round(max(0.0, state.open_until - now), 2),
        }
        for provider, state in _circuits.items()
    }


def _safe_message(value: object, fallback: str) -> str:
    text = str(value or fallback).replace("\n", " ").strip()
    text = _SECRET_PATTERN.sub("[credencial removida]", text)
    return text[:400] or fallback


def _response_error(response: httpx.Response) -> tuple[str, str | None]:
    message = f"HTTP {response.status_code}"
    error_type: str | None = None
    try:
        body = response.json()
        if isinstance(body, dict):
            error = body.get("error")
            if isinstance(error, dict):
                message = error.get("message") or error.get("detail") or message
                metadata = error.get("metadata")
                if isinstance(metadata, dict):
                    error_type = metadata.get("error_type")
                error_type = error_type or error.get("type") or error.get("code")
            elif isinstance(error, str):
                message = error
            else:
                message = body.get("detail") or body.get("message") or message
            error_type = error_type or body.get("error_type")
    except (json.JSONDecodeError, ValueError):
        pass
    return _safe_message(message, f"HTTP {response.status_code}"), (str(error_type) if error_type else None)


def classify_error(provider: str, exc: Exception) -> ProviderCallError:
    if isinstance(exc, ProviderCallError):
        return exc
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError, httpx.TimeoutException)):
        return ProviderCallError(
            provider=provider,
            kind=LLMErrorKind.TIMEOUT,
            message="O provedor excedeu o tempo limite.",
            retryable=True,
        )
    if isinstance(exc, (httpx.ConnectError, httpx.NetworkError)):
        return ProviderCallError(
            provider=provider,
            kind=LLMErrorKind.CONNECTION,
            message="Não foi possível conectar ao provedor.",
            retryable=True,
        )

    response = exc.response if isinstance(exc, httpx.HTTPStatusError) else getattr(exc, "response", None)
    status = getattr(exc, "status_code", None) or getattr(response, "status_code", None)
    retry_after: float | None = None
    error_type: str | None = None
    message = _safe_message(exc, "Falha não classificada no provedor.")
    if isinstance(response, httpx.Response):
        message, error_type = _response_error(response)
        raw_retry_after = response.headers.get("Retry-After")
        try:
            retry_after = max(0.0, float(raw_retry_after)) if raw_retry_after else None
        except ValueError:
            retry_after = None

    normalized_type = (error_type or "").lower()
    if status in {401, 403} or "auth" in normalized_type or "api_key" in normalized_type:
        kind, retryable = LLMErrorKind.AUTHENTICATION, False
    elif status == 402 or "quota" in normalized_type or "credit" in normalized_type:
        kind, retryable = LLMErrorKind.QUOTA, False
    elif status == 429 or "rate_limit" in normalized_type:
        kind, retryable = LLMErrorKind.RATE_LIMIT, True
    elif status in {400, 404, 413, 422}:
        kind, retryable = LLMErrorKind.INVALID_REQUEST, False
    elif status in {408, 409, 425} or (status is not None and status >= 500):
        kind, retryable = LLMErrorKind.UNAVAILABLE, True
    else:
        kind, retryable = LLMErrorKind.PROVIDER_ERROR, False
    return ProviderCallError(
        provider=provider,
        kind=kind,
        message=message,
        retryable=retryable,
        status_code=status,
        retry_after=retry_after,
    )


def _circuit_open(provider: str) -> bool:
    return _circuits.get(provider, _CircuitState()).open_until > time.monotonic()


def _record_success(provider: str) -> None:
    _circuits.pop(provider, None)


def _record_failure(provider: str, settings: Settings, error: ProviderCallError) -> None:
    # Teto de orçamento não é falha de saúde do provedor: abrir o circuito
    # aqui esconderia o motivo real e impediria o fallback para o CLI.
    if error.kind == LLMErrorKind.INVALID_REQUEST or isinstance(error, BudgetExceededError):
        return
    state = _circuits.setdefault(provider, _CircuitState())
    state.failures += 1
    if state.failures >= max(1, settings.llm_circuit_failure_threshold):
        state.open_until = time.monotonic() + max(1.0, settings.llm_circuit_cooldown_seconds)


async def execute(
    *,
    settings: Settings,
    operation: str,
    requested_model: str,
    model_role: str,
    retries: int,
    timeout: float,
    executor: Executor,
    strategy: str = "balanced",
) -> LLMResult:
    errors: list[ProviderCallError] = []
    enabled = [provider for provider in settings.provider_order if settings.provider_enabled(provider)]
    original_order = {provider: index for index, provider in enumerate(enabled)}
    if strategy == "low-latency":
        enabled.sort(
            key=lambda provider: (
                performance.provider_latency_score(provider) is None,
                performance.provider_latency_score(provider) or 0,
                original_order[provider],
            )
        )
    elif strategy == "low-cost":

        def cost_score(provider: str) -> tuple[bool, float, int]:
            route_for = getattr(settings, "route_for", None)
            route = route_for(provider) if callable(route_for) else None
            costs = [
                value
                for value in (
                    getattr(route, "input_cost_per_million", None),
                    getattr(route, "output_cost_per_million", None),
                )
                if isinstance(value, (int, float))
            ]
            return (not costs, sum(costs), original_order[provider])

        enabled.sort(key=cost_score)
    if not enabled:
        raise RoutingError([])

    attempt_count = 0
    failed_providers: list[str] = []

    for provider in enabled:
        if _circuit_open(provider):
            errors.append(
                ProviderCallError(
                    provider=provider,
                    kind=LLMErrorKind.UNAVAILABLE,
                    message="Circuit breaker temporariamente aberto.",
                    retryable=True,
                )
            )
            continue
        model = requested_model if provider == settings.provider else settings.model_for_provider(provider, model_role)
        attempts_resolver = getattr(settings, "attempts_for_provider", None)
        provider_attempt_limit = (
            attempts_resolver(provider) if callable(attempts_resolver) else settings.llm_max_attempts_per_provider
        )
        attempts_per_provider = min(max(1, retries + 1), max(1, provider_attempt_limit))
        if strategy == "low-latency":
            attempts_per_provider = 1
        timeout_resolver = getattr(settings, "timeout_for_provider", None)
        provider_timeout = (
            timeout_resolver(provider) if callable(timeout_resolver) else settings.llm_request_timeout_seconds
        )
        effective_timeout = min(max(1.0, timeout), max(1.0, provider_timeout))
        for attempt in range(attempts_per_provider):
            attempt_count += 1
            try:
                raw = await asyncio.wait_for(
                    executor(provider, model, effective_timeout),
                    timeout=effective_timeout + 1,
                )
                result = (
                    raw
                    if isinstance(raw, LLMResult)
                    else LLMResult(
                        text=raw,
                        provider=provider,
                        model=model,
                        usage=LLMUsage(),
                    )
                )
                if not result.text.strip():
                    # HTTP 200 com texto vazio quase sempre é modelo de
                    # raciocínio: ele gasta o max_tokens no campo `reasoning` e
                    # devolve content=null com finish_reason="length". A
                    # mensagem genérica "resposta vazia" escondia isso e o
                    # sintoma chegava ao usuário como "LLM indisponível".
                    raise ProviderCallError(
                        provider=provider,
                        kind=LLMErrorKind.PROVIDER_ERROR,
                        message=(
                            f"O provedor retornou resposta vazia para '{model}'. "
                            "Causa provável: modelo de raciocínio consumindo todo o "
                            "orçamento de tokens antes de responder (content=null com "
                            "finish_reason=length). Use um modelo sem raciocínio ou "
                            "aumente max_tokens."
                        ),
                        retryable=True,
                    )
                cost_resolver = getattr(settings, "with_estimated_cost", None)
                if callable(cost_resolver):
                    result = cost_resolver(result)
                _record_success(provider)
                return replace(
                    result,
                    attempts=attempt_count,
                    fallbacks=tuple(dict.fromkeys(failed_providers)),
                    status_code=result.status_code or 200,
                )
            except Exception as exc:  # noqa: BLE001 - fronteira entre SDKs/provedores
                error = classify_error(provider, exc)
                errors.append(error)
                failed_providers.append(provider)
                _record_failure(provider, settings, error)
                if error.kind == LLMErrorKind.INVALID_REQUEST:
                    raise RoutingError(errors) from exc
                if not error.retryable or attempt + 1 >= attempts_per_provider:
                    break
                delay = error.retry_after if error.retry_after is not None else 0.5 * (2**attempt)
                await asyncio.sleep(min(5.0, max(0.0, delay)))

    raise RoutingError(errors)
