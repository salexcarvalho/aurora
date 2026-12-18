"""Aurora · Cérebro Claude — status e teste do cérebro (assinatura via CLI ou API Anthropic).

O status nunca devolve a chave nem o token: só `anthropic_key_configured` e
`subscription.token_configured` (booleanos).
"""

from __future__ import annotations

import time
from datetime import datetime, timezone

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.services import ai_provider_store, anthropic_messages, claude_cli, desktop_host, llm, llm_usage

TEST_SYSTEM_PROMPT = (
    "Você é a Aurora, assistente operacional do usuário. Responda em português do Brasil, "
    "em uma frase curta. Quando perguntarem data ou hora, use a ferramenta agora()."
)
TEST_USER_PROMPT = "Que horas são agora? Use a ferramenta agora() e responda em uma frase."
_CLI_PROBE_TIMEOUT_SECONDS = 1.5
_SUCCESS_MESSAGE = {
    "claude_cli": "Claude respondeu pela assinatura (CLI claude).",
    "api": "Claude respondeu.",
    "cli": "Respondido pelo CLI da assinatura (host agent).",
}


async def cli_status() -> dict:
    """O CLI `claude` da assinatura está utilizável pelo backend agora?"""
    settings = get_settings()
    agent = (settings.llm_cli_agent or "claude").strip().lower() or "claude"
    enabled = desktop_host.host_control_enabled() and desktop_host.cli_chat_enabled()
    reachable = False
    via = "local"
    agent_url = desktop_host._agent_url()  # noqa: SLF001 - mesma fronteira do host agent
    if enabled and agent_url:
        via = "host-agent"
        try:
            async with httpx.AsyncClient(timeout=_CLI_PROBE_TIMEOUT_SECONDS) as client:
                response = await client.get(agent_url.rstrip("/") + "/host/health")
            reachable = response.status_code == 200 and response.json().get("status") == "ok"
        except (httpx.HTTPError, ValueError):
            reachable = False
    elif enabled:
        reachable = desktop_host._configured_executable("CLAUDE_CODE_BIN", "claude") is not None  # noqa: SLF001
    return {"agent": agent, "enabled": enabled, "available": bool(enabled and reachable), "via": via}


def _ago(at: datetime) -> str:
    minutes = max(0, int((datetime.now(timezone.utc) - at).total_seconds() // 60))
    return "agora há pouco" if minutes < 1 else f"há {minutes} min"


async def subscription_status() -> dict:
    """Assinatura Claude via CLI. Sem chamada de modelo: usa o cache do último teste/uso real."""
    token = claude_cli.token_configured()
    installed = claude_cli.is_installed()
    check = claude_cli.connection_state()
    connected = bool(token and installed and check["ok"] is True and check["fresh"])
    if not token:
        message = claude_cli.TOKEN_MISSING_MESSAGE
    elif not installed:
        message = "CLI claude não está instalado nesta imagem: rebuild com AI_CLIS=claude."
    elif check["ok"] is None:
        message = "Token configurado; conexão ainda não testada. Use o teste do cérebro."
    elif check["ok"] is False:
        message = f"Último teste falhou {_ago(check['at'])}: {check['message']}"
    elif not check["fresh"]:
        message = "Último teste ok há mais de 10 min; rode o teste para confirmar."
    else:
        message = f"Assinatura conectada (testada {_ago(check['at'])})."
    at = check["at"]
    return {
        "token_configured": token,
        "cli_installed": installed,
        "cli_version": await claude_cli.cli_version() if installed else None,
        "connected": connected,
        "checked_at": at.isoformat() if at else None,
        "message": message,
    }


def _projected_active(configured: str, connected: bool, api_key: bool) -> str | None:
    """Antes da primeira chamada: quem responderia agora, pelo que se sabe."""
    if configured == "anthropic_api":
        return "anthropic_api" if api_key else None
    if connected:
        return "claude_cli"
    return "anthropic_api" if configured == "auto" and api_key else None


async def status(session: AsyncSession) -> dict:
    settings = get_settings()
    subscription = await subscription_status()
    api_key = await llm.anthropic_key_configured()
    configured = settings.aurora_llm_provider
    route = llm.last_brain_route()
    active = route["active"] or _projected_active(configured, subscription["connected"], api_key)
    snapshot = await ai_provider_store.get_snapshot()
    state = await llm_usage.budget_state(session)
    summary = await llm_usage.month_summary(session) if llm_usage.recording_enabled() else {}
    return {
        "provider_active": snapshot.provider,
        "provider_order": list(snapshot.provider_order),
        "anthropic_active": snapshot.provider == llm_usage.BUDGET_PROVIDER,
        "anthropic_key_configured": api_key,
        "models": {role: settings.aurora_model_for(role) for role in ("chief", "agent", "consolidation", "fast")},
        "cli_models": {role: settings.claude_model_for(role) for role in ("chief", "agent", "consolidation", "fast")},
        "prompt_caching": settings.anthropic_prompt_cache_enabled,
        "tool_max_iterations": settings.anthropic_tool_max_iterations,
        "budget": {
            **state.as_dict(),
            "thresholds": list(llm_usage.THRESHOLDS),
            "degrade_pct": llm_usage.DEGRADE_PCT,
        },
        "usage_month": summary,
        "cli": await cli_status(),
        # Aurora · Cérebro por assinatura (ADR 0022)
        "brain_provider": {
            "configured": configured,
            "active": active,
            "fallback_reason": route["fallback_reason"] if route["active"] else None,
        },
        "subscription": subscription,
        "usage_by_provider": await llm_usage.month_by_provider(session) if llm_usage.recording_enabled() else {},
    }


async def run_test() -> dict:
    """Chamada mínima com o papel fast + ferramenta agora() para provar o laço."""
    settings = get_settings()
    started = time.perf_counter()
    try:
        result = await llm.converse(
            system=TEST_SYSTEM_PROMPT,
            user=TEST_USER_PROMPT,
            role="fast",
            tools=[anthropic_messages.agora_tool()],
            max_iterations=3,
            max_tokens=256,
            timeout=min(60.0, settings.llm_request_timeout_seconds),
        )
    except llm.BudgetExhausted as exc:
        return _failure("budget", str(exc), started)
    except llm.SubscriptionError as exc:
        return _failure(
            exc.kind, str(exc), started, provider=claude_cli.PROVIDER, model=settings.claude_model_for("fast")
        )
    except llm.LLMUnavailable as exc:
        kind = "configuration" if "ANTHROPIC_API_KEY" in str(exc) else "provider_error"
        return _failure(kind, str(exc), started)
    usage = result.usage
    return {
        "ok": True,
        "provider": result.provider,
        "model": result.model,
        "source": result.source,
        "degraded": result.degraded,
        "latency_ms": result.latency_ms,
        "iterations": result.iterations,
        "tool_calls": list(result.tool_calls),
        "input_tokens": usage.input_tokens,
        "output_tokens": usage.output_tokens,
        "cache_read_tokens": usage.cache_read_tokens,
        "cache_write_tokens": usage.cache_write_tokens,
        "cost_usd": usage.cost_usd,
        "text": result.text[:500],
        "error_kind": None,
        "fallback_reason": result.fallback_reason,
        "message": _SUCCESS_MESSAGE.get(result.source, "Claude respondeu."),
    }


def _failure(kind: str, message: str, started: float, *, provider: str = "anthropic", model: str | None = None) -> dict:
    return {
        "ok": False,
        "provider": provider,
        "model": model or get_settings().aurora_model_for("fast"),
        "source": None,
        "degraded": False,
        "latency_ms": int((time.perf_counter() - started) * 1000),
        "iterations": 0,
        "tool_calls": [],
        "input_tokens": None,
        "output_tokens": None,
        "cache_read_tokens": None,
        "cache_write_tokens": None,
        "cost_usd": None,
        "text": "",
        "error_kind": kind,
        "fallback_reason": None,
        "message": message[:400],
    }
