"""Configuração persistente e snapshot operacional dos provedores de IA."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Literal
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import app.db as db
from app.config import MODEL_STRATEGY, Settings, get_settings
from app.models import AIProviderConfig, PerformanceMetric
from app.services import credential_vault
from app.services.llm_contracts import LLMResult

ProviderName = Literal["openai", "openrouter", "anthropic", "nvidia", "compatible"]
PROVIDER_NAMES = tuple(MODEL_STRATEGY)

PROVIDER_DEFAULTS: dict[str, dict[str, str]] = {
    "openai": {"display_name": "OpenAI", "base_url": "https://api.openai.com/v1"},
    "openrouter": {"display_name": "OpenRouter", "base_url": "https://openrouter.ai/api/v1"},
    "anthropic": {"display_name": "Anthropic", "base_url": "https://api.anthropic.com"},
    "nvidia": {"display_name": "NVIDIA", "base_url": "https://integrate.api.nvidia.com/v1"},
    "compatible": {"display_name": "OpenAI Compatible", "base_url": "http://127.0.0.1:11434/v1"},
}

_OFFICIAL_HOSTS = {
    "openai": "api.openai.com",
    "openrouter": "openrouter.ai",
    "anthropic": "api.anthropic.com",
    "nvidia": "integrate.api.nvidia.com",
}


@dataclass(frozen=True)
class ProviderRoute:
    provider: str
    display_name: str
    base_url: str
    api_key: str
    models: dict[str, str]
    timeout_seconds: float
    max_attempts: int
    max_output_tokens: int
    input_cost_per_million: float | None = None
    output_cost_per_million: float | None = None
    monthly_budget_usd: float | None = None
    month_spend_usd: float = 0.0
    credential_hint: str | None = None
    config_error: str | None = None

    @property
    def enabled(self) -> bool:
        has_credential = bool(self.api_key) or self.provider == "compatible"
        budget_ok = self.monthly_budget_usd is None or self.month_spend_usd < self.monthly_budget_usd
        return has_credential and budget_ok and self.config_error is None


class RoutingSnapshot:
    def __init__(self, routes: list[ProviderRoute], settings: Settings, source: str) -> None:
        self.routes = routes
        self._routes = {route.provider: route for route in routes}
        self.source = source
        self.provider_order = [route.provider for route in routes]
        self.provider = self.provider_order[0] if self.provider_order else settings.provider
        self.llm_max_attempts_per_provider = settings.llm_max_attempts_per_provider
        self.llm_request_timeout_seconds = settings.llm_request_timeout_seconds
        self.llm_circuit_failure_threshold = settings.llm_circuit_failure_threshold
        self.llm_circuit_cooldown_seconds = settings.llm_circuit_cooldown_seconds
        self.llm_max_output_tokens = settings.llm_max_output_tokens

    def provider_enabled(self, provider: str) -> bool:
        route = self._routes.get(provider)
        return bool(route and route.enabled)

    def model_for_provider(self, provider: str, role: str) -> str:
        return self._routes[provider].models[role]

    def route_for(self, provider: str) -> ProviderRoute:
        return self._routes[provider]

    def attempts_for_provider(self, provider: str) -> int:
        return self._routes[provider].max_attempts

    def timeout_for_provider(self, provider: str) -> float:
        return self._routes[provider].timeout_seconds

    def with_estimated_cost(self, result: LLMResult) -> LLMResult:
        route = self._routes.get(result.provider)
        usage = result.usage
        if not route:
            return result
        cost = usage.cost_usd
        if (
            cost is None
            and usage.input_tokens is not None
            and usage.output_tokens is not None
            and route.input_cost_per_million is not None
            and route.output_cost_per_million is not None
        ):
            cost = (
                usage.input_tokens * route.input_cost_per_million + usage.output_tokens * route.output_cost_per_million
            ) / 1_000_000
            result = replace(result, usage=replace(usage, cost_usd=round(cost, 10)))
        if cost is not None and cost > 0:
            updated_route = replace(route, month_spend_usd=route.month_spend_usd + cost)
            self._routes[result.provider] = updated_route
            self.routes = [updated_route if item.provider == result.provider else item for item in self.routes]
        return result


_settings = get_settings()
_cached_snapshot: RoutingSnapshot | None = None


def validate_base_url(provider: str, value: str) -> str:
    parsed = urlparse(value.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Base URL inválida.")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("Base URL não pode conter credenciais, query ou fragmento.")
    if provider in _OFFICIAL_HOSTS:
        if parsed.scheme != "https" or parsed.hostname.lower() != _OFFICIAL_HOSTS[provider]:
            raise ValueError(f"{provider} deve usar o endpoint HTTPS oficial.")
    elif provider == "compatible":
        allowed_hosts = {item.strip().lower() for item in _settings.compatible_allowed_hosts.split(",") if item.strip()}
        if parsed.hostname.lower() not in allowed_hosts:
            raise ValueError("Host compatível não permitido. Ajuste COMPATIBLE_ALLOWED_HOSTS explicitamente.")
    return value.strip().rstrip("/")


def _environment_snapshot() -> RoutingSnapshot:
    routes: list[ProviderRoute] = []
    for provider in _settings.provider_order:
        if not _settings.provider_enabled(provider):
            continue
        routes.append(
            ProviderRoute(
                provider=provider,
                display_name=PROVIDER_DEFAULTS[provider]["display_name"],
                base_url=_settings.base_url_for_provider(provider),
                api_key=_settings.api_key_for_provider(provider),
                models={
                    role: _settings.model_for_provider(provider, role) for role in ("chief", "agent", "consolidation")
                },
                timeout_seconds=_settings.llm_request_timeout_seconds,
                max_attempts=_settings.llm_max_attempts_per_provider,
                max_output_tokens=_settings.llm_max_output_tokens,
                credential_hint="environment" if provider != "compatible" else None,
            )
        )
    return RoutingSnapshot(routes, _settings, "environment")


async def _monthly_spend(session: AsyncSession) -> dict[str, float]:
    now = datetime.now(timezone.utc)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    rows = (
        (
            await session.execute(
                select(PerformanceMetric.metadata_json).where(
                    PerformanceMetric.metric_type == "llm",
                    PerformanceMetric.created_at >= month_start,
                )
            )
        )
        .scalars()
        .all()
    )
    totals: dict[str, float] = {}
    for metadata in rows:
        if not isinstance(metadata, dict):
            continue
        provider = metadata.get("provider")
        cost = metadata.get("cost_usd")
        if provider and isinstance(cost, (int, float)):
            totals[str(provider)] = totals.get(str(provider), 0.0) + float(cost)
    return totals


def _overrides_environment(record: AIProviderConfig) -> bool:
    return bool(record.enabled or record.api_key_ciphertext)


async def _database_snapshot(session: AsyncSession) -> RoutingSnapshot | None:
    records = (
        (
            await session.execute(
                select(AIProviderConfig).order_by(
                    AIProviderConfig.is_primary.desc(),
                    AIProviderConfig.priority,
                    AIProviderConfig.provider,
                )
            )
        )
        .scalars()
        .all()
    )
    if not records:
        return None
    spend = await _monthly_spend(session)
    routes: list[ProviderRoute] = []
    # Linha desativada e sem chave própria é só um registro vazio: não pode
    # esconder a rota do ambiente. Desativada COM chave é desativação explícita.
    recorded_providers = {record.provider for record in records if _overrides_environment(record)}
    for record in records:
        if not record.enabled:
            continue
        api_key = ""
        config_error = None
        if record.api_key_ciphertext:
            try:
                api_key = credential_vault.decrypt(record.api_key_ciphertext)
            except credential_vault.CredentialVaultError as exc:
                config_error = str(exc)
        route = ProviderRoute(
            provider=record.provider,
            display_name=record.display_name,
            base_url=record.base_url,
            api_key=api_key,
            models={
                "chief": record.chief_model,
                "agent": record.agent_model,
                "consolidation": record.consolidation_model,
            },
            timeout_seconds=record.timeout_seconds,
            max_attempts=record.max_attempts,
            max_output_tokens=record.max_output_tokens,
            input_cost_per_million=record.input_cost_per_million,
            output_cost_per_million=record.output_cost_per_million,
            monthly_budget_usd=record.monthly_budget_usd,
            month_spend_usd=spend.get(record.provider, 0.0),
            credential_hint=record.api_key_hint,
            config_error=config_error,
        )
        routes.append(route)
    # Configurações persistidas sobrescrevem o mesmo provedor, mas provedores
    # existentes apenas no ambiente continuam disponíveis como fallback.
    for environment_route in _environment_snapshot().routes:
        if environment_route.provider not in recorded_providers:
            routes.append(environment_route)
    return RoutingSnapshot(routes, _settings, "database")


async def refresh_snapshot(session: AsyncSession | None = None) -> RoutingSnapshot:
    global _cached_snapshot
    if session is not None:
        database_snapshot = await _database_snapshot(session)
    else:
        async with db.SessionLocal() as own_session:
            database_snapshot = await _database_snapshot(own_session)
    _cached_snapshot = database_snapshot or _environment_snapshot()
    return _cached_snapshot


async def get_snapshot() -> RoutingSnapshot:
    # O banco é carregado no lifespan e após cada alteração pela API. Este
    # fallback evita abrir uma sessão implícita em testes e scripts isolados.
    return _cached_snapshot or _environment_snapshot()


def cached_enabled() -> bool:
    if _cached_snapshot is None:
        return _settings.llm_enabled
    return any(route.enabled for route in _cached_snapshot.routes)


def invalidate_snapshot() -> None:
    global _cached_snapshot
    _cached_snapshot = None
