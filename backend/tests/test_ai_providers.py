from __future__ import annotations

from sqlalchemy import select

from app.models import AIProviderConfig
from app.services import ai_provider_store, credential_vault, llm


def _payload(**overrides):
    body = {
        "display_name": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "api_key": "sk-proj-test-secret-1234",
        "enabled": True,
        "is_primary": True,
        "priority": 1,
        "chief_model": "gpt-test-chief",
        "agent_model": "gpt-test-agent",
        "consolidation_model": "gpt-test-chief",
        "timeout_seconds": 30,
        "max_attempts": 2,
        "max_output_tokens": 2000,
        "input_cost_per_million": 1.5,
        "output_cost_per_million": 6.0,
        "monthly_budget_usd": 10,
    }
    body.update(overrides)
    return body


async def test_provider_key_is_encrypted_and_never_returned(client, session_factory, monkeypatch):
    monkeypatch.setattr(
        credential_vault._settings,
        "ai_credential_master_key",
        "test-master-key-with-at-least-32-characters",
    )

    response = await client.put("/api/ai/providers/openai", json=_payload())

    assert response.status_code == 200
    body = response.json()
    assert body["credential_configured"] is True
    assert body["credential_source"] == "database"
    assert body["credential_hint"] == "••••1234"
    assert "api_key" not in body

    async with session_factory() as session:
        record = (
            await session.execute(select(AIProviderConfig).where(AIProviderConfig.provider == "openai"))
        ).scalar_one()
        assert record.api_key_ciphertext.startswith("v1.")
        assert "test-secret" not in record.api_key_ciphertext
        assert credential_vault.decrypt(record.api_key_ciphertext).endswith("1234")

    listed = await client.get("/api/ai/providers")
    assert listed.status_code == 200
    serialized = listed.text
    assert "sk-proj-test-secret" not in serialized


async def test_provider_rejects_non_official_base_url(client, monkeypatch):
    monkeypatch.setattr(
        credential_vault._settings,
        "ai_credential_master_key",
        "test-master-key-with-at-least-32-characters",
    )

    response = await client.put(
        "/api/ai/providers/openai",
        json=_payload(base_url="http://127.0.0.1:9999/v1"),
    )

    assert response.status_code == 422
    assert "endpoint HTTPS oficial" in response.json()["detail"]


async def test_provider_requires_external_master_key(client, monkeypatch):
    monkeypatch.setattr(credential_vault._settings, "ai_credential_master_key", "")

    response = await client.put("/api/ai/providers/openai", json=_payload())

    assert response.status_code == 422
    assert "AI_CREDENTIAL_MASTER_KEY" in response.json()["detail"]


async def test_probe_returns_normalized_result(client, monkeypatch):
    async def fake_probe(provider: str):
        return {
            "ok": False,
            "provider": provider,
            "model": "test-model",
            "latency_ms": 12,
            "error_kind": "authentication",
            "message": "Autenticação recusada pelo provedor.",
        }

    monkeypatch.setattr(llm, "probe_provider", fake_probe)

    response = await client.post("/api/ai/providers/openrouter/probe")

    assert response.status_code == 200
    assert response.json()["error_kind"] == "authentication"


async def test_clear_credential_disables_provider(client, session_factory, monkeypatch):
    monkeypatch.setattr(
        credential_vault._settings,
        "ai_credential_master_key",
        "test-master-key-with-at-least-32-characters",
    )
    created = await client.put("/api/ai/providers/openai", json=_payload())
    assert created.status_code == 200

    response = await client.delete("/api/ai/providers/openai/credential")

    assert response.status_code == 204
    async with session_factory() as session:
        record = await session.get(AIProviderConfig, "openai")
        assert record.api_key_ciphertext is None
        assert record.enabled is False
        assert record.is_primary is False
    ai_provider_store.invalidate_snapshot()


def _record(provider: str, *, enabled: bool, ciphertext: str | None) -> AIProviderConfig:
    return AIProviderConfig(
        provider=provider,
        display_name=provider,
        base_url="https://openrouter.ai/api/v1",
        api_key_ciphertext=ciphertext,
        enabled=enabled,
        chief_model="m-chief",
        agent_model="m-agent",
        consolidation_model="m-cons",
    )


async def _snapshot_with(session_factory, monkeypatch, record: AIProviderConfig):
    monkeypatch.setattr(ai_provider_store._settings, "llm_provider", "openrouter")
    monkeypatch.setattr(ai_provider_store._settings, "llm_fallback_providers", "")
    monkeypatch.setattr(ai_provider_store._settings, "openrouter_api_key", "env-router-key")
    async with session_factory() as session:
        session.add(record)
        await session.commit()
    try:
        return await ai_provider_store.refresh_snapshot()
    finally:
        ai_provider_store.invalidate_snapshot()


async def test_disabled_row_without_key_does_not_hide_env_route(session_factory, monkeypatch):
    snapshot = await _snapshot_with(session_factory, monkeypatch, _record("openrouter", enabled=False, ciphertext=None))

    assert snapshot.provider_enabled("openrouter")
    assert snapshot.route_for("openrouter").api_key == "env-router-key"


async def test_disabled_row_with_key_is_explicit_disable(session_factory, monkeypatch):
    monkeypatch.setattr(
        credential_vault._settings, "ai_credential_master_key", "test-master-key-with-at-least-32-characters"
    )
    cipher = credential_vault.encrypt("sk-db-key-1234567890")
    snapshot = await _snapshot_with(
        session_factory, monkeypatch, _record("openrouter", enabled=False, ciphertext=cipher)
    )

    assert snapshot.routes == []
    assert not snapshot.provider_enabled("openrouter")


async def test_health_llm_follows_routing_source_of_truth(client, monkeypatch):
    monkeypatch.setattr(ai_provider_store._settings, "openrouter_api_key", "")
    monkeypatch.setattr(
        ai_provider_store,
        "_cached_snapshot",
        ai_provider_store.RoutingSnapshot([], ai_provider_store._settings, "database"),
    )
    degraded = await client.get("/api/health")

    route = ai_provider_store.ProviderRoute(
        provider="openrouter",
        display_name="OpenRouter",
        base_url="https://openrouter.ai/api/v1",
        api_key="db-key",
        models={"chief": "a", "agent": "b", "consolidation": "c"},
        timeout_seconds=30,
        max_attempts=1,
        max_output_tokens=100,
    )
    monkeypatch.setattr(
        ai_provider_store,
        "_cached_snapshot",
        ai_provider_store.RoutingSnapshot([route], ai_provider_store._settings, "database"),
    )
    configured = await client.get("/api/health")

    assert degraded.json()["llm"] == "degraded"
    assert configured.json()["llm"] == "configured"
