"""Transporte da Messages API da Anthropic para a Aurora.

- Prompt caching: o system prompt vai como bloco com `cache_control`
  (ephemeral). Como a ordem de cache é tools → system → messages, o mesmo
  breakpoint cobre a lista de ferramentas.
- Tool use: laço até `stop_reason != "tool_use"`, com teto de iterações.
- Retry com backoff exponencial (+ `retry-after`) em 408/409/429/5xx/529,
  timeout e erro de conexão. O SDK roda com `max_retries=0` para que só
  este laço decida quando tentar de novo.
- Custo calculado localmente (llm_pricing) por requisição e somado.

Nenhum prompt, resposta ou chave é escrito em log.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import random
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from app.services import llm_pricing
from app.services.llm_contracts import LLMUsage

logger = logging.getLogger(__name__)

PROVIDER = "anthropic"
RETRYABLE_STATUS = frozenset({408, 409, 429, 500, 502, 503, 504, 529})
_MAX_BACKOFF_SECONDS = 30.0
_TOOL_RESULT_MAX_CHARS = 20_000

ToolHandler = Callable[[dict], Any | Awaitable[Any]]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_schema: dict
    handler: ToolHandler

    def as_param(self) -> dict:
        return {"name": self.name, "description": self.description, "input_schema": self.input_schema}


@dataclass(frozen=True)
class MessagesResult:
    text: str
    model: str
    usage: LLMUsage
    stop_reason: str | None
    iterations: int
    tool_calls: tuple[str, ...] = field(default_factory=tuple)
    request_id: str | None = None


def agora_tool(timezone_name: str = "America/Sao_Paulo") -> ToolSpec:
    """Ferramenta de exemplo: data e hora atuais no fuso do usuário."""

    def _agora(_: dict) -> dict:
        now = datetime.now(ZoneInfo(timezone_name))
        return {"iso": now.isoformat(timespec="seconds"), "timezone": timezone_name, "weekday": now.strftime("%A")}

    return ToolSpec(
        name="agora",
        description="Devolve a data e a hora atuais (ISO 8601) no fuso horário do usuário.",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        handler=_agora,
    )


def _status_of(exc: BaseException) -> int | None:
    status = getattr(exc, "status_code", None)
    if status is None:
        status = getattr(getattr(exc, "response", None), "status_code", None)
    return int(status) if isinstance(status, int) else None


def _retry_after(exc: BaseException) -> float | None:
    headers = getattr(getattr(exc, "response", None), "headers", None)
    if not headers:
        return None
    raw = headers.get("retry-after") if hasattr(headers, "get") else None
    try:
        return max(0.0, float(raw)) if raw is not None else None
    except (TypeError, ValueError):
        return None


def is_retryable(exc: BaseException) -> bool:
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
        return True
    name = exc.__class__.__name__
    if name in {"APIConnectionError", "APITimeoutError", "ConnectError", "ReadTimeout"}:
        return True
    status = _status_of(exc)
    return status is not None and (status in RETRYABLE_STATUS or status >= 500)


async def create_with_retry(
    client: Any,
    *,
    max_retries: int,
    base_delay: float,
    timeout: float,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    **kwargs: Any,
) -> Any:
    attempt = 0
    while True:
        try:
            return await asyncio.wait_for(client.messages.create(**kwargs), timeout=timeout)
        except Exception as exc:  # noqa: BLE001 - SDK lança hierarquia própria
            if attempt >= max_retries or not is_retryable(exc):
                raise
            delay = _retry_after(exc)
            if delay is None:
                delay = base_delay * (2**attempt) + random.uniform(0, base_delay / 2 if base_delay else 0)
            delay = min(_MAX_BACKOFF_SECONDS, max(0.0, delay))
            logger.warning(
                "anthropic_retry",
                extra={"attempt": attempt + 1, "status": _status_of(exc), "error": exc.__class__.__name__},
            )
            attempt += 1
            await sleep(delay)


def _get(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _block_to_param(block: Any) -> dict:
    """Converte o bloco de resposta em parâmetro para o turno seguinte.

    Blocos de raciocínio (thinking) precisam voltar intactos, com assinatura,
    quando há tool use — por isso o fallback é o dump completo do SDK.
    """
    kind = _get(block, "type")
    if kind == "text":
        return {"type": "text", "text": _get(block, "text", "")}
    if kind == "tool_use":
        return {
            "type": "tool_use",
            "id": _get(block, "id"),
            "name": _get(block, "name"),
            "input": _get(block, "input") or {},
        }
    if isinstance(block, dict):
        return block
    dump = getattr(block, "model_dump", None)
    if callable(dump):
        return dict(dump(exclude_none=True, mode="json"))
    return {"type": kind}


async def run_tool(spec: ToolSpec | None, name: str, payload: dict) -> tuple[str, bool]:
    if spec is None:
        return f"Ferramenta desconhecida: {name}", True
    try:
        value = spec.handler(payload or {})
        if inspect.isawaitable(value):
            value = await value
    except Exception as exc:  # noqa: BLE001 - erro da ferramenta volta ao modelo
        return f"Falha ao executar {name}: {exc.__class__.__name__}", True
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    return text[:_TOOL_RESULT_MAX_CHARS], False


def _sum_usage(total: dict, usage: Any) -> None:
    for key, attr in (
        ("input_tokens", "input_tokens"),
        ("output_tokens", "output_tokens"),
        ("cache_read_tokens", "cache_read_input_tokens"),
        ("cache_write_tokens", "cache_creation_input_tokens"),
    ):
        value = _get(usage, attr)
        if isinstance(value, int):
            total[key] = total.get(key, 0) + value


def history_params(history: list[dict] | None, *, cache: bool) -> list[dict]:
    """Histórico de texto (role/content) como mensagens da API.

    O último bloco ganha `cache_control` (breakpoint): o prefixo system + ferramentas + conversa até
    ali é reaproveitado no turno seguinte. Mensagens vazias ou com papel inválido são descartadas.
    """
    out: list[dict] = []
    for item in history or []:
        role, content = item.get("role"), item.get("content")
        if role in {"user", "assistant"} and isinstance(content, str) and content.strip():
            out.append({"role": role, "content": [{"type": "text", "text": content}]})
    if cache and out:
        out[-1]["content"][-1]["cache_control"] = {"type": "ephemeral"}
    return out


def make_client(api_key: str, timeout: float) -> Any:
    from anthropic import AsyncAnthropic

    return AsyncAnthropic(api_key=api_key, max_retries=0, timeout=timeout)


async def run(
    *,
    api_key: str,
    model: str,
    system: str,
    user: str | None = None,
    messages: list[dict] | None = None,
    history: list[dict] | None = None,
    max_tokens: int = 1024,
    timeout: float = 60.0,
    tools: list[ToolSpec] | None = None,
    max_iterations: int = 6,
    cache_system: bool = True,
    max_retries: int = 3,
    retry_base_seconds: float = 1.0,
    client: Any | None = None,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> MessagesResult:
    if messages is None:
        if user is None:
            raise ValueError("Informe `user` ou `messages`.")
        messages = [*history_params(history, cache=cache_system), {"role": "user", "content": user}]
    else:
        messages = list(messages)
    client = client or make_client(api_key, timeout)
    system_param: Any = system
    if system and cache_system:
        system_param = [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
    by_name = {tool.name: tool for tool in tools or []}
    request: dict[str, Any] = {"model": model, "max_tokens": max_tokens}
    if system:
        request["system"] = system_param
    if by_name:
        request["tools"] = [tool.as_param() for tool in by_name.values()]

    totals: dict[str, int] = {}
    cost: float | None = 0.0
    tool_calls: list[str] = []
    text_parts: list[str] = []
    stop_reason: str | None = None
    effective_model = model
    request_id: str | None = None
    iterations = 0

    for iterations in range(1, max(1, max_iterations) + 1):  # noqa: B007 - usado após o laço
        response = await create_with_retry(
            client,
            max_retries=max_retries,
            base_delay=retry_base_seconds,
            timeout=timeout,
            sleep=sleep,
            messages=messages,
            **request,
        )
        effective_model = str(_get(response, "model") or model)
        request_id = _get(response, "id") or request_id
        usage = _get(response, "usage")
        per_request: dict[str, int] = {}
        _sum_usage(per_request, usage)
        _sum_usage(totals, usage)
        request_cost = llm_pricing.compute_cost(
            PROVIDER,
            effective_model,
            input_tokens=per_request.get("input_tokens"),
            output_tokens=per_request.get("output_tokens"),
            cache_read_tokens=per_request.get("cache_read_tokens"),
            cache_write_tokens=per_request.get("cache_write_tokens"),
        )
        cost = None if cost is None or request_cost is None else cost + request_cost

        content = list(_get(response, "content") or [])
        text_parts = [str(_get(block, "text", "")) for block in content if _get(block, "type") == "text"]
        stop_reason = _get(response, "stop_reason")
        if stop_reason != "tool_use":
            break
        tool_uses = [block for block in content if _get(block, "type") == "tool_use"]
        if not tool_uses or iterations >= max_iterations:
            stop_reason = "max_iterations" if tool_uses else stop_reason
            break
        messages.append({"role": "assistant", "content": [_block_to_param(block) for block in content]})
        results = []
        for block in tool_uses:
            name = str(_get(block, "name") or "")
            tool_calls.append(name)
            output, is_error = await run_tool(by_name.get(name), name, _get(block, "input") or {})
            item = {"type": "tool_result", "tool_use_id": _get(block, "id"), "content": output}
            if is_error:
                item["is_error"] = True
            results.append(item)
        messages.append({"role": "user", "content": results})

    return MessagesResult(
        text="".join(text_parts),
        model=effective_model,
        usage=LLMUsage(
            input_tokens=totals.get("input_tokens"),
            output_tokens=totals.get("output_tokens"),
            total_tokens=(totals.get("input_tokens", 0) + totals.get("output_tokens", 0)) or None,
            cost_usd=round(cost, 8) if cost is not None else None,
            cache_read_tokens=totals.get("cache_read_tokens"),
            cache_write_tokens=totals.get("cache_write_tokens"),
        ),
        stop_reason=stop_reason,
        iterations=iterations,
        tool_calls=tuple(tool_calls),
        request_id=request_id,
    )
