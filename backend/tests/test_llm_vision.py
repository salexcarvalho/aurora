"""Testes unitários de llm.describe_image (sem chamadas de rede)."""

import pytest

from app.services import llm


async def test_describe_image_unavailable_without_key(monkeypatch):
    monkeypatch.setattr(llm._settings, "llm_provider", "anthropic")
    monkeypatch.setattr(llm._settings, "anthropic_api_key", "")
    with pytest.raises(llm.LLMUnavailable):
        await llm.describe_image(system="s", prompt="p", image_base64="aGk=")


async def test_describe_image_dispatches_to_active_provider(monkeypatch):
    captured = {}

    async def fake_impl(**kwargs):
        captured.update(kwargs)
        return "descrição ok"

    monkeypatch.setattr(llm._settings, "llm_provider", "anthropic")
    monkeypatch.setattr(llm._settings, "anthropic_api_key", "test-key")
    monkeypatch.setattr(llm, "_describe_image_anthropic", fake_impl)

    result = await llm.describe_image(system="persona", prompt="o que vê?", image_base64="aGk=", media_type="image/png")
    assert result == "descrição ok"
    assert captured["media_type"] == "image/png"
    assert captured["model"] == llm._settings.active_agent_model


async def test_describe_image_anthropic_parses_text_blocks(monkeypatch):
    import types

    import anthropic

    class FakeMessages:
        async def create(self, **kwargs):
            assert kwargs["messages"][0]["content"][0]["type"] == "image"
            return types.SimpleNamespace(
                content=[
                    types.SimpleNamespace(type="text", text="Tela com o VS Code aberto."),
                    types.SimpleNamespace(type="tool_use", text="ignorado"),
                ]
            )

    class FakeAnthropic:
        def __init__(self, api_key: str):
            self.messages = FakeMessages()

    monkeypatch.setattr(anthropic, "AsyncAnthropic", FakeAnthropic)
    monkeypatch.setattr(llm._settings, "llm_provider", "anthropic")
    monkeypatch.setattr(llm._settings, "anthropic_api_key", "test-key")

    result = await llm.describe_image(system="s", prompt="p", image_base64="aGk=")
    assert result == "Tela com o VS Code aberto."


async def test_describe_image_openrouter_sends_data_uri(monkeypatch):
    import httpx

    captured = {}

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {"choices": [{"message": {"content": "Descrição via OpenRouter."}}]}

    class FakeClient:
        def __init__(self, timeout=None):
            self.timeout = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            captured["url"] = url
            captured["json"] = json
            return FakeResponse()

    monkeypatch.setattr(httpx, "AsyncClient", FakeClient)
    monkeypatch.setattr(llm._settings, "llm_provider", "openrouter")
    monkeypatch.setattr(llm._settings, "openrouter_api_key", "test-key")

    result = await llm.describe_image(system="s", prompt="p", image_base64="aGk=")
    assert result == "Descrição via OpenRouter."
    image_part = captured["json"]["messages"][1]["content"][0]
    assert image_part["image_url"]["url"].startswith("data:image/jpeg;base64,")


async def test_describe_image_wraps_provider_errors(monkeypatch):
    async def failing_impl(**kwargs):
        raise RuntimeError("provider exploded")

    monkeypatch.setattr(llm._settings, "llm_provider", "anthropic")
    monkeypatch.setattr(llm._settings, "anthropic_api_key", "test-key")
    monkeypatch.setattr(llm, "_describe_image_anthropic", failing_impl)

    with pytest.raises(llm.LLMUnavailable):
        await llm.describe_image(system="s", prompt="p", image_base64="aGk=")
