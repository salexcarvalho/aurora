from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import MODEL_STRATEGY, get_settings
from app.db import get_session
from app.models import AIProviderConfig, User
from app.schemas import AIProviderOut, AIProviderProbeOut, AIProviderUpsert
from app.services import ai_provider_store, auth, credential_vault, llm, llm_runtime

router = APIRouter(prefix="/ai/providers", tags=["ai-providers"])
_settings = get_settings()


def _record_out(
    record: AIProviderConfig | None,
    provider: str,
    snapshot: ai_provider_store.RoutingSnapshot,
) -> AIProviderOut:
    default = ai_provider_store.PROVIDER_DEFAULTS[provider]
    env_configured = _settings.provider_enabled(provider)
    circuit = llm_runtime.circuit_status().get(provider, {})
    route = next((item for item in snapshot.routes if item.provider == provider), None)
    if record:
        source = "database" if record.api_key_ciphertext else "none"
        hint = record.api_key_hint
        configured = bool(record.api_key_ciphertext) or provider == "compatible"
        values = {
            "display_name": record.display_name,
            "base_url": record.base_url,
            "enabled": record.enabled,
            "is_primary": record.is_primary,
            "priority": record.priority,
            "chief_model": record.chief_model,
            "agent_model": record.agent_model,
            "consolidation_model": record.consolidation_model,
            "timeout_seconds": record.timeout_seconds,
            "max_attempts": record.max_attempts,
            "max_output_tokens": record.max_output_tokens,
            "input_cost_per_million": record.input_cost_per_million,
            "output_cost_per_million": record.output_cost_per_million,
            "monthly_budget_usd": record.monthly_budget_usd,
        }
    else:
        source = "environment" if env_configured else "none"
        hint = "variável de ambiente" if env_configured else None
        configured = env_configured or provider == "compatible" and _settings.compatible_enabled
        values = {
            "display_name": default["display_name"],
            "base_url": _settings.base_url_for_provider(provider) or default["base_url"],
            "enabled": provider in _settings.provider_order and _settings.provider_enabled(provider),
            "is_primary": provider == _settings.provider,
            "priority": _settings.provider_order.index(provider) if provider in _settings.provider_order else 100,
            "chief_model": _settings.model_for_provider(provider, "chief"),
            "agent_model": _settings.model_for_provider(provider, "agent"),
            "consolidation_model": _settings.model_for_provider(provider, "consolidation"),
            "timeout_seconds": _settings.llm_request_timeout_seconds,
            "max_attempts": _settings.llm_max_attempts_per_provider,
            "max_output_tokens": _settings.llm_max_output_tokens,
            "input_cost_per_million": None,
            "output_cost_per_million": None,
            "monthly_budget_usd": None,
        }
    return AIProviderOut(
        provider=provider,
        **values,
        month_spend_usd=route.month_spend_usd if route else 0,
        credential_configured=configured,
        credential_hint=hint,
        credential_source=source,
        config_error=route.config_error if route else None,
        circuit_open=bool(circuit.get("open", False)),
        circuit_retry_in_seconds=float(circuit.get("retry_in_seconds", 0)),
    )


@router.get("", response_model=list[AIProviderOut])
async def list_providers(session: AsyncSession = Depends(get_session)):
    records = (await session.execute(select(AIProviderConfig))).scalars().all()
    by_provider = {record.provider: record for record in records}
    snapshot = await ai_provider_store.refresh_snapshot(session)
    return [_record_out(by_provider.get(provider), provider, snapshot) for provider in MODEL_STRATEGY]


@router.put("/{provider}", response_model=AIProviderOut)
async def upsert_provider(
    provider: str,
    body: AIProviderUpsert,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.current_user),
):
    if provider not in MODEL_STRATEGY:
        raise HTTPException(status_code=404, detail="Provedor não suportado.")
    try:
        base_url = ai_provider_store.validate_base_url(provider, body.base_url)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    record = await session.get(AIProviderConfig, provider)
    if record is None:
        record = AIProviderConfig(
            provider=provider,
            display_name=body.display_name,
            base_url=base_url,
            chief_model=body.chief_model,
            agent_model=body.agent_model,
            consolidation_model=body.consolidation_model,
        )
        session.add(record)
    if body.api_key is not None:
        try:
            record.api_key_ciphertext = credential_vault.encrypt(body.api_key)
        except credential_vault.CredentialVaultError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        record.api_key_hint = credential_vault.hint(body.api_key)
    elif body.clear_api_key:
        record.api_key_ciphertext = None
        record.api_key_hint = None

    if body.enabled and provider != "compatible" and not record.api_key_ciphertext:
        raise HTTPException(
            status_code=422,
            detail="Cadastre uma chave cifrada antes de habilitar este provedor.",
        )
    if body.is_primary:
        await session.execute(
            update(AIProviderConfig).where(AIProviderConfig.provider != provider).values(is_primary=False)
        )
    record.display_name = body.display_name
    record.base_url = base_url
    record.enabled = body.enabled
    record.is_primary = body.is_primary
    record.priority = body.priority
    record.chief_model = body.chief_model
    record.agent_model = body.agent_model
    record.consolidation_model = body.consolidation_model
    record.timeout_seconds = body.timeout_seconds
    record.max_attempts = body.max_attempts
    record.max_output_tokens = body.max_output_tokens
    record.input_cost_per_million = body.input_cost_per_million
    record.output_cost_per_million = body.output_cost_per_million
    record.monthly_budget_usd = body.monthly_budget_usd
    await auth.audit(
        session,
        action="settings.ai_provider.update",
        user=user,
        resource=provider,
        metadata={
            "enabled": body.enabled,
            "is_primary": body.is_primary,
            "credential_changed": body.api_key is not None or body.clear_api_key,
        },
    )
    await session.commit()
    await session.refresh(record)
    snapshot = await ai_provider_store.refresh_snapshot(session)
    llm.clear_cache()
    llm_runtime.reset_circuits()
    return _record_out(record, provider, snapshot)


@router.delete("/{provider}/credential", status_code=status.HTTP_204_NO_CONTENT)
async def clear_provider_credential(
    provider: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.current_user),
):
    record = await session.get(AIProviderConfig, provider)
    if record is None:
        raise HTTPException(status_code=404, detail="Configuração não encontrada.")
    record.api_key_ciphertext = None
    record.api_key_hint = None
    record.enabled = False
    record.is_primary = False
    await auth.audit(
        session,
        action="settings.ai_provider.credential_clear",
        user=user,
        resource=provider,
    )
    await session.commit()
    await ai_provider_store.refresh_snapshot(session)
    llm.clear_cache()


@router.post("/{provider}/probe", response_model=AIProviderProbeOut)
async def probe_provider(provider: str, session: AsyncSession = Depends(get_session)):
    if provider not in MODEL_STRATEGY:
        raise HTTPException(status_code=404, detail="Provedor não suportado.")
    await ai_provider_store.refresh_snapshot(session)
    return await llm.probe_provider(provider)
