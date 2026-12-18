"""Execução headless de agente de código: guardrails e parsing."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

import pytest

from app.services import desktop_host, operational_tools
from app.services.desktop_host import DesktopHostError, DesktopHostUnavailable


@pytest.fixture
def enabled(monkeypatch):
    monkeypatch.setenv("DESKTOP_HOST_CONTROL_ENABLED", "true")
    monkeypatch.setenv("CODE_AGENT_HEADLESS_ENABLED", "true")
    # Sem URL de agente, o código executa localmente em vez de proxyar.
    monkeypatch.setattr(desktop_host, "_agent_url", lambda: "")


# ---------------------------------------------------------------------------
# Gates
# ---------------------------------------------------------------------------


async def test_requires_host_control_flag(monkeypatch):
    monkeypatch.setenv("DESKTOP_HOST_CONTROL_ENABLED", "false")
    with pytest.raises(DesktopHostUnavailable):
        await desktop_host.run_agent_headless(prompt="oi", cwd="/tmp")


async def test_requires_its_own_headless_flag(monkeypatch):
    """Controle de desktop ligado NÃO basta: headless tem gate separado."""
    monkeypatch.setenv("DESKTOP_HOST_CONTROL_ENABLED", "true")
    monkeypatch.setenv("CODE_AGENT_HEADLESS_ENABLED", "false")
    with pytest.raises(DesktopHostUnavailable, match="CODE_AGENT_HEADLESS_ENABLED"):
        await desktop_host.run_agent_headless(prompt="oi", cwd="/tmp")


async def test_headless_flag_defaults_to_disabled(monkeypatch):
    monkeypatch.delenv("CODE_AGENT_HEADLESS_ENABLED", raising=False)
    assert desktop_host.headless_agent_enabled() is False


# ---------------------------------------------------------------------------
# Validação de entrada
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("prompt", ["", "   "])
async def test_rejects_empty_prompt(enabled, prompt):
    with pytest.raises(DesktopHostError, match="Prompt é obrigatório"):
        await desktop_host.run_agent_headless(prompt=prompt, cwd="/tmp")


async def test_rejects_oversized_prompt(enabled):
    with pytest.raises(DesktopHostError, match="excede o limite"):
        await desktop_host.run_agent_headless(prompt="x" * 20_001, cwd="/tmp")


async def test_rejects_empty_cwd(enabled):
    with pytest.raises(DesktopHostError, match="cwd.*obrigatório"):
        await desktop_host.run_agent_headless(prompt="oi", cwd="")


async def test_rejects_unknown_agent(enabled):
    with pytest.raises(DesktopHostError, match="Agente inválido"):
        await desktop_host.run_agent_headless(prompt="oi", cwd="/tmp", agent="gpt")


async def test_rejects_directory_outside_allowed_roots(enabled, monkeypatch, tmp_path):
    """Guardrail central: um comando de voz não pode apontar para fora das raízes."""
    permitido = tmp_path / "permitido"
    permitido.mkdir()
    fora = tmp_path / "fora"
    fora.mkdir()
    monkeypatch.setattr(desktop_host, "_allowed_desktop_roots", lambda: [permitido])

    with pytest.raises(DesktopHostError, match="fora das raízes permitidas"):
        await desktop_host.run_agent_headless(prompt="oi", cwd=str(fora))


# ---------------------------------------------------------------------------
# Construção do comando
# ---------------------------------------------------------------------------


def test_claude_argv_requests_json_output():
    argv = desktop_host._headless_argv("claude", "faça X", None)
    assert "-p" in argv and "faça X" in argv
    assert argv[argv.index("--output-format") + 1] == "json"


def test_codex_argv_skips_git_check():
    with patch("app.services.desktop_host.shutil.which", return_value="/usr/bin/codex"):
        argv = desktop_host._headless_argv("codex", "faça X", None)
    assert "exec" in argv and "--skip-git-repo-check" in argv


def test_argv_passes_model_when_given():
    argv = desktop_host._headless_argv("claude", "x", "claude-opus-5")
    assert argv[argv.index("--model") + 1] == "claude-opus-5"


def test_prompt_is_a_separate_argv_item_not_shell():
    """Prompt vai como argumento isolado — nunca interpolado em shell."""
    malicioso = 'x"; rm -rf / #'
    argv = desktop_host._headless_argv("claude", malicioso, None)
    assert malicioso in argv


def test_missing_cli_raises_instead_of_silent_failure():
    with patch("app.services.desktop_host.shutil.which", return_value=None):
        with pytest.raises(DesktopHostError, match="não encontrado"):
            desktop_host._headless_argv("codex", "x", None)


# ---------------------------------------------------------------------------
# Parsing da saída
# ---------------------------------------------------------------------------


def test_parses_claude_json_result():
    payload = json.dumps({"result": "feito", "is_error": False})
    assert desktop_host._parse_headless_output("claude", payload) == ("feito", False)


def test_propagates_claude_error_flag():
    payload = json.dumps({"result": "deu ruim", "is_error": True})
    assert desktop_host._parse_headless_output("claude", payload) == ("deu ruim", True)


def test_falls_back_to_raw_text_when_json_is_broken():
    """Melhor devolver texto imperfeito do que engolir a resposta do agente."""
    text, had_error = desktop_host._parse_headless_output("claude", "não é json")
    assert text == "não é json"
    assert had_error is False


def test_truncates_very_long_result():
    payload = json.dumps({"result": "x" * 30_000, "is_error": False})
    text, _ = desktop_host._parse_headless_output("claude", payload)
    assert len(text) == 20_000


def test_codex_output_is_used_raw():
    assert desktop_host._parse_headless_output("codex", "  pronto  ") == ("pronto", False)


# ---------------------------------------------------------------------------
# Contrato da ferramenta operacional
# ---------------------------------------------------------------------------


def test_tool_is_registered_as_write_and_requires_confirmation():
    spec = operational_tools.TOOL_SPECS["code.run_headless"]
    assert spec.risk == "write"
    assert spec.confirmation == "code_execution"
    assert spec.enabled is True


async def test_tool_without_confirmation_is_refused():
    check = operational_tools.permission_check(
        "code.run_headless",
        {"project_id": "abc", "prompt": "rode os testes"},
        confirmed=False,
    )
    assert check["allowed"] is False
    # A mensagem precisa dizer o que vai acontecer: quem confirma por voz não
    # vê a tela. O texto de `sensitive_action` fala de formulário.
    assert "escreve arquivos" in check["reason"]


async def test_tool_dispatch_forwards_to_project_runner():
    runner = AsyncMock(return_value={"status": "ok", "text": "pronto", "agent": "claude"})
    with patch.object(desktop_host, "run_agent_headless_in_project", runner):
        result = await operational_tools.execute(
            "code.run_headless",
            {"project_id": "abc123", "prompt": "rode os testes", "agent": "claude"},
            confirmed=True,
        )

    assert result["ok"] is True
    runner.assert_awaited_once()
    assert runner.await_args.args[0] == "abc123"
    assert runner.await_args.kwargs["prompt"] == "rode os testes"
