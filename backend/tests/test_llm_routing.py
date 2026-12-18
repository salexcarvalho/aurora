from __future__ import annotations

import types

import pytest

from app.config import Settings
from app.services import llm, llm_runtime, performance
from app.services.llm_contracts import LLMErrorKind, LLMResult, LLMUsage, ProviderCallError


@pytest.fixture(autouse=True)
def _reset_runtime():
    llm.clear_cache()
    llm_runtime.reset_circuits()
    yield
    llm.clear_cache()
    llm_runtime.reset_circuits()


def test_settings_orders_only_known_fallback_providers():
    settings = Settings(
        _env_file=None,
        llm_provider="openai",
        llm_fallback_providers="nvidia, unknown, openrouter, nvidia",
        openai_api_key="openai-test",
        nvidia_api_key="nvidia-test",
        openrouter_api_key="router-test",
    )

    assert settings.provider_order == ["openai", "nvidia", "openrouter"]
    assert settings.llm_enabled is True
    assert settings.model_for_provider("nvidia", "agent").startswith("nvidia/")


async def test_openai_uses_responses_api_and_actual_usage(monkeypatch):
    captured = {}

    class FakeResponse:
        headers = {"x-request-id": "req-test"}

        def raise_for_status(self):
            return None

        def json(self):
            return {
                "id": "resp-test",
                "model": "gpt-test",
                "output_text": "Resposta oficial.",
                "usage": {"input_tokens": 12, "output_tokens": 4, "total_tokens": 16},
            }

    class FakeClient:
        def __init__(self, timeout=None):
            captured["timeout"] = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

        async def post(self, url, headers=None, json=None):
            captured.update(url=url, headers=headers, json=json)
            return FakeResponse()

    monkeypatch.setattr(llm.httpx, "AsyncClient", FakeClient)
    monkeypatch.setattr(llm._settings, "openai_api_key", "test-key")
    monkeypatch.setattr(llm._settings, "openai_base_url", "https://api.openai.test/v1")

    result = await llm._complete_openai(
        system="sistema",
        user="usuário",
        model="gpt-test",
        max_tokens=50,
        timeout=9,
    )

    assert captured["url"] == "https://api.openai.test/v1/responses"
    assert captured["json"]["instructions"] == "sistema"
    assert captured["json"]["max_output_tokens"] == 50
    assert result.text == "Resposta oficial."
    assert result.usage == LLMUsage(input_tokens=12, output_tokens=4, total_tokens=16)
    assert result.request_id == "req-test"


async def test_openai_compatible_stream_emits_first_token_and_deltas(monkeypatch):
    captured = {}

    class FakeResponse:
        headers = {"x-request-id": "stream-1"}
        status_code = 200

        def raise_for_status(self):
            return None

        async def aiter_lines(self):
            yield ": keep-alive"
            yield ""
            yield 'data: {"id":"stream-1","model":"fast-model","choices":[{"delta":{"content":"Olá"}}]}'
            yield 'data: {"choices":[{"delta":{"content":" mundo"}}]}'
            yield 'data: {"usage":{"prompt_tokens":8,"completion_tokens":2,"total_tokens":10},"choices":[]}'
            yield "data: [DONE]"

    class StreamContext:
        async def __aenter__(self):
            return FakeResponse()

        async def __aexit__(self, *_args):
            return False

    class FakeClient:
        def __init__(self, timeout=None):
            captured["timeout"] = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

        def stream(self, method, url, headers=None, json=None):
            captured.update(method=method, url=url, headers=headers, json=json)
            return StreamContext()

    monkeypatch.setattr(llm.httpx, "AsyncClient", FakeClient)
    events = []

    async def on_event(name, payload):
        events.append((name, payload))

    result = await llm._complete_openai_compatible(
        provider="openrouter",
        api_key="test-key",
        base_url="https://openrouter.ai/api/v1",
        system="s",
        user="u",
        model="fast-model",
        max_tokens=20,
        timeout=15,
        on_stream_event=on_event,
    )

    assert result.text == "Olá mundo"
    assert result.first_token_ms is not None
    assert result.usage == LLMUsage(input_tokens=8, output_tokens=2, total_tokens=10)
    assert captured["json"]["stream"] is True
    assert captured["json"]["stream_options"] == {"include_usage": True}
    assert [name for name, _payload in events] == ["first_token", "delta", "delta", "complete"]


async def test_fallback_uses_provider_specific_model(monkeypatch):
    calls: list[tuple[str, str]] = []
    monkeypatch.setattr(llm._settings, "llm_provider", "openrouter")
    monkeypatch.setattr(llm._settings, "llm_fallback_providers", "nvidia")
    monkeypatch.setattr(llm._settings, "openrouter_api_key", "router-test")
    monkeypatch.setattr(llm._settings, "nvidia_api_key", "nvidia-test")
    monkeypatch.setattr(llm._settings, "llm_max_attempts_per_provider", 1)

    async def failing_primary(**kwargs):
        calls.append(("openrouter", kwargs["model"]))
        raise ProviderCallError(
            provider="openrouter",
            kind=LLMErrorKind.CONNECTION,
            message="Falha de conexão.",
            retryable=True,
        )

    async def healthy_fallback(**kwargs):
        calls.append(("nvidia", kwargs["model"]))
        return LLMResult(
            text="Resposta pelo fallback.",
            provider="nvidia",
            model=kwargs["model"],
        )

    monkeypatch.setattr(llm, "_complete_openrouter", failing_primary)
    monkeypatch.setattr(llm, "_complete_nvidia", healthy_fallback)

    result = await llm.complete(
        system="s",
        user="u",
        model="openai/gpt-primary",
        max_tokens=40,
        retries=0,
    )

    assert result == "Resposta pelo fallback."
    assert calls == [
        ("openrouter", "openai/gpt-primary"),
        ("nvidia", llm._settings.model_for_provider("nvidia", "agent")),
    ]


async def test_invalid_request_does_not_spend_on_fallback(monkeypatch):
    fallback = types.SimpleNamespace(calls=0)
    monkeypatch.setattr(llm._settings, "llm_provider", "openrouter")
    monkeypatch.setattr(llm._settings, "llm_fallback_providers", "nvidia")
    monkeypatch.setattr(llm._settings, "openrouter_api_key", "router-test")
    monkeypatch.setattr(llm._settings, "nvidia_api_key", "nvidia-test")
    monkeypatch.setattr(llm._settings, "llm_max_attempts_per_provider", 1)

    async def invalid(**_kwargs):
        raise ProviderCallError(
            provider="openrouter",
            kind=LLMErrorKind.INVALID_REQUEST,
            message="Requisição inválida.",
            retryable=False,
            status_code=400,
        )

    async def should_not_run(**_kwargs):
        fallback.calls += 1
        return "não deveria executar"

    monkeypatch.setattr(llm, "_complete_openrouter", invalid)
    monkeypatch.setattr(llm, "_complete_nvidia", should_not_run)

    with pytest.raises(llm.LLMUnavailable, match="invalid_request"):
        await llm.complete(system="s", user="u", model="modelo", retries=0)
    assert fallback.calls == 0


async def test_circuit_breaker_skips_repeatedly_failing_provider(monkeypatch):
    settings = Settings(
        _env_file=None,
        llm_provider="openrouter",
        llm_fallback_providers="nvidia",
        openrouter_api_key="router-test",
        nvidia_api_key="nvidia-test",
        llm_max_attempts_per_provider=1,
        llm_circuit_failure_threshold=1,
        llm_circuit_cooldown_seconds=60,
    )
    calls = {"openrouter": 0, "nvidia": 0}

    async def executor(provider: str, model: str, _timeout: float):
        calls[provider] += 1
        if provider == "openrouter":
            raise ProviderCallError(
                provider=provider,
                kind=LLMErrorKind.UNAVAILABLE,
                message="indisponível",
                retryable=True,
            )
        return LLMResult(text="ok", provider=provider, model=model)

    for _ in range(2):
        result = await llm_runtime.execute(
            settings=settings,
            operation="complete",
            requested_model="primary",
            model_role="agent",
            retries=0,
            timeout=10,
            executor=executor,
        )
        assert result.provider == "nvidia"

    assert calls == {"openrouter": 1, "nvidia": 2}
    assert llm_runtime.circuit_status()["openrouter"]["open"] is True


async def test_low_latency_strategy_limits_attempts_and_records_fallback():
    performance.reset()
    settings = Settings(
        _env_file=None,
        llm_provider="openrouter",
        llm_fallback_providers="nvidia",
        openrouter_api_key="router-test",
        nvidia_api_key="nvidia-test",
        llm_max_attempts_per_provider=4,
    )
    calls = []

    async def executor(provider: str, model: str, _timeout: float):
        calls.append(provider)
        if provider == "openrouter":
            raise ProviderCallError(
                provider=provider,
                kind=LLMErrorKind.TIMEOUT,
                message="timeout",
                retryable=True,
            )
        return LLMResult(text="ok", provider=provider, model=model)

    result = await llm_runtime.execute(
        settings=settings,
        operation="voice",
        requested_model="primary",
        model_role="agent",
        retries=3,
        timeout=20,
        executor=executor,
        strategy="low-latency",
    )
    assert calls == ["openrouter", "nvidia"]
    assert result.attempts == 2
    assert result.fallbacks == ("openrouter",)
