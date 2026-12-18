"""Conversa pelos CLIs autenticados nas contas do usuário (sem API key)."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from app.services import desktop_host, llm
from app.services.desktop_host import DesktopHostError, DesktopHostUnavailable


@pytest.fixture
def cli_on(monkeypatch):
    monkeypatch.setenv("DESKTOP_HOST_CONTROL_ENABLED", "true")
    monkeypatch.setenv("CLI_CHAT_ENABLED", "true")
    monkeypatch.setattr(desktop_host, "_agent_url", lambda: "")


# ---------------------------------------------------------------------------
# Gates
# ---------------------------------------------------------------------------


async def test_cli_chat_requires_its_own_flag(monkeypatch):
    monkeypatch.setenv("DESKTOP_HOST_CONTROL_ENABLED", "true")
    monkeypatch.setenv("CLI_CHAT_ENABLED", "false")
    with pytest.raises(DesktopHostUnavailable, match="CLI_CHAT_ENABLED"):
        await desktop_host.cli_chat(prompt="oi")


def test_cli_chat_defaults_to_disabled(monkeypatch):
    monkeypatch.delenv("CLI_CHAT_ENABLED", raising=False)
    assert desktop_host.cli_chat_enabled() is False


async def test_rejects_unknown_agent(cli_on):
    with pytest.raises(DesktopHostError, match="Agente inválido"):
        await desktop_host.cli_chat(prompt="oi", agent="gpt")


async def test_rejects_empty_prompt(cli_on):
    with pytest.raises(DesktopHostError, match="Prompt é obrigatório"):
        await desktop_host.cli_chat(prompt="   ")


def test_claude_argv_is_isolated_from_global_config():
    """Sem isto o CLI herda ~130k tokens de CLAUDE.md/plugins/skills/MCP do usuário (~5s a mais)."""
    argv = desktop_host._cli_chat_argv("claude", "/usr/bin/claude", "oi", "haiku", "Seja breve.")
    assert argv[argv.index("--setting-sources") + 1] == ""
    assert "--strict-mcp-config" in argv
    assert "--no-session-persistence" in argv
    assert argv[argv.index("--model") + 1] == "haiku"


def test_claude_argv_separates_system_from_prompt():
    argv = desktop_host._cli_chat_argv("claude", "/usr/bin/claude", "pergunta", None, "  Sou o sistema.  ")
    assert argv[argv.index("--system-prompt") + 1] == "Sou o sistema."
    assert argv[argv.index("-p") + 1] == "pergunta"
    assert "Sou o sistema." not in argv[argv.index("-p") + 1]


def test_claude_argv_uses_default_system_when_missing():
    for empty in (None, "", "   "):
        argv = desktop_host._cli_chat_argv("claude", "/usr/bin/claude", "oi", None, empty)
        assert argv[argv.index("--system-prompt") + 1] == desktop_host._CLI_CHAT_DEFAULT_SYSTEM


def test_codex_argv_prepends_system_to_prompt():
    argv = desktop_host._cli_chat_argv("codex", "/usr/bin/codex", "pergunta", None, "Sistema.")
    assert "--system-prompt" not in argv
    assert argv[-1] == "Sistema.\n\npergunta"
    assert desktop_host._cli_chat_argv("codex", "/usr/bin/codex", "pergunta", None)[-1] == "pergunta"


async def test_cli_chat_subprocess_gets_isolated_env_and_system(monkeypatch, cli_on):
    captured: dict = {}

    class FakeProc:
        returncode = 0

        async def communicate(self):
            return b'{"result": "ok", "usage": {}}', b""

    async def fake_exec(*argv, **kwargs):
        captured["argv"] = list(argv)
        captured["env"] = kwargs["env"]
        return FakeProc()

    monkeypatch.setattr(desktop_host, "_configured_executable", lambda *_a, **_k: "/usr/bin/claude")
    monkeypatch.setattr(desktop_host.asyncio, "create_subprocess_exec", fake_exec)
    result = await desktop_host.cli_chat(prompt="oi", model="haiku", system="Seja breve.")

    assert result["text"] == "ok"
    assert captured["argv"][captured["argv"].index("--system-prompt") + 1] == "Seja breve."
    assert captured["env"]["DISABLE_AUTOUPDATER"] == "1"
    assert captured["env"]["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] == "1"


async def test_cli_chat_forwards_system_to_host_agent(monkeypatch, cli_on):
    forwarded = AsyncMock(return_value={"text": "ok"})
    monkeypatch.setattr(desktop_host, "_agent_url", lambda: "http://host.docker.internal:8765")
    monkeypatch.setattr(desktop_host, "_via_agent", forwarded)
    await desktop_host.cli_chat(prompt="oi", system="  Sistema.  ")
    assert forwarded.await_args.args[2]["system"] == "Sistema."
    await desktop_host.cli_chat(prompt="oi")
    assert "system" not in forwarded.await_args.args[2]


# ---------------------------------------------------------------------------
# Isolamento: conversa não pode virar acesso a arquivos
# ---------------------------------------------------------------------------


def test_claude_argv_disables_all_tools():
    """Sem isto, cada turno de chat daria ao modelo acesso ao disco."""
    argv = desktop_host._cli_chat_argv("claude", "/usr/bin/claude", "oi", None)
    assert "--tools" in argv
    # O valor após --tools é vazio: nenhuma ferramenta disponível.
    assert argv[argv.index("--tools") + 1] == ""


def test_codex_argv_is_read_only():
    argv = desktop_host._cli_chat_argv("codex", "/usr/bin/codex", "oi", None)
    assert argv[argv.index("--sandbox") + 1] == "read-only"


def test_chat_never_runs_inside_a_repository():
    """O diretório de conversa é neutro — nunca um projeto com código."""
    chat_dir = str(desktop_host._CLI_CHAT_DIR)
    assert "aurora-cli-chat" in chat_dir
    for repo_marker in ("/Pessoal/", "/Corp/", "/Hermes/"):
        assert repo_marker not in chat_dir


def test_prompt_is_a_separate_argv_item():
    malicioso = 'x"; rm -rf / #'
    argv = desktop_host._cli_chat_argv("claude", "/usr/bin/claude", malicioso, None)
    assert malicioso in argv


def test_argv_passes_model_when_given():
    argv = desktop_host._cli_chat_argv("claude", "/usr/bin/claude", "oi", "claude-opus-5")
    assert argv[argv.index("--model") + 1] == "claude-opus-5"


# ---------------------------------------------------------------------------
# Integração com o llm.py
# ---------------------------------------------------------------------------


async def test_complete_cli_wraps_result():
    chat = AsyncMock(return_value={"text": "42.", "agent": "claude", "duration_ms": 900})
    with patch.object(desktop_host, "cli_chat", chat):
        result = await llm._complete_claude_cli(
            system="Seja breve.", user="quanto é 6x7?", model="", max_tokens=100, timeout=60
        )

    assert result.text == "42."
    assert result.provider == "cli-claude"
    # system e user seguem separados: o system vira `--system-prompt` (estável, cacheável).
    assert chat.await_args.kwargs["system"] == "Seja breve."
    assert chat.await_args.kwargs["prompt"] == "quanto é 6x7?"


async def test_complete_cli_translates_unavailable_to_llm_error():
    """O chamador só entende LLMUnavailable — erro do host não pode vazar."""
    chat = AsyncMock(side_effect=DesktopHostUnavailable("desligado"))
    with patch.object(desktop_host, "cli_chat", chat):
        with pytest.raises(llm.LLMUnavailable, match="indisponível"):
            await llm._complete_claude_cli(system="", user="oi", model="", max_tokens=10, timeout=30)


async def test_complete_cli_translates_failure_to_llm_error():
    chat = AsyncMock(side_effect=DesktopHostError("timeout"))
    with patch.object(desktop_host, "cli_chat", chat):
        with pytest.raises(llm.LLMUnavailable, match="falhou"):
            await llm._complete_codex_cli(system="", user="oi", model="", max_tokens=10, timeout=30)


async def test_codex_executor_selects_codex():
    chat = AsyncMock(return_value={"text": "ok", "agent": "codex", "duration_ms": 10})
    with patch.object(desktop_host, "cli_chat", chat):
        result = await llm._complete_codex_cli(system="", user="oi", model="", max_tokens=10, timeout=30)
    assert chat.await_args.kwargs["agent"] == "codex"
    assert result.provider == "cli-codex"


# ---------------------------------------------------------------------------
# Roteamento por papel
# ---------------------------------------------------------------------------


def test_cli_roles_parses_comma_list():
    from app.config import Settings

    s = Settings(llm_cli_roles="chief, consolidation ")
    assert s.cli_roles == {"chief", "consolidation"}


def test_cli_roles_empty_when_not_configured(monkeypatch):
    # `Settings` lê o ambiente: sem limpar a variável, o teste enxergaria a
    # configuração real da máquina em vez do padrão do código.
    monkeypatch.delenv("LLM_CLI_ROLES", raising=False)
    from app.config import Settings

    assert Settings(_env_file=None).cli_roles == set()


def test_agent_role_stays_out_by_default():
    """Os 15 turnos de agente não devem ir para o CLI: lento e caro em contexto."""
    from app.config import Settings

    assert "agent" not in Settings(llm_cli_roles="chief,consolidation").cli_roles


# ---------------------------------------------------------------------------
# Rede de proteção: CLI assume quando a cadeia de provedores cai
# ---------------------------------------------------------------------------


def test_cache_key_names_the_bad_argument():
    """Antes explodia com um TypeError cru vindo de dentro do join."""
    with pytest.raises(ValueError, match="'model' deve ser str"):
        llm._cache_key(operation="complete", system="a", user="b", model=None, max_tokens=10)


def test_cache_key_accepts_valid_input():
    assert llm._cache_key(operation="complete", system="a", user="b", model="m", max_tokens=10)


def test_cli_fallback_empty_by_default(monkeypatch):
    monkeypatch.delenv("LLM_CLI_FALLBACK", raising=False)
    from app.config import Settings

    assert Settings(_env_file=None).llm_cli_fallback == ""


async def test_cli_rescues_when_every_provider_fails(monkeypatch):
    """Erro transitório do provedor não pode mais virar 'LLM indisponível'."""
    # Sem depender de chave real no ambiente (.env): o gate llm_enabled() é simulado.
    monkeypatch.setattr(llm, "llm_enabled", lambda: True)
    from app.services.llm_contracts import LLMErrorKind, ProviderCallError, RoutingError

    monkeypatch.setattr(llm._settings, "llm_cli_fallback", "claude", raising=False)
    monkeypatch.setattr(llm._settings, "llm_cli_roles", "", raising=False)
    falha = RoutingError(
        [
            ProviderCallError(
                provider="openrouter",
                kind=LLMErrorKind.PROVIDER_ERROR,
                message="caiu",
                retryable=True,
            )
        ]
    )
    resgate = AsyncMock(return_value={"text": "resposta do CLI", "agent": "claude", "duration_ms": 5})

    with (
        patch.object(llm.llm_runtime, "execute", AsyncMock(side_effect=falha)),
        patch.object(desktop_host, "cli_chat", resgate),
    ):
        out = await llm.complete(system="s", user="u", model="m", max_tokens=50, model_role="agent")

    assert out == "resposta do CLI"
    resgate.assert_awaited_once()


async def test_original_error_survives_when_cli_also_fails(monkeypatch):
    from app.services.llm_contracts import LLMErrorKind, ProviderCallError, RoutingError

    monkeypatch.setattr(llm._settings, "llm_cli_fallback", "claude", raising=False)
    monkeypatch.setattr(llm._settings, "llm_cli_roles", "", raising=False)
    falha = RoutingError(
        [
            ProviderCallError(
                provider="openrouter",
                kind=LLMErrorKind.PROVIDER_ERROR,
                message="caiu",
                retryable=True,
            )
        ]
    )

    with (
        patch.object(llm.llm_runtime, "execute", AsyncMock(side_effect=falha)),
        patch.object(desktop_host, "cli_chat", AsyncMock(side_effect=DesktopHostError("CLI fora"))),
    ):
        with pytest.raises(llm.LLMUnavailable):
            await llm.complete(system="s", user="u", model="m", max_tokens=50, model_role="agent")


async def test_no_rescue_when_fallback_not_configured(monkeypatch):
    from app.services.llm_contracts import LLMErrorKind, ProviderCallError, RoutingError

    monkeypatch.setattr(llm._settings, "llm_cli_fallback", "", raising=False)
    falha = RoutingError(
        [
            ProviderCallError(
                provider="openrouter",
                kind=LLMErrorKind.PROVIDER_ERROR,
                message="caiu",
                retryable=True,
            )
        ]
    )
    nunca = AsyncMock()

    with (
        patch.object(llm.llm_runtime, "execute", AsyncMock(side_effect=falha)),
        patch.object(desktop_host, "cli_chat", nunca),
    ):
        with pytest.raises(llm.LLMUnavailable):
            await llm.complete(system="s", user="u", model="m", max_tokens=50, model_role="agent")

    nunca.assert_not_awaited()


async def test_no_double_call_when_role_already_uses_cli(monkeypatch):
    """Papel que já vai pelo CLI não deve tentar o CLI de novo como resgate."""
    # Sem depender de chave real no ambiente (.env): o gate llm_enabled() é simulado.
    monkeypatch.setattr(llm, "llm_enabled", lambda: True)
    monkeypatch.setattr(llm._settings, "llm_cli_fallback", "claude", raising=False)
    monkeypatch.setattr(llm._settings, "llm_cli_roles", "chief", raising=False)
    chat = AsyncMock(side_effect=DesktopHostError("CLI fora"))

    with patch.object(desktop_host, "cli_chat", chat):
        with pytest.raises(llm.LLMUnavailable):
            await llm.complete(system="s", user="u", model="m", max_tokens=50, model_role="chief")

    assert chat.await_count == 1


# ---------------------------------------------------------------------------
# Modelo por papel no desvio para o CLI
# ---------------------------------------------------------------------------


@pytest.fixture
def cli_chief(monkeypatch):
    monkeypatch.setattr(llm, "llm_enabled", lambda: True)
    monkeypatch.setattr(llm._settings, "llm_cli_roles", "chief,consolidation", raising=False)
    monkeypatch.setattr(llm._settings, "llm_cli_agent", "claude", raising=False)
    monkeypatch.setattr(llm._settings, "claude_model_chief", "", raising=False)


def _cli_ok():
    return AsyncMock(return_value={"text": "ok", "agent": "claude", "duration_ms": 5})


async def test_claude_cli_role_uses_sonnet_not_account_default(cli_chief):
    assert llm._settings.claude_model_for("chief") == "sonnet"
    chat = _cli_ok()
    with patch.object(desktop_host, "cli_chat", chat):
        await llm.complete(system="s", user="u", model="m", max_tokens=50, model_role="chief")
    assert chat.await_args.kwargs["model"] == "sonnet"


async def test_claude_cli_role_respects_config_override(cli_chief, monkeypatch):
    monkeypatch.setattr(llm._settings, "claude_model_chief", "haiku", raising=False)
    chat = _cli_ok()
    with patch.object(desktop_host, "cli_chat", chat):
        await llm.complete(system="s", user="u", model="m", max_tokens=50, model_role="chief")
    assert chat.await_args.kwargs["model"] == "haiku"


async def test_claude_cli_consolidation_follows_chief_model(cli_chief):
    chat = _cli_ok()
    with patch.object(desktop_host, "cli_chat", chat):
        await llm.complete(system="s", user="u", model="m", max_tokens=50, model_role="consolidation")
    assert chat.await_args.kwargs["model"] == "sonnet"


async def test_codex_cli_keeps_empty_model(cli_chief, monkeypatch):
    monkeypatch.setattr(llm._settings, "llm_cli_agent", "codex", raising=False)
    chat = _cli_ok()
    with patch.object(desktop_host, "cli_chat", chat):
        await llm.complete(system="s", user="u", model="m", max_tokens=50, model_role="chief")
    assert chat.await_args.kwargs["model"] is None


def test_cli_model_for_unknown_role_falls_back_to_chief_default():
    assert llm._cli_model_for("claude", "papel-desconhecido") == llm._settings.claude_model_for("chief")
    assert llm._cli_model_for("codex", "chief") == ""
