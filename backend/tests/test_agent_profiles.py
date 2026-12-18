"""Perfis dos agentes headless: argv do Claude com settings próprio e Codex em sandbox."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.services import agent_profiles, desktop_host


def _flag(argv: list[str], name: str) -> str:
    return argv[argv.index(name) + 1]


def test_settings_file_is_absolute_and_valid_json():
    path = agent_profiles.CLAUDE_SETTINGS_PATH
    assert path.is_absolute()
    assert path.is_file()
    data = json.loads(path.read_text(encoding="utf-8"))
    deny = data["permissions"]["deny"]
    assert data["permissions"]["allow"] == []
    assert "Bash(sudo *)" in deny and "Bash(docker *)" in deny and "Bash(curl *)" in deny
    assert data["disableAllHooks"] is True


def test_settings_json_is_packaged():
    pyproject = (Path(__file__).resolve().parent.parent / "pyproject.toml").read_text(encoding="utf-8")
    assert "resources/*.json" in pyproject


def test_claude_argv_isolates_global_settings():
    argv = agent_profiles.claude_argv("/bin/claude", "faça X", None, agent_profiles.resolve("edit"))
    assert argv[:3] == ["/bin/claude", "-p", "faça X"]
    assert _flag(argv, "--output-format") == "json"
    assert _flag(argv, "--settings") == str(agent_profiles.CLAUDE_SETTINGS_PATH)
    assert Path(_flag(argv, "--settings")).is_absolute()
    assert _flag(argv, "--setting-sources") == ""
    assert "--strict-mcp-config" in argv
    assert _flag(argv, "--permission-prompts") == "none"
    assert "--dangerously-skip-permissions" not in argv
    assert "bypassPermissions" not in argv


@pytest.mark.parametrize(
    ("name", "mode", "turns"),
    [("read_only", "dontAsk", "15"), ("edit", "acceptEdits", "30"), ("edit_test", "acceptEdits", "40")],
)
def test_profiles_set_mode_and_turns(name, mode, turns):
    argv = agent_profiles.claude_argv("c", "p", None, agent_profiles.resolve(name))
    assert _flag(argv, "--permission-mode") == mode
    assert _flag(argv, "--max-turns") == turns


def test_read_only_profile_has_no_write_or_test_tools():
    tools = _flag(agent_profiles.claude_argv("c", "p", None, agent_profiles.resolve("read_only")), "--allowedTools")
    assert "Read" in tools.split(",")
    assert not {"Edit", "Write", "MultiEdit"} & set(tools.split(","))
    assert "pytest" not in tools


def test_edit_profile_edits_but_runs_no_commands():
    tools = _flag(agent_profiles.claude_argv("c", "p", None, agent_profiles.resolve("edit")), "--allowedTools").split(
        ","
    )
    assert {"Edit", "Write"} <= set(tools)
    assert not any(tool.startswith("Bash(pytest") for tool in tools)


def test_edit_test_profile_runs_tests_but_not_arbitrary_bash():
    tools = _flag(
        agent_profiles.claude_argv("c", "p", None, agent_profiles.resolve("edit_test")), "--allowedTools"
    ).split(",")
    assert "Bash(pytest*)" in tools
    assert "Bash" not in tools and "Bash(*)" not in tools
    assert not any("sudo" in tool or "curl" in tool or "docker" in tool for tool in tools)


def test_default_profile_is_edit_and_unknown_is_error():
    assert agent_profiles.resolve(None).name == "edit"
    assert agent_profiles.resolve("  EDIT_TEST ").name == "edit_test"
    with pytest.raises(ValueError, match="inválido"):
        agent_profiles.resolve("root")


def test_model_flag_is_added_when_given():
    argv = agent_profiles.claude_argv("c", "p", "claude-opus-5", agent_profiles.resolve("edit"))
    assert _flag(argv, "--model") == "claude-opus-5"


def test_codex_always_uses_workspace_write_sandbox():
    argv = agent_profiles.codex_argv("/bin/codex", "faça X", "m1")
    assert argv[:2] == ["/bin/codex", "exec"]
    assert _flag(argv, "--sandbox") == "workspace-write"
    assert "--skip-git-repo-check" in argv
    assert "faça X" in argv
    assert _flag(argv, "--model") == "m1"
    assert "--dangerously-bypass-approvals-and-sandbox" not in argv


def test_headless_argv_dispatches_by_agent(monkeypatch):
    monkeypatch.setattr(desktop_host, "_configured_executable", lambda *_a: "/bin/claude")
    monkeypatch.setattr(desktop_host.shutil, "which", lambda name: f"/bin/{name}")
    claude = desktop_host._headless_argv("claude", "p", None, agent_profiles.resolve("read_only"))
    assert _flag(claude, "--permission-mode") == "dontAsk"
    codex = desktop_host._headless_argv("codex", "p", None)
    assert _flag(codex, "--sandbox") == "workspace-write"


async def test_run_agent_headless_rejects_unknown_profile(monkeypatch, tmp_path):
    monkeypatch.setenv("DESKTOP_HOST_CONTROL_ENABLED", "true")
    monkeypatch.setenv("CODE_AGENT_HEADLESS_ENABLED", "true")
    monkeypatch.delenv("DESKTOP_HOST_AGENT_URL", raising=False)
    with pytest.raises(desktop_host.DesktopHostError, match="Perfil de agente inválido"):
        await desktop_host.run_agent_headless(prompt="oi", cwd=str(tmp_path), profile="root")


async def test_profile_travels_to_host_agent_payload(monkeypatch):
    monkeypatch.setenv("DESKTOP_HOST_CONTROL_ENABLED", "true")
    monkeypatch.setenv("CODE_AGENT_HEADLESS_ENABLED", "true")
    monkeypatch.setenv("DESKTOP_HOST_AGENT_URL", "http://agent:8092")
    seen = {}

    async def fake_via(method, path, payload=None, **kwargs):
        seen.update(path=path, payload=payload, action=kwargs.get("approval_action"))
        return {"status": "ok"}

    monkeypatch.setattr(desktop_host, "_via_agent", fake_via)
    await desktop_host.run_agent_headless(prompt="oi", cwd="/p", profile="edit_test")
    assert seen["payload"]["profile"] == "edit_test"
    assert seen["action"] == "run-agent"
