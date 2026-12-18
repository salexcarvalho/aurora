from __future__ import annotations

from app.config import MODEL_STRATEGY, Settings

MODEL_ENV_VARS = (
    "LLM_PROVIDER",
    "CHIEF_MODEL",
    "AGENT_MODEL",
    "CONSOLIDATION_MODEL",
    "OPENROUTER_CHIEF_MODEL",
    "OPENROUTER_AGENT_MODEL",
    "OPENROUTER_CONSOLIDATION_MODEL",
)


def clear_model_env(monkeypatch):
    for name in MODEL_ENV_VARS:
        monkeypatch.delenv(name, raising=False)


def test_default_model_strategy_is_openrouter_gpt5(monkeypatch):
    clear_model_env(monkeypatch)
    settings = Settings(_env_file=None)

    assert settings.provider == "openrouter"
    assert settings.active_chief_model == "openai/gpt-5"
    assert settings.active_agent_model == "openai/gpt-5-mini"
    assert settings.active_consolidation_model == "openai/gpt-5"


def test_blank_values_fall_back_to_central_model_strategy():
    settings = Settings(
        _env_file=None,
        llm_provider="openrouter",
        openrouter_chief_model="",
        openrouter_agent_model="",
        openrouter_consolidation_model="",
    )

    assert settings.active_chief_model == MODEL_STRATEGY["openrouter"]["chief"]
    assert settings.active_agent_model == MODEL_STRATEGY["openrouter"]["agent"]
    assert settings.active_consolidation_model == MODEL_STRATEGY["openrouter"]["consolidation"]


def test_openrouter_overrides_preserve_compatibility():
    settings = Settings(
        _env_file=None,
        llm_provider="openrouter",
        openrouter_chief_model="custom-chief",
        openrouter_agent_model="custom-agent",
        openrouter_consolidation_model="custom-consolidation",
    )

    assert settings.active_chief_model == "custom-chief"
    assert settings.active_agent_model == "custom-agent"
    assert settings.active_consolidation_model == "custom-consolidation"


def test_anthropic_provider_still_has_fallback_models():
    settings = Settings(_env_file=None, llm_provider="anthropic")

    assert settings.provider == "anthropic"
    assert settings.active_chief_model == MODEL_STRATEGY["anthropic"]["chief"]
    assert settings.active_agent_model == MODEL_STRATEGY["anthropic"]["agent"]
    assert settings.active_consolidation_model == MODEL_STRATEGY["anthropic"]["consolidation"]


def test_unknown_provider_falls_back_to_default_strategy():
    settings = Settings(_env_file=None, llm_provider="unknown")

    assert settings.provider == "openrouter"
    assert settings.active_agent_model == MODEL_STRATEGY["openrouter"]["agent"]
