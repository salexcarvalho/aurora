"""Wrapper async de LLM — suporta OpenRouter e Anthropic.

Ver docs/specs/04-briefing-engine.md (ADR 0003). Provider definido por
LLM_PROVIDER no .env. Se a chave do provider ativo estiver ausente, `llm_enabled`
é False e o chamador usa o modo degradado.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import NoReturn

import httpx

from app.config import get_settings
from app.schemas.aurora_orchestrator import MODEL_ORCHESTRATOR, MODEL_SUBAGENT
from app.services import (
    ai_provider_store,
    anthropic_messages,
    branding,
    claude_cli,
    llm_runtime,
    llm_usage,
    performance,
)
from app.services.llm_contracts import (
    BudgetExceededError,
    LLMErrorKind,
    LLMResult,
    LLMUsage,
    ProviderCallError,
    RoutingError,
)

_settings = get_settings()
logger = logging.getLogger(__name__)


class LLMUnavailable(RuntimeError):
    pass


class BudgetExhausted(LLMUnavailable):
    """Teto mensal da API atingido e sem CLI da assinatura para assumir."""


_cache: OrderedDict[str, tuple[float, str]] = OrderedDict()
LLMStreamCallback = Callable[[str, dict], Awaitable[None]]


async def _record_usage(result: LLMResult, *, role: str, source: str) -> None:
    await llm_usage.record(
        provider=result.provider,
        model=result.model,
        role=role,
        usage=result.usage,
        source=source,
        ok=True,
    )


async def _apply_budget_policy(model: str, role: str) -> str:
    """Bloqueia (>= 100%) ou degrada para o modelo fast (>= 90%) a API Anthropic."""
    state = await llm_usage.budget_state()
    if state.blocked:
        raise BudgetExceededError(provider=llm_usage.BUDGET_PROVIDER, message=llm_usage.budget_message(state))
    if state.degraded and role in llm_usage.DEGRADABLE_ROLES:
        fast = _settings.aurora_model_for("fast")
        if fast != model:
            logger.warning("llm_budget_degraded", extra={"role": role, "pct": state.pct})
        return fast
    return model


def llm_enabled() -> bool:
    return ai_provider_store.cached_enabled()


def clear_cache() -> None:
    _cache.clear()


def _cache_key(
    *,
    operation: str,
    system: str,
    user: str,
    model: str,
    max_tokens: int,
    route_signature: str = "",
) -> str:
    # Um `None` aqui rebentava com "TypeError: sequence item 2: expected str"
    # lá dentro do join — erro que não diz qual argumento veio errado e que
    # custa tempo de depuração quando aparece no meio de uma falha de LLM.
    for name, value in (("operation", operation), ("model", model), ("system", system), ("user", user)):
        if not isinstance(value, str):
            raise ValueError(f"_cache_key: '{name}' deve ser str, veio {type(value).__name__}")
    raw = "\n".join(
        [operation, route_signature or ",".join(_settings.provider_order), model, str(max_tokens), system, user]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _cache_get(key: str) -> str | None:
    if not _settings.llm_cache_enabled:
        return None
    item = _cache.get(key)
    if not item:
        return None
    created, value = item
    if time.time() - created > _settings.llm_cache_ttl_seconds:
        _cache.pop(key, None)
        return None
    _cache.move_to_end(key)
    return value


def _cache_put(key: str, value: str) -> None:
    if not _settings.llm_cache_enabled:
        return
    _cache[key] = (time.time(), value)
    _cache.move_to_end(key)
    while len(_cache) > _settings.llm_cache_max_entries:
        _cache.popitem(last=False)


async def _complete_anthropic(
    *,
    system: str,
    user: str,
    model: str,
    max_tokens: int,
    timeout: float,
    api_key: str | None = None,
) -> LLMResult:
    """Completion pela Messages API, com prompt caching e custo local."""
    result = await anthropic_messages.run(
        api_key=api_key or _settings.anthropic_api_key,
        model=model,
        system=system,
        user=user,
        max_tokens=max_tokens,
        timeout=timeout,
        cache_system=_settings.anthropic_prompt_cache_enabled,
        max_retries=_settings.anthropic_max_retries,
        retry_base_seconds=_settings.anthropic_retry_base_seconds,
    )
    return LLMResult(
        text=result.text,
        provider="anthropic",
        model=result.model,
        usage=result.usage,
        request_id=result.request_id,
    )


def _usage_from_openai(data: dict) -> LLMUsage:
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    input_tokens = usage.get("input_tokens", usage.get("prompt_tokens"))
    output_tokens = usage.get("output_tokens", usage.get("completion_tokens"))
    total_tokens = usage.get("total_tokens")
    if total_tokens is None and isinstance(input_tokens, int) and isinstance(output_tokens, int):
        total_tokens = input_tokens + output_tokens
    raw_cost = usage.get("cost")
    return LLMUsage(
        input_tokens=input_tokens if isinstance(input_tokens, int) else None,
        output_tokens=output_tokens if isinstance(output_tokens, int) else None,
        total_tokens=total_tokens if isinstance(total_tokens, int) else None,
        cost_usd=float(raw_cost) if isinstance(raw_cost, (int, float)) else None,
    )


def _chat_completion_text(data: dict, provider: str) -> str:
    error = data.get("error")
    if isinstance(error, dict):
        code = error.get("code")
        status_code = int(code) if str(code).isdigit() else None
        if status_code in {401, 403}:
            kind, message, retryable = LLMErrorKind.AUTHENTICATION, "Autenticação recusada pelo provedor.", False
        elif status_code == 402:
            kind, message, retryable = LLMErrorKind.QUOTA, "Créditos ou cota insuficientes no provedor.", False
        elif status_code == 429:
            kind, message, retryable = LLMErrorKind.RATE_LIMIT, "Limite de uso atingido no provedor.", True
        elif status_code is not None and status_code >= 500:
            kind, message, retryable = LLMErrorKind.UNAVAILABLE, "O provedor está temporariamente indisponível.", True
        else:
            kind, message, retryable = LLMErrorKind.PROVIDER_ERROR, "O provedor retornou erro durante a geração.", False
        raise ProviderCallError(
            provider=provider,
            kind=kind,
            message=message,
            retryable=retryable,
            status_code=status_code,
        )
    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise ValueError("Resposta de Chat Completions sem conteúdo.") from exc
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            str(item.get("text", ""))
            for item in content
            if isinstance(item, dict) and item.get("type") in {"text", "output_text"}
        )
    return str(content or "")


async def _complete_openai_compatible(
    *,
    provider: str,
    api_key: str,
    base_url: str,
    system: str,
    user: str,
    model: str,
    max_tokens: int,
    timeout: float,
    extra_headers: dict[str, str] | None = None,
    on_stream_event: LLMStreamCallback | None = None,
) -> LLMResult:
    headers = {"Content-Type": "application/json", **(extra_headers or {})}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    payload = {
        "model": model,
        "max_tokens": max_tokens,
        "stream": on_stream_event is not None,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    url = f"{base_url.rstrip('/')}/chat/completions"
    if on_stream_event is None:
        return await _openai_compatible_plain(
            provider=provider, url=url, headers=headers, payload=payload, model=model, timeout=timeout
        )
    payload["stream_options"] = {"include_usage": True}
    return await _openai_compatible_stream(
        provider=provider,
        url=url,
        headers=headers,
        payload=payload,
        model=model,
        timeout=timeout,
        on_stream_event=on_stream_event,
    )


async def _openai_compatible_plain(
    *, provider: str, url: str, headers: dict[str, str], payload: dict, model: str, timeout: float
) -> LLMResult:
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(url, headers=headers, json=payload)
        response.raise_for_status()
        data = response.json()
    return LLMResult(
        text=_chat_completion_text(data, provider),
        provider=provider,
        model=str(data.get("model") or model),
        usage=_usage_from_openai(data),
        request_id=response.headers.get("x-request-id") or data.get("id"),
        status_code=response.status_code,
    )


_FIRST_TOKEN_DEADLINE_S = 12.0


async def _next_sse_line(lines, started: float, first_token_ms: int | None) -> str | None:
    """Próxima linha do SSE; `None` no fim do stream. O 1º token tem prazo."""
    try:
        if first_token_ms is None:
            remaining = _FIRST_TOKEN_DEADLINE_S - (time.perf_counter() - started)
            if remaining <= 0:
                raise asyncio.TimeoutError("Primeiro token excedeu 12 segundos.")
            return await asyncio.wait_for(lines.__anext__(), timeout=remaining)
        return await lines.__anext__()
    except StopAsyncIteration:
        return None


def _parse_sse_chunk(line: str, provider: str) -> dict | None:
    """Decodifica uma linha `data:` do SSE; ignora ruído e levanta em chunk de erro."""
    if not line.startswith("data:"):
        return None
    raw = line[5:].strip()
    if not raw or raw == "[DONE]":
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    if isinstance(data.get("error"), dict):
        _chat_completion_text(data, provider)
    return data


def _sse_delta_text(data: dict) -> str | None:
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        return None
    delta = choices[0].get("delta") if isinstance(choices[0], dict) else None
    content = delta.get("content") if isinstance(delta, dict) else None
    if not isinstance(content, str) or not content:
        return None
    return content


async def _openai_compatible_stream(
    *,
    provider: str,
    url: str,
    headers: dict[str, str],
    payload: dict,
    model: str,
    timeout: float,
    on_stream_event: LLMStreamCallback,
) -> LLMResult:
    # Chat Completions SSE real: o primeiro delta é entregue ao briefing assim
    # que chega. Nenhum token, prompt ou credencial é escrito em log.
    started = time.perf_counter()
    first_token_ms: int | None = None
    parts: list[str] = []
    usage = LLMUsage()
    effective_model = model
    request_id: str | None = None
    async with httpx.AsyncClient(timeout=timeout) as client:
        async with client.stream("POST", url, headers=headers, json=payload) as response:
            response.raise_for_status()
            request_id = response.headers.get("x-request-id")
            lines = response.aiter_lines().__aiter__()
            while True:
                line = await _next_sse_line(lines, started, first_token_ms)
                if line is None:
                    break
                data = _parse_sse_chunk(line, provider)
                if data is None:
                    continue
                effective_model = str(data.get("model") or effective_model)
                request_id = request_id or data.get("id")
                if data.get("usage"):
                    usage = _usage_from_openai(data)
                content = _sse_delta_text(data)
                if content is None:
                    continue
                if first_token_ms is None:
                    first_token_ms = int((time.perf_counter() - started) * 1000)
                    await on_stream_event(
                        "first_token",
                        {"provider": provider, "model": effective_model, "first_token_ms": first_token_ms},
                    )
                parts.append(content)
                await on_stream_event("delta", {"text": content})

    text = "".join(parts)
    if not text.strip():
        raise ValueError("Resposta de streaming sem conteúdo.")
    await on_stream_event(
        "complete",
        {
            "provider": provider,
            "model": effective_model,
            "duration_ms": int((time.perf_counter() - started) * 1000),
            "first_token_ms": first_token_ms,
            "input_tokens": usage.input_tokens,
            "output_tokens": usage.output_tokens,
        },
    )
    return LLMResult(
        text=text,
        provider=provider,
        model=effective_model,
        usage=usage,
        request_id=request_id,
        first_token_ms=first_token_ms,
        status_code=response.status_code,
    )


async def _complete_openrouter(*, system: str, user: str, model: str, max_tokens: int, timeout: float) -> LLMResult:
    return await _complete_openai_compatible(
        provider="openrouter",
        api_key=_settings.openrouter_api_key,
        base_url=_settings.openrouter_base_url,
        system=system,
        user=user,
        model=model,
        max_tokens=max_tokens,
        timeout=timeout,
        extra_headers={
            "HTTP-Referer": _settings.frontend_origin,
            "X-OpenRouter-Title": branding.active_profile().app_name,
        },
    )


async def _complete_cli(
    *, agent: str, system: str, user: str, model: str, max_tokens: int, timeout: float
) -> LLMResult:
    """Completion pelo CLI autenticado na conta do usuário (sem API key).

    `claude` e `codex` já estão logados na assinatura do usuário. Aqui eles são
    usados só como modelo de linguagem: sem ferramentas, sem repositório e sem
    escrita — ver `desktop_host.cli_chat`.

    Não há `max_tokens` no contrato dos CLIs; o parâmetro é aceito para manter a
    assinatura dos demais executores.
    """
    from app.services import desktop_host

    try:
        result = await desktop_host.cli_chat(
            prompt=user,
            system=system or None,
            agent=agent,
            model=model or None,
            timeout=timeout,
        )
    except desktop_host.DesktopHostUnavailable as exc:
        raise LLMUnavailable(f"CLI '{agent}' indisponível: {exc}") from exc
    except desktop_host.DesktopHostError as exc:
        raise LLMUnavailable(f"CLI '{agent}' falhou: {exc}") from exc

    raw_usage = result.get("usage") if isinstance(result.get("usage"), dict) else {}
    raw_cost = result.get("cost_usd")

    def _int(name: str) -> int | None:
        value = raw_usage.get(name)
        return value if isinstance(value, int) else None

    return LLMResult(
        text=str(result.get("text") or ""),
        provider=f"cli-{agent}",
        model=str(result.get("model") or model or agent),
        usage=LLMUsage(
            input_tokens=_int("input_tokens"),
            output_tokens=_int("output_tokens"),
            cache_read_tokens=_int("cache_read_tokens"),
            cache_write_tokens=_int("cache_write_tokens"),
            # Custo estimado pelo próprio CLI (assinatura): informativo, não
            # entra no teto da API.
            cost_usd=float(raw_cost) if isinstance(raw_cost, (int, float)) else None,
        ),
    )


def _cli_model_for(cli_agent: str, role: str) -> str:
    """Modelo passado ao CLI: o do papel no `claude`; vazio no `codex`.

    Sem `--model` o `claude` usa o padrão da conta (Opus), lento para voz.
    Papel fora de AURORA_ROLES cai no padrão do chief em vez de lançar erro.
    """
    if cli_agent != "claude":
        return ""
    try:
        return _settings.claude_model_for(role)
    except ValueError:
        return _settings.claude_model_for("chief")


async def _complete_claude_cli(*, system: str, user: str, model: str, max_tokens: int, timeout: float) -> LLMResult:
    return await _complete_cli(
        agent="claude", system=system, user=user, model=model, max_tokens=max_tokens, timeout=timeout
    )


async def _complete_codex_cli(*, system: str, user: str, model: str, max_tokens: int, timeout: float) -> LLMResult:
    return await _complete_cli(
        agent="codex", system=system, user=user, model=model, max_tokens=max_tokens, timeout=timeout
    )


async def _complete_nvidia(*, system: str, user: str, model: str, max_tokens: int, timeout: float) -> LLMResult:
    return await _complete_openai_compatible(
        provider="nvidia",
        api_key=_settings.nvidia_api_key,
        base_url=_settings.nvidia_base_url,
        system=system,
        user=user,
        model=model,
        max_tokens=max_tokens,
        timeout=timeout,
    )


async def _complete_compatible(*, system: str, user: str, model: str, max_tokens: int, timeout: float) -> LLMResult:
    return await _complete_openai_compatible(
        provider="compatible",
        api_key=_settings.compatible_api_key,
        base_url=_settings.compatible_base_url,
        system=system,
        user=user,
        model=model,
        max_tokens=max_tokens,
        timeout=timeout,
    )


def _responses_text(data: dict) -> str:
    if isinstance(data.get("output_text"), str):
        return data["output_text"]
    parts: list[str] = []
    for item in data.get("output", []):
        if not isinstance(item, dict):
            continue
        for content in item.get("content", []):
            if isinstance(content, dict) and content.get("type") == "output_text":
                parts.append(str(content.get("text", "")))
    return "".join(parts)


async def _complete_openai(
    *,
    system: str,
    user: str,
    model: str,
    max_tokens: int,
    timeout: float,
    api_key: str | None = None,
    base_url: str | None = None,
) -> LLMResult:
    headers = {
        "Authorization": f"Bearer {api_key or _settings.openai_api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": model,
        "instructions": system,
        "input": user,
        "max_output_tokens": max_tokens,
    }
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(
            f"{(base_url or _settings.openai_base_url).rstrip('/')}/responses",
            headers=headers,
            json=payload,
        )
        response.raise_for_status()
        data = response.json()
    return LLMResult(
        text=_responses_text(data),
        provider="openai",
        model=str(data.get("model") or model),
        usage=_usage_from_openai(data),
        request_id=response.headers.get("x-request-id") or data.get("id"),
    )


async def _describe_image_anthropic(
    *,
    system: str,
    prompt: str,
    image_base64: str,
    media_type: str,
    model: str,
    max_tokens: int,
    timeout: float,
    api_key: str | None = None,
) -> str:
    from anthropic import AsyncAnthropic

    client = AsyncAnthropic(api_key=api_key or _settings.anthropic_api_key)
    resp = await asyncio.wait_for(
        client.messages.create(
            model=model,
            max_tokens=max_tokens,
            system=system,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": media_type,
                                "data": image_base64,
                            },
                        },
                        {"type": "text", "text": prompt},
                    ],
                }
            ],
        ),
        timeout=timeout,
    )
    return "".join(block.text for block in resp.content if block.type == "text")


async def _describe_image_openrouter(
    *,
    system: str,
    prompt: str,
    image_base64: str,
    media_type: str,
    model: str,
    max_tokens: int,
    timeout: float,
) -> str:
    import httpx

    headers = {
        "Authorization": f"Bearer {_settings.openrouter_api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": model,
        "max_tokens": max_tokens,
        "messages": [
            {"role": "system", "content": system},
            {
                "role": "user",
                "content": [
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{media_type};base64,{image_base64}"},
                    },
                    {"type": "text", "text": prompt},
                ],
            },
        ],
    }
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(
            f"{_settings.openrouter_base_url}/chat/completions",
            headers=headers,
            json=payload,
        )
        resp.raise_for_status()
        data = resp.json()
    return data["choices"][0]["message"]["content"]


async def _describe_image_openai_compatible(
    *,
    provider: str,
    api_key: str,
    base_url: str,
    system: str,
    prompt: str,
    image_base64: str,
    media_type: str,
    model: str,
    max_tokens: int,
    timeout: float,
) -> str:
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    payload = {
        "model": model,
        "max_tokens": max_tokens,
        "stream": False,
        "messages": [
            {"role": "system", "content": system},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{media_type};base64,{image_base64}"},
                    },
                ],
            },
        ],
    }
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(
            f"{base_url.rstrip('/')}/chat/completions",
            headers=headers,
            json=payload,
        )
        response.raise_for_status()
        data = response.json()
    return _chat_completion_text(data, provider)


async def _describe_image_nvidia(**kwargs) -> str:
    return await _describe_image_openai_compatible(
        provider="nvidia",
        api_key=_settings.nvidia_api_key,
        base_url=_settings.nvidia_base_url,
        **kwargs,
    )


async def _describe_image_compatible(**kwargs) -> str:
    return await _describe_image_openai_compatible(
        provider="compatible",
        api_key=_settings.compatible_api_key,
        base_url=_settings.compatible_base_url,
        **kwargs,
    )


async def _describe_image_openai(
    *,
    system: str,
    prompt: str,
    image_base64: str,
    media_type: str,
    model: str,
    max_tokens: int,
    timeout: float,
    api_key: str | None = None,
    base_url: str | None = None,
) -> str:
    payload = {
        "model": model,
        "instructions": system,
        "input": [
            {
                "role": "user",
                "content": [
                    {"type": "input_text", "text": prompt},
                    {
                        "type": "input_image",
                        "image_url": f"data:{media_type};base64,{image_base64}",
                    },
                ],
            }
        ],
        "max_output_tokens": max_tokens,
    }
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(
            f"{(base_url or _settings.openai_base_url).rstrip('/')}/responses",
            headers={
                "Authorization": f"Bearer {api_key or _settings.openai_api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
        )
        response.raise_for_status()
        data = response.json()
    return _responses_text(data)


async def _complete_route(
    route: ai_provider_store.ProviderRoute,
    *,
    system: str,
    user: str,
    model: str,
    max_tokens: int,
    timeout: float,
    on_stream_event: LLMStreamCallback | None = None,
) -> LLMResult:
    common = {
        "system": system,
        "user": user,
        "model": model,
        "max_tokens": min(max_tokens, max(1, route.max_output_tokens)),
        "timeout": timeout,
    }
    if route.provider == "openai":
        return await _complete_openai(**common, api_key=route.api_key, base_url=route.base_url)
    if route.provider == "anthropic":
        return await _complete_anthropic(**common, api_key=route.api_key)
    extra_headers = (
        {
            "HTTP-Referer": _settings.frontend_origin,
            "X-OpenRouter-Title": branding.active_profile().app_name,
        }
        if route.provider == "openrouter"
        else None
    )
    return await _complete_openai_compatible(
        **common,
        provider=route.provider,
        api_key=route.api_key,
        base_url=route.base_url,
        extra_headers=extra_headers,
        on_stream_event=on_stream_event,
    )


async def probe_provider(provider: str) -> dict:
    """Executa uma chamada mínima no provedor selecionado, sem fallback."""
    snapshot = await ai_provider_store.get_snapshot()
    if provider not in snapshot.provider_order or not snapshot.provider_enabled(provider):
        return {
            "ok": False,
            "provider": provider,
            "model": "",
            "latency_ms": 0,
            "error_kind": "configuration",
            "message": "O provedor não está habilitado ou não possui credencial válida.",
        }
    route = snapshot.route_for(provider)
    model = route.models["agent"]
    start = time.perf_counter()
    try:
        result = await asyncio.wait_for(
            _complete_route(
                route,
                system="Você é um teste de conectividade.",
                user="Responda apenas OK.",
                model=model,
                max_tokens=16,
                timeout=route.timeout_seconds,
            ),
            timeout=route.timeout_seconds + 1,
        )
        latency = int((time.perf_counter() - start) * 1000)
        performance.record_llm(
            model=result.model,
            operation="probe",
            duration_ms=latency,
            input_tokens_est=10,
            output_tokens_est=performance.estimate_tokens(result.text),
            context_chars=57,
            cache_hit=False,
            success=True,
            provider=result.provider,
            input_tokens_actual=result.usage.input_tokens,
            output_tokens_actual=result.usage.output_tokens,
            cost_usd=result.usage.cost_usd,
        )
        return {
            "ok": True,
            "provider": provider,
            "model": result.model,
            "latency_ms": latency,
            "error_kind": None,
            "message": "Autenticação e conexão validadas.",
        }
    except Exception as exc:  # noqa: BLE001 - normaliza SDKs diferentes
        error = llm_runtime.classify_error(provider, exc)
        return {
            "ok": False,
            "provider": provider,
            "model": model,
            "latency_ms": int((time.perf_counter() - start) * 1000),
            "error_kind": error.kind.value,
            "message": error.safe_message,
        }


async def describe_image(
    *,
    system: str,
    prompt: str,
    image_base64: str,
    media_type: str = "image/jpeg",
    max_tokens: int = 600,
    timeout: float = 60.0,
) -> str:
    """Descreve uma imagem (leitura de tela) com o provider ativo.

    Lança LLMUnavailable quando não há chave ou o modelo ativo não suporta visão.
    O conteúdo da imagem nunca é registrado em log.
    """
    if not llm_enabled():
        raise LLMUnavailable("Nenhuma chave de LLM configurada")
    snapshot = await ai_provider_store.get_snapshot()
    input_tokens = performance.estimate_tokens(system, prompt) + max(1, len(image_base64) // 120)
    start = time.perf_counter()
    executors = {
        "openai": _describe_image_openai,
        "openrouter": _describe_image_openrouter,
        "anthropic": _describe_image_anthropic,
        "nvidia": _describe_image_nvidia,
        "compatible": _describe_image_compatible,
    }

    async def execute_provider(provider: str, model: str, effective_timeout: float):
        route = snapshot.route_for(provider)
        common = {
            "system": system,
            "prompt": prompt,
            "image_base64": image_base64,
            "media_type": media_type,
            "model": model,
            "max_tokens": min(max_tokens, max(1, route.max_output_tokens)),
            "timeout": effective_timeout,
        }
        if snapshot.source == "environment":
            return await executors[provider](**common)
        if provider == "openai":
            return await _describe_image_openai(**common, api_key=route.api_key, base_url=route.base_url)
        if provider == "anthropic":
            return await _describe_image_anthropic(**common, api_key=route.api_key)
        return await _describe_image_openai_compatible(
            **common,
            provider=provider,
            api_key=route.api_key,
            base_url=route.base_url,
        )

    try:
        routed = await llm_runtime.execute(
            settings=snapshot,
            operation="describe_image",
            requested_model=snapshot.model_for_provider(snapshot.provider, "agent"),
            model_role="agent",
            retries=1,
            timeout=timeout,
            executor=execute_provider,
        )
        result = routed.text
        performance.record_llm(
            model=routed.model,
            operation="describe_image",
            duration_ms=int((time.perf_counter() - start) * 1000),
            input_tokens_est=input_tokens,
            output_tokens_est=performance.estimate_tokens(result),
            context_chars=len(system or "") + len(prompt or ""),
            cache_hit=False,
            success=True,
            provider=routed.provider,
        )
        return result
    except RoutingError as exc:
        error_kind = exc.errors[-1].kind.value if exc.errors else "configuration"
        performance.record_llm(
            model=_settings.active_agent_model,
            operation="describe_image",
            duration_ms=int((time.perf_counter() - start) * 1000),
            input_tokens_est=input_tokens,
            output_tokens_est=0,
            context_chars=len(system or "") + len(prompt or ""),
            cache_hit=False,
            success=False,
            error_kind=error_kind,
        )
        raise LLMUnavailable(f"Falha ao analisar a imagem: {exc}") from exc


_ROUTING_STRATEGIES = {"balanced", "low-latency", "high-quality", "low-cost"}
_MODEL_ROLES = {"chief", "agent", "consolidation"}


async def _complete_via_cli_role(*, system: str, user: str, model_role: str, max_tokens: int, timeout: float) -> str:
    """Desvio para o CLI autenticado nos papéis de `cli_roles` (sem matriz de provedores)."""
    cli_agent = (_settings.llm_cli_agent or "claude").strip().lower()
    executor = _complete_claude_cli if cli_agent != "codex" else _complete_codex_cli
    cli_start = time.perf_counter()
    try:
        routed = await executor(
            system=system,
            user=user,
            model=_cli_model_for(cli_agent, model_role),
            max_tokens=max_tokens,
            timeout=timeout,
        )
    except LLMUnavailable:
        await llm_usage.record(
            provider=f"cli-{cli_agent}", model=cli_agent, role=model_role, usage=None, source="cli", ok=False
        )
        raise
    await _record_usage(routed, role=model_role, source="cli")
    performance.record_llm(
        model=routed.model,
        operation="complete",
        duration_ms=int((time.perf_counter() - cli_start) * 1000),
        input_tokens_est=performance.estimate_tokens(system, user),
        output_tokens_est=performance.estimate_tokens(routed.text),
        context_chars=len(system or "") + len(user or ""),
        cache_hit=False,
        success=True,
        provider=routed.provider,
    )
    return routed.text


async def _serve_cached_complete(
    cached: str,
    *,
    model: str,
    input_tokens: int,
    context_chars: int,
    on_stream_event: LLMStreamCallback | None,
) -> str:
    performance.record_llm(
        model=model,
        operation="complete",
        duration_ms=0,
        input_tokens_est=input_tokens,
        output_tokens_est=performance.estimate_tokens(cached),
        context_chars=context_chars,
        cache_hit=True,
        success=True,
    )
    if on_stream_event:
        await on_stream_event("cache_hit", {"model": model})
        await on_stream_event("delta", {"text": cached})
        await on_stream_event("complete", {"model": model, "duration_ms": 0, "first_token_ms": 0})
    return cached


async def _execute_complete_provider(
    snapshot,
    provider: str,
    selected_model: str,
    effective_timeout: float,
    *,
    system: str,
    user: str,
    max_tokens: int,
    model_role: str,
    on_stream_event: LLMStreamCallback | None,
):
    route = snapshot.route_for(provider)
    selected_max_tokens = min(max_tokens, max(1, route.max_output_tokens))
    if provider == llm_usage.BUDGET_PROVIDER:
        selected_model = await _apply_budget_policy(selected_model, model_role)
    if on_stream_event:
        await on_stream_event("provider_selected", {"provider": provider, "model": selected_model})
    # O caminho de ambiente preserva os adaptadores históricos (e sua
    # testabilidade) quando não há stream. Com callback, provedores
    # OpenAI-compatible usam diretamente o transporte SSE real.
    if snapshot.source == "environment" and on_stream_event is None:
        executors = {
            "openai": _complete_openai,
            "openrouter": _complete_openrouter,
            "anthropic": _complete_anthropic,
            "nvidia": _complete_nvidia,
            "compatible": _complete_compatible,
            "claude-cli": _complete_claude_cli,
            "codex-cli": _complete_codex_cli,
        }
        return await executors[provider](
            system=system,
            user=user,
            model=selected_model,
            max_tokens=selected_max_tokens,
            timeout=effective_timeout,
        )
    return await _complete_route(
        route,
        system=system,
        user=user,
        model=selected_model,
        max_tokens=selected_max_tokens,
        timeout=effective_timeout,
        on_stream_event=on_stream_event,
    )


async def _finish_complete_success(
    routed,
    *,
    start: float,
    input_tokens: int,
    context_chars: int,
    routing_strategy: str,
    model_role: str,
    key: str,
    on_stream_event: LLMStreamCallback | None,
) -> str:
    result = routed.text
    duration_ms = int((time.perf_counter() - start) * 1000)
    if on_stream_event:
        output_tokens = routed.usage.output_tokens or performance.estimate_tokens(result)
        generation_seconds = max(
            0.001,
            (duration_ms - (routed.first_token_ms or 0)) / 1000,
        )
        await on_stream_event(
            "routing_completed",
            {
                "provider": routed.provider,
                "model": routed.model,
                "duration_ms": duration_ms,
                "first_token_ms": routed.first_token_ms,
                "input_tokens": routed.usage.input_tokens,
                "output_tokens": routed.usage.output_tokens,
                "tokens_per_second": round(output_tokens / generation_seconds, 2),
                "attempts": routed.attempts,
                "fallbacks": list(routed.fallbacks),
                "status_code": routed.status_code,
                "strategy": routing_strategy,
                "context_chars": context_chars,
            },
        )
    performance.record_llm(
        model=routed.model,
        operation="complete",
        duration_ms=int((time.perf_counter() - start) * 1000),
        input_tokens_est=input_tokens,
        output_tokens_est=performance.estimate_tokens(result),
        context_chars=context_chars,
        cache_hit=False,
        success=True,
        provider=routed.provider,
        input_tokens_actual=routed.usage.input_tokens,
        output_tokens_actual=routed.usage.output_tokens,
        cost_usd=routed.usage.cost_usd,
        first_token_ms=routed.first_token_ms,
        attempts=routed.attempts,
        fallbacks=routed.fallbacks,
        status_code=routed.status_code,
        strategy=routing_strategy,
    )
    await _record_usage(routed, role=model_role, source="api")
    _cache_put(key, result)
    return result


async def _try_cli_fallback(
    exc: RoutingError,
    budget_error: BudgetExceededError | None,
    *,
    system: str,
    user: str,
    model_role: str,
    max_tokens: int,
    timeout: float,
) -> str | None:
    """Último recurso: o CLI autenticado na conta do usuário.

    Ele não entra em `provider_order` porque não tem chave nem modelo
    configurável, mas serve como rede de proteção — é justamente quando o
    provedor remoto falhou que ter a assinatura local vale. Devolve `None` se
    não houver fallback aplicável ou se o CLI também falhar.
    """
    cli_fallback = (_settings.llm_cli_fallback or "").strip().lower()
    if budget_error is not None and cli_fallback not in {"claude", "codex"}:
        # Teto atingido: a assinatura (CLI claude) assume mesmo sem
        # LLM_CLI_FALLBACK configurado — é a política do orçamento.
        cli_fallback = "claude"
    if cli_fallback not in {"claude", "codex"} or model_role in _settings.cli_roles:
        return None
    executor = _complete_codex_cli if cli_fallback == "codex" else _complete_claude_cli
    try:
        fallback_start = time.perf_counter()
        routed = await executor(
            system=system,
            user=user,
            model=_cli_model_for(cli_fallback, model_role),
            max_tokens=max_tokens,
            timeout=timeout,
        )
    except LLMUnavailable:
        return None  # CLI também falhou: segue para o erro original.
    logger.warning(
        "llm_cli_fallback_used",
        extra={"cli": cli_fallback, "original_error": str(exc)[:200]},
    )
    await _record_usage(routed, role=model_role, source="cli")
    performance.record_llm(
        model=routed.model,
        operation="complete",
        duration_ms=int((time.perf_counter() - fallback_start) * 1000),
        input_tokens_est=performance.estimate_tokens(system, user),
        output_tokens_est=performance.estimate_tokens(routed.text),
        context_chars=len(system or "") + len(user or ""),
        cache_hit=False,
        success=True,
        provider=routed.provider,
    )
    return routed.text


async def _raise_complete_failure(
    exc: RoutingError,
    budget_error: BudgetExceededError | None,
    *,
    start: float,
    model: str,
    model_role: str,
    input_tokens: int,
    context_chars: int,
    routing_strategy: str,
    on_stream_event: LLMStreamCallback | None,
) -> NoReturn:
    error_kind = exc.errors[-1].kind.value if exc.errors else "configuration"
    last_error = exc.errors[-1] if exc.errors else None
    if last_error is not None and not isinstance(last_error, BudgetExceededError):
        await llm_usage.record(
            provider=last_error.provider,
            model=model,
            role=model_role,
            usage=None,
            source="api",
            ok=False,
        )
    if on_stream_event:
        await on_stream_event(
            "routing_failed",
            {
                "error_kind": error_kind,
                "message": last_error.safe_message if last_error else "Nenhum provedor habilitado.",
                "status_code": last_error.status_code if last_error else None,
                "retry_after": last_error.retry_after if last_error else None,
                "attempts": len(exc.errors),
                "fallbacks": list(dict.fromkeys(error.provider for error in exc.errors[:-1])),
                "strategy": routing_strategy,
            },
        )
    performance.record_llm(
        model=model,
        operation="complete",
        duration_ms=int((time.perf_counter() - start) * 1000),
        input_tokens_est=input_tokens,
        output_tokens_est=0,
        context_chars=context_chars,
        cache_hit=False,
        success=False,
        error_kind=error_kind,
        attempts=len(exc.errors),
        fallbacks=tuple(dict.fromkeys(error.provider for error in exc.errors[:-1])),
        status_code=last_error.status_code if last_error else None,
        strategy=routing_strategy,
    )
    if budget_error is not None and all(isinstance(error, BudgetExceededError) for error in exc.errors):
        raise BudgetExhausted(f"{budget_error.safe_message} O CLI da assinatura (claude) não está disponível.") from exc
    raise LLMUnavailable(f"Falha ao chamar o LLM: {exc}") from exc


async def complete(
    *,
    system: str,
    user: str,
    model: str,
    max_tokens: int = 1024,
    timeout: float = 60.0,
    retries: int = 1,
    model_role: str = "agent",
    on_stream_event: LLMStreamCallback | None = None,
    strategy: str | None = None,
) -> str:
    """Roteia pelos provedores configurados e retorna somente o texto."""
    if not llm_enabled():
        raise LLMUnavailable("Nenhuma chave de LLM configurada")
    snapshot = await ai_provider_store.get_snapshot()
    routing_strategy = strategy or _settings.llm_routing_strategy
    if routing_strategy not in _ROUTING_STRATEGIES:
        raise ValueError("strategy inválida")

    if model_role not in _MODEL_ROLES:
        raise ValueError("model_role inválido")

    # Desvio para o CLI autenticado antes da matriz de provedores: `claude` e
    # `codex` não têm chave nem modelo configurável, então não cabem nela. Vale
    # só para os papéis escolhidos — normalmente conversa e consolidação.
    if model_role in _settings.cli_roles:
        return await _complete_via_cli_role(
            system=system, user=user, model_role=model_role, max_tokens=max_tokens, timeout=timeout
        )
    max_tokens = min(max(1, max_tokens), max(1, snapshot.llm_max_output_tokens))

    input_tokens = performance.estimate_tokens(system, user)
    context_chars = len(system or "") + len(user or "")
    key = _cache_key(
        operation="complete",
        system=system,
        user=user,
        model=model,
        max_tokens=max_tokens,
        route_signature="|".join(
            f"{provider}:{snapshot.model_for_provider(provider, model_role)}"
            for provider in snapshot.provider_order
            if snapshot.provider_enabled(provider)
        ),
    )
    cached = _cache_get(key)
    if cached is not None:
        return await _serve_cached_complete(
            cached,
            model=model,
            input_tokens=input_tokens,
            context_chars=context_chars,
            on_stream_event=on_stream_event,
        )

    async def execute_provider(provider: str, selected_model: str, effective_timeout: float):
        return await _execute_complete_provider(
            snapshot,
            provider,
            selected_model,
            effective_timeout,
            system=system,
            user=user,
            max_tokens=max_tokens,
            model_role=model_role,
            on_stream_event=on_stream_event,
        )

    start = time.perf_counter()
    try:
        routed = await llm_runtime.execute(
            settings=snapshot,
            operation="complete",
            requested_model=(
                snapshot.model_for_provider(snapshot.provider, model_role) if snapshot.source == "database" else model
            ),
            model_role=model_role,
            retries=retries,
            timeout=timeout,
            executor=execute_provider,
            strategy=routing_strategy,
        )
        return await _finish_complete_success(
            routed,
            start=start,
            input_tokens=input_tokens,
            context_chars=context_chars,
            routing_strategy=routing_strategy,
            model_role=model_role,
            key=key,
            on_stream_event=on_stream_event,
        )
    except RoutingError as exc:
        budget_error = next((error for error in exc.errors if isinstance(error, BudgetExceededError)), None)
        fallback_text = await _try_cli_fallback(
            exc,
            budget_error,
            system=system,
            user=user,
            model_role=model_role,
            max_tokens=max_tokens,
            timeout=timeout,
        )
        if fallback_text is not None:
            return fallback_text
        await _raise_complete_failure(
            exc,
            budget_error,
            start=start,
            model=model,
            model_role=model_role,
            input_tokens=input_tokens,
            context_chars=context_chars,
            routing_strategy=routing_strategy,
            on_stream_event=on_stream_event,
        )


@dataclass(frozen=True)
class ConverseResult:
    text: str
    provider: str
    model: str
    role: str
    source: str  # "claude_cli" (assinatura) | "api" | "cli" (host agent)
    usage: LLMUsage
    latency_ms: int
    iterations: int = 1
    tool_calls: tuple[str, ...] = ()
    stop_reason: str | None = None
    degraded: bool = False
    fallback_reason: str | None = None


class SubscriptionError(LLMUnavailable):
    """Falha do cérebro por assinatura (CLI claude), com tipo para o status/teste."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind


# Último caminho que respondeu (memória do processo): alimenta `brain_provider` do status.
_last_route: dict[str, str | None] = {"active": None, "fallback_reason": None}


def last_brain_route() -> dict[str, str | None]:
    return dict(_last_route)


def _note_route(active: str, fallback_reason: str | None) -> None:
    _last_route.update(active=active, fallback_reason=fallback_reason)


async def _anthropic_api_key() -> str:
    snapshot = await ai_provider_store.get_snapshot()
    if llm_usage.BUDGET_PROVIDER in snapshot.provider_order:
        route = snapshot.route_for(llm_usage.BUDGET_PROVIDER)
        if route.api_key:
            return route.api_key
    return (_settings.anthropic_api_key or "").strip()


async def anthropic_key_configured() -> bool:
    """Só o booleano — a chave nunca sai deste módulo."""
    return bool(await _anthropic_api_key())


def _history_as_text(history: list[dict] | None, user: str) -> str:
    """Fallback CLI: serializa o histórico (texto) antes da mensagem atual."""
    lines = []
    for item in history or []:
        content = str(item.get("content") or "").strip()
        if content and item.get("role") in {"user", "assistant"}:
            lines.append(f"{'Usuário' if item['role'] == 'user' else 'Aurora'}: {content}")
    if not lines:
        return user
    return "Conversa até aqui:\n" + "\n".join(lines) + f"\n\nMensagem atual do usuário:\n{user}"


async def converse(
    *,
    system: str,
    user: str,
    role: str = "agent",
    history: list[dict] | None = None,
    tools: list[anthropic_messages.ToolSpec] | None = None,
    max_iterations: int | None = None,
    max_tokens: int = 1024,
    timeout: float | None = None,
) -> ConverseResult:
    """Conversa da Aurora com tool use, roteada por `AURORA_LLM_PROVIDER` (ADR 0022).

    - `claude_cli` (padrão): assinatura Claude pelo CLI `claude`, sem custo por token.
    - `anthropic_api`: Messages API com prompt caching e teto mensal (ADR 0019): >= 90% degrada
      para o modelo fast, >= 100% bloqueia a API e cai para o CLI do host (sem ferramentas).
    - `auto`: tenta o CLI; só cota/indisponibilidade/sem token caem para a API (motivo em
      `fallback_reason`). Autenticação inválida e timeout NÃO trocam de provedor.

    Toda chamada é contabilizada em `llm_usage` (provider `claude_cli` ou `anthropic`).

    `history` (opcional) são os turnos anteriores como `{"role", "content"}` de texto. No CLI do
    host (sem mensagens estruturadas) o histórico vira texto no prompt.
    """
    if role not in {"chief", "agent", "consolidation", "fast"}:
        raise ValueError("role inválido")
    mode = _settings.aurora_llm_provider
    started = time.perf_counter()
    fallback_reason: str | None = None
    if mode in {"claude_cli", "auto"}:
        try:
            return await _converse_claude_cli(
                system=system,
                user=user,
                role=role,
                history=history,
                tools=tools,
                max_iterations=max_iterations,
                timeout=timeout,
                started=started,
            )
        except claude_cli.ClaudeCliError as exc:
            logger.warning("aurora_claude_cli_failed", extra={"kind": exc.kind})
            if not exc.fallback_eligible:
                raise SubscriptionError(exc.kind, exc.message) from exc
            fallback_reason = f"claude_cli ({exc.kind}): {exc.message}"
            if mode == "claude_cli" or not await _anthropic_api_key():
                # Terceira opção: CLI do host agent (se habilitado). Sem ele, o erro tipado sobe.
                try:
                    return await _converse_host_cli(
                        system=system,
                        user=user,
                        role=role,
                        history=history,
                        max_tokens=max_tokens,
                        timeout=float(timeout or _settings.llm_request_timeout_seconds),
                        started=started,
                        fallback_reason=fallback_reason,
                        degraded=False,
                    )
                except LLMUnavailable:
                    pass
                extra = "" if mode == "claude_cli" else " Sem ANTHROPIC_API_KEY para o fallback."
                raise SubscriptionError(exc.kind, exc.message + extra) from exc
    return await _converse_api(
        system=system,
        user=user,
        role=role,
        history=history,
        tools=tools,
        max_iterations=max_iterations,
        max_tokens=max_tokens,
        timeout=timeout,
        started=started,
        fallback_reason=fallback_reason,
    )


async def _converse_claude_cli(
    *,
    system: str,
    user: str,
    role: str,
    history: list[dict] | None,
    tools: list[anthropic_messages.ToolSpec] | None,
    max_iterations: int | None,
    timeout: float | None,
    started: float,
) -> ConverseResult:
    model = _settings.claude_model_for(role)
    try:
        result = await claude_cli.run(
            system=system,
            user=user,
            history=history,
            model=model,
            timeout=timeout,
            tools=tools,
            max_iterations=max_iterations or _settings.anthropic_tool_max_iterations,
        )
    except claude_cli.ClaudeCliError as exc:
        claude_cli.record_check(False, exc.message)
        await llm_usage.record(provider=claude_cli.PROVIDER, model=model, role=role, usage=None, source="cli", ok=False)
        raise
    claude_cli.record_check(True, "ok")
    latency_ms = int((time.perf_counter() - started) * 1000)
    await llm_usage.record(
        provider=claude_cli.PROVIDER, model=result.model, role=role, usage=result.usage, source="cli", ok=True
    )
    performance.record_llm(
        model=result.model,
        operation="converse",
        duration_ms=latency_ms,
        input_tokens_est=performance.estimate_tokens(system, user),
        output_tokens_est=performance.estimate_tokens(result.text),
        context_chars=len(system or "")
        + len(user or "")
        + sum(len(str(h.get("content") or "")) for h in history or []),
        cache_hit=bool(result.usage.cache_read_tokens),
        success=True,
        provider=claude_cli.PROVIDER,
        input_tokens_actual=result.usage.input_tokens,
        output_tokens_actual=result.usage.output_tokens,
        cost_usd=0.0,
    )
    _note_route("claude_cli", None)
    return ConverseResult(
        text=result.text,
        provider=claude_cli.PROVIDER,
        model=result.model,
        role=role,
        source="claude_cli",
        usage=result.usage,
        latency_ms=latency_ms,
        iterations=result.iterations,
        tool_calls=result.tool_calls,
        stop_reason=result.stop_reason,
    )


# --- Estúdio de Prompt (ADR 0027) ---------------------------------------------------------------
# Perfil travado em `claude_cli`: ignora AURORA_LLM_PROVIDER e nunca cai para API Anthropic, OpenRouter
# nem CLI do host (um erro de cota/autenticação sobe tipado e a rodada falha). Os modelos vêm do papel.
STUDIO_ROLE_MODELS = {"studio_reviewer": MODEL_SUBAGENT, "studio_chief": MODEL_ORCHESTRATOR}


@dataclass(frozen=True)
class StudioResult:
    data: dict
    model: str
    role: str
    usage: LLMUsage
    latency_ms: int


def _reset_partial(on_partial: Callable[[str], None]) -> None:
    """Texto vazio avisa o consumidor do parcial que recomeçou; falha do callback nunca derruba a chamada."""
    try:
        on_partial("")
    except Exception as exc:  # o parcial é cortesia: só o tipo vai ao log
        logger.warning("studio_partial_reset_failed", extra={"error_type": type(exc).__name__})


async def _studio_call(
    *,
    system: str,
    user: str,
    model: str,
    timeout: float,
    schema: dict | None,
    on_partial: Callable[[str], None] | None,
) -> claude_cli.StudioReply:
    """Chamada do perfil `studio`; com `on_partial` tenta o stream e, se SÓ o stream falhar, repete sem ele.

    Cota, autenticação, timeout e saída inválida não repetem (gastariam a assinatura duas vezes): só `kind="stream"`
    (CLI sem as flags, nenhuma linha de resultado, linha enorme) cai para a chamada sem stream, e o `claude_cli` só
    emite esse tipo se nenhum texto parcial chegou. Com texto já recebido a falha propaga (a chamada foi cobrada).
    Ao cair no fallback, `on_partial("")` apaga o parcial anterior.
    """
    if on_partial is not None and get_settings().studio_stream_partial_enabled:
        try:
            return await claude_cli.call_studio_stream(
                system=system, user=user, model=model, timeout=timeout, on_text=on_partial, schema=schema
            )
        except claude_cli.ClaudeCliError as exc:
            if exc.kind != claude_cli.KIND_STREAM:
                raise
            logger.warning("studio_stream_fallback", extra={"model": model})
            _reset_partial(on_partial)
    return await claude_cli.call_studio(system=system, user=user, model=model, timeout=timeout, schema=schema)


async def studio_complete(
    *,
    role: str,
    system: str,
    user: str,
    timeout: float,
    schema: dict | None = None,
    on_partial: Callable[[str], None] | None = None,
) -> StudioResult:
    """Uma chamada do Estúdio (revisor Sonnet ou consolidação Opus), sempre pela assinatura Claude.

    Contabiliza em `llm_usage` (`provider=claude_cli`, `source=cli`, custo 0). Só ids, papel, modelo e
    tamanhos são registrados: o conteúdo do prompt nunca vai a log nem a métrica. `on_partial(texto_acumulado)`
    (v3, só o consolidador) recebe o texto do modelo enquanto ele cresce; o resultado é sempre o do fim da chamada.
    """
    model = STUDIO_ROLE_MODELS.get(role)
    if model is None:
        raise ValueError("papel do Estúdio inválido")
    started = time.perf_counter()
    try:
        reply = await _studio_call(
            system=system, user=user, model=model, timeout=timeout, schema=schema, on_partial=on_partial
        )
    except claude_cli.ClaudeCliError as exc:
        claude_cli.record_check(False, exc.message)
        await llm_usage.record(provider=claude_cli.PROVIDER, model=model, role=role, usage=None, source="cli", ok=False)
        raise SubscriptionError(exc.kind, exc.message) from exc
    claude_cli.record_check(True, "ok")
    latency_ms = int((time.perf_counter() - started) * 1000)
    await llm_usage.record(
        provider=claude_cli.PROVIDER, model=reply.model, role=role, usage=reply.usage, source="cli", ok=True
    )
    performance.record_llm(
        model=reply.model,
        operation="studio",
        duration_ms=latency_ms,
        input_tokens_est=performance.estimate_tokens(system, user),
        output_tokens_est=reply.usage.output_tokens or 0,
        context_chars=len(system) + len(user),
        cache_hit=bool(reply.usage.cache_read_tokens),
        success=True,
        provider=claude_cli.PROVIDER,
        input_tokens_actual=reply.usage.input_tokens,
        output_tokens_actual=reply.usage.output_tokens,
        cost_usd=0.0,
    )
    return StudioResult(data=reply.data, model=reply.model, role=role, usage=reply.usage, latency_ms=latency_ms)


async def _converse_host_cli(
    *,
    system: str,
    user: str,
    role: str,
    history: list[dict] | None,
    max_tokens: int,
    timeout: float,
    started: float,
    fallback_reason: str | None,
    degraded: bool,
) -> ConverseResult:
    """CLI `claude` do host agent (desktop_host): sem ferramentas. Levanta LLMUnavailable."""
    routed = await _complete_claude_cli(
        system=system,
        user=_history_as_text(history, user),
        model=_cli_model_for("claude", role),
        max_tokens=max_tokens,
        timeout=timeout,
    )
    await _record_usage(routed, role=role, source="cli")
    _note_route("host_cli", fallback_reason)
    return ConverseResult(
        text=routed.text,
        provider=routed.provider,
        model=routed.model,
        role=role,
        source="cli",
        usage=routed.usage,
        latency_ms=int((time.perf_counter() - started) * 1000),
        degraded=degraded,
        fallback_reason=fallback_reason,
    )


async def _converse_api(
    *,
    system: str,
    user: str,
    role: str,
    history: list[dict] | None,
    tools: list[anthropic_messages.ToolSpec] | None,
    max_iterations: int | None,
    max_tokens: int,
    timeout: float | None,
    started: float,
    fallback_reason: str | None,
) -> ConverseResult:
    effective_timeout = float(timeout or _settings.llm_request_timeout_seconds)
    state = await llm_usage.budget_state()

    if state.blocked:
        try:
            return await _converse_host_cli(
                system=system,
                user=user,
                role=role,
                history=history,
                max_tokens=max_tokens,
                timeout=effective_timeout,
                started=started,
                fallback_reason=fallback_reason,
                degraded=True,
            )
        except LLMUnavailable as exc:
            raise BudgetExhausted(
                f"{llm_usage.budget_message(state)} O CLI da assinatura (claude) não está disponível."
            ) from exc

    api_key = await _anthropic_api_key()
    if not api_key:
        raise LLMUnavailable("ANTHROPIC_API_KEY não configurada no .env (reinicie o backend após definir).")

    model = _settings.aurora_model_for(role)
    degraded = state.degraded and role in llm_usage.DEGRADABLE_ROLES
    if degraded:
        model = _settings.aurora_model_for("fast")
    try:
        result = await anthropic_messages.run(
            api_key=api_key,
            model=model,
            system=system,
            user=user,
            history=history,
            max_tokens=min(max(1, max_tokens), max(1, _settings.llm_max_output_tokens)),
            timeout=effective_timeout,
            tools=tools,
            max_iterations=max_iterations or _settings.anthropic_tool_max_iterations,
            cache_system=_settings.anthropic_prompt_cache_enabled,
            max_retries=_settings.anthropic_max_retries,
            retry_base_seconds=_settings.anthropic_retry_base_seconds,
        )
    except Exception as exc:  # noqa: BLE001 - normaliza o SDK na fronteira
        await llm_usage.record(provider="anthropic", model=model, role=role, usage=None, source="api", ok=False)
        error = llm_runtime.classify_error("anthropic", exc)
        raise LLMUnavailable(f"Falha ao chamar o Claude ({error.kind.value}): {error.safe_message}") from exc

    latency_ms = int((time.perf_counter() - started) * 1000)
    await llm_usage.record(
        provider="anthropic", model=result.model, role=role, usage=result.usage, source="api", ok=True
    )
    performance.record_llm(
        model=result.model,
        operation="converse",
        duration_ms=latency_ms,
        input_tokens_est=performance.estimate_tokens(system, user),
        output_tokens_est=performance.estimate_tokens(result.text),
        context_chars=len(system or "")
        + len(user or "")
        + sum(len(str(h.get("content") or "")) for h in history or []),
        cache_hit=bool(result.usage.cache_read_tokens),
        success=True,
        provider="anthropic",
        input_tokens_actual=result.usage.input_tokens,
        output_tokens_actual=result.usage.output_tokens,
        cost_usd=result.usage.cost_usd,
    )
    _note_route("anthropic_api", fallback_reason)
    return ConverseResult(
        text=result.text,
        provider="anthropic",
        model=result.model,
        role=role,
        source="api",
        usage=result.usage,
        latency_ms=latency_ms,
        iterations=result.iterations,
        tool_calls=result.tool_calls,
        stop_reason=result.stop_reason,
        degraded=degraded,
        fallback_reason=fallback_reason,
    )
