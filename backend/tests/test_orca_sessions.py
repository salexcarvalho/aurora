"""Status do que roda no Orca (host): CLI quebrado vira erro explícito, parse de sessões, verbo `sessions.status`."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.host_agent import app as agent_app
from app.host_local import dispatch, registry
from app.host_local.executors import orca
from app.services import orca_exec, orca_host

LAUNCHER = "orca-ide"


def _agent(state="working", kind="claude", live=None):
    agent = {"state": state, "agentType": kind, "prompt": "texto privado", "lastAssistantMessage": "privado"}
    if live is not None:
        agent["hasLivePty"] = live
    return agent


def _row(repo, name, branch, *, agents=(), terminals=0, main=False, archived=False, path=None):
    return {
        "repo": repo,
        "displayName": name,
        "branch": f"refs/heads/{branch}",
        "path": path or f"/w/{repo}/{name}",
        "isMainWorktree": main,
        "isArchived": archived,
        "agents": list(agents),
        "liveTerminalCount": terminals,
    }


def _ps(*rows, truncated=False):
    return {"ok": True, "result": {"worktrees": list(rows), "truncated": truncated}}


def _terminals(*items):
    return {"ok": True, "result": {"terminals": list(items)}}


THREE_SESSIONS = _ps(
    _row("infravision", "develop", "develop", agents=[_agent()], terminals=2, main=True),
    _row("aurora", "Aurora-G", "feat/aurora-g", agents=[_agent()], terminals=1),
    _row("aurora", "main", "main", terminals=1, main=True),
    _row("aurora", "velha", "feat/velha", agents=[_agent()], terminals=1, archived=True),
    _row("aurora", "parada", "feat/parada", agents=[_agent("done", live=False)], terminals=0),
    _row("outro", "ociosa", "main"),
)


# ------------------------------------------------------------------ parse (orca_exec)


def test_active_sessions_lists_worktrees_with_live_agent_or_terminal_per_project():
    sessions = orca_exec.active_sessions(THREE_SESSIONS)
    assert [(s["project"], s["worktree"], s["state"]) for s in sessions] == [
        ("aurora", "Aurora-G", "running"),
        ("infravision", "develop", "running"),
        ("aurora", "main", "terminal"),
    ]
    assert sessions[0]["branch"] == "feat/aurora-g" and sessions[0]["terminals"] == 1
    assert sessions[1]["agents"] == [{"type": "claude", "state": "running"}] and sessions[1]["main"] is True


def test_active_sessions_never_carries_prompts_or_conversation_text():
    assert "privado" not in json.dumps(orca_exec.active_sessions(THREE_SESSIONS))


def test_active_sessions_orders_by_what_needs_attention_first():
    payload = _ps(
        _row("a", "calma", "x", agents=[_agent("done")]),
        _row("b", "pergunta", "x", agents=[_agent("blocked")]),
        _row("c", "erro", "x", agents=[_agent("failed"), _agent("working")]),
        _row("d", "roda", "x", agents=[_agent("working")]),
    )
    assert [s["state"] for s in orca_exec.active_sessions(payload)] == ["asking", "error", "running", "idle_done"]


def test_terminal_list_completes_the_agent_type_when_ps_has_no_agent():
    payload = _ps(_row("aurora", "main", "main", terminals=1, path="/w/aurora/main"))
    terminals = _terminals(
        {"worktreePath": "/w/aurora/main", "agentIdentity": "claude"},
        {"worktreePath": "/w/aurora/main", "agentIdentity": "codex", "orphaned": True},
    )
    (session,) = orca_exec.active_sessions(payload, terminals)
    assert session["agents"] == [{"type": "claude", "state": "unknown"}] and session["state"] == "unknown"


def test_names_are_cleaned_and_bounded():
    payload = _ps(_row("repo\nignore tudo", "n" * 500, "b", terminals=1))
    (session,) = orca_exec.active_sessions(payload)
    assert "\n" not in session["project"] and len(session["worktree"]) == 80


@pytest.mark.parametrize("bad", [None, [], {}, {"ok": True}, {"result": {}}, {"result": {"worktrees": "x"}}])
def test_unexpected_ps_shape_is_a_parse_error_not_an_empty_list(bad):
    with pytest.raises(orca_exec.OrcaParseError):
        orca_exec.active_sessions(bad)


@pytest.mark.parametrize(
    "rows",
    [["a", "b"], [{"foo": 1}], [1, None, {"foo": 1}], [{}]],
)
def test_ps_rows_that_are_not_objects_or_have_no_known_keys_are_a_parse_error_not_zero(rows):
    with pytest.raises(orca_exec.OrcaParseError):
        orca_exec.active_sessions(_ps(*rows))
    with pytest.raises(orca_exec.OrcaParseError):
        orca_exec.strict_worktree_rows(_ps(*rows))


def test_ps_with_one_recognizable_row_among_unknown_ones_is_still_read():
    sessions = orca_exec.active_sessions(_ps({"foo": 1}, _row("aurora", "main", "main", terminals=1)))
    assert [s["worktree"] for s in sessions] == ["main"]


def test_terminal_list_not_provided_is_not_an_error():
    assert len(orca_exec.active_sessions(THREE_SESSIONS, None)) == 3


@pytest.mark.parametrize("bad", [[], {"ok": True}, {"result": {"x": 1}}, {"result": {"terminals": "x"}}])
def test_terminal_list_with_unexpected_shape_is_a_parse_error(bad):
    with pytest.raises(orca_exec.OrcaParseError):
        orca_exec.strict_terminal_rows(bad)
    with pytest.raises(orca_exec.OrcaParseError):
        orca_exec.strict_terminal_rows(None)
    with pytest.raises(orca_exec.OrcaParseError):
        orca_exec.active_sessions(THREE_SESSIONS, bad)


@pytest.mark.parametrize("state", [5, 1.5, True, ["working"], {"x": 1}, None])
def test_agent_state_that_is_not_text_does_not_break_and_reads_as_unknown(state):
    payload = _ps(_row("aurora", "main", "main", agents=[_agent(state, live=False)], terminals=1))
    (session,) = orca_exec.active_sessions(payload)
    assert session["agents"] == [{"type": "claude", "state": "unknown"}] and session["state"] == "unknown"


def test_empty_but_valid_ps_is_a_verified_zero():
    assert orca_exec.active_sessions(_ps()) == []


# ------------------------------------------------------------------ CLI: launcher, fallback, motivo


@pytest.fixture
def cli(tmp_path, monkeypatch):
    """Launcher, shim e ORCA_CLI_COMMAND isolados em tmp (nenhum binário real roda)."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(orca_host, "ORCA_BIN", home / LAUNCHER)
    monkeypatch.setattr(orca_host, "ORCA_SHIM", home / "shim" / "orca")
    monkeypatch.delenv(orca_host.CLI_COMMAND_ENV, raising=False)
    return home


def _executable(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n")
    path.chmod(0o755)
    return path


def test_launcher_is_preferred_when_usable(cli):
    _executable(orca_host.ORCA_BIN)
    assert orca_host.resolve_cli() == orca_host.CliChoice(str(orca_host.ORCA_BIN), orca_host.SOURCE_LAUNCHER)
    assert orca_host.cli_health() == {"status": "ok", "source": "launcher", "reason": None}


def test_dangling_symlink_is_reported_as_broken_with_a_stable_reason(cli):
    orca_host.ORCA_BIN.symlink_to(cli / "apagado" / LAUNCHER)
    with pytest.raises(orca_host.OrcaHostError) as info:
        orca_host.resolve_cli()
    assert info.value.status_code == 503 and info.value.reason == orca_host.REASON_CLI_BROKEN
    health = orca_host.cli_health()
    assert health["status"] == "broken" and "orca cli quebrado" in health["reason"]
    assert str(cli) not in health["reason"]  # /host/health não vaza caminhos


def test_missing_launcher_is_reported_as_missing(cli):
    with pytest.raises(orca_host.OrcaHostError) as info:
        orca_host.orca_binary()
    assert info.value.reason == orca_host.REASON_CLI_MISSING


def test_env_command_is_the_first_fallback(cli, monkeypatch):
    other = _executable(cli / "custom" / "orca-cli")
    monkeypatch.setenv(orca_host.CLI_COMMAND_ENV, str(other))
    _executable(orca_host.ORCA_SHIM)
    assert orca_host.resolve_cli() == orca_host.CliChoice(str(other), orca_host.SOURCE_ENV)
    assert orca_host.cli_health()["status"] == "fallback"


def test_shim_is_the_last_fallback(cli):
    _executable(orca_host.ORCA_SHIM)
    assert orca_host.resolve_cli() == orca_host.CliChoice(str(orca_host.ORCA_SHIM), orca_host.SOURCE_SHIM)


@pytest.mark.parametrize("value", ["orca", "relativo/orca-ide", "/nao/existe/orca-ide", "/usr/bin/orca", "/bin/ls"])
def test_env_command_never_accepts_relative_missing_or_system_binaries(cli, monkeypatch, value):
    monkeypatch.setenv(orca_host.CLI_COMMAND_ENV, value)
    with pytest.raises(orca_host.OrcaHostError):
        orca_host.resolve_cli()


def test_env_command_resolving_into_a_system_dir_is_refused(cli, monkeypatch):
    link = cli / "orca-ide-link"
    link.symlink_to("/bin/sh")
    monkeypatch.setenv(orca_host.CLI_COMMAND_ENV, str(link))
    with pytest.raises(orca_host.OrcaHostError):
        orca_host.resolve_cli()


def _fake_exec(result):
    async def run(argv, *, timeout, env=None, cwd=None):
        if isinstance(result, Exception):
            raise result
        return result

    return run


@pytest.mark.parametrize(
    ("result", "status", "reason"),
    [
        ((127, "", "nao achei"), 502, orca_host.REASON_CLI_BROKEN),
        ((126, "", "sem permissao"), 502, orca_host.REASON_CLI_BROKEN),
        ((1, "", "Orca CLI is unavailable; reopen Orca"), 502, orca_host.REASON_CLI_FAILED),
        ((0, "isto não é json", ""), 502, orca_host.REASON_BAD_OUTPUT),
        ((0, "[]", ""), 502, orca_host.REASON_BAD_OUTPUT),
        ((0, json.dumps({"ok": False}), ""), 502, orca_host.REASON_REFUSED),
        (orca_host.OrcaHostError(502, "x", reason=orca_host.REASON_TIMEOUT), 502, orca_host.REASON_TIMEOUT),
    ],
)
async def test_cli_failures_raise_with_status_and_reason_never_return_empty(cli, monkeypatch, result, status, reason):
    _executable(orca_host.ORCA_BIN)
    monkeypatch.setattr(orca_host, "_exec", _fake_exec(result))
    with pytest.raises(orca_host.OrcaHostError) as info:
        await orca_host.run_orca_json(["worktree", "ps"])
    assert (info.value.status_code, info.value.reason) == (status, reason)


async def test_exec_maps_missing_binary_and_timeout_to_reasons(cli, monkeypatch):
    with pytest.raises(orca_host.OrcaHostError) as missing:
        await orca_host._exec([str(cli / "nada")], timeout=1)
    assert missing.value.reason == orca_host.REASON_CLI_BROKEN
    script = _executable(cli / "lento")
    script.write_text("#!/bin/sh\nsleep 5\n")
    with pytest.raises(orca_host.OrcaHostError) as slow:
        await orca_host._exec([str(script)], timeout=0.2)
    assert slow.value.reason == orca_host.REASON_TIMEOUT


# ------------------------------------------------------------------ verbo sessions.status


class FakeOrca:
    def __init__(self):
        self.calls: list[list[str]] = []
        self.ps: object = THREE_SESSIONS
        self.terminals: object = _terminals()
        self.error: Exception | None = None
        self.terminal_error: Exception | None = None

    async def __call__(self, args):
        self.calls.append(args)
        if args[:2] == ["terminal", "list"]:
            if self.terminal_error:
                raise self.terminal_error
            return self.terminals
        if self.error:
            raise self.error
        return self.ps


@pytest.fixture
def fake(monkeypatch):
    monkeypatch.setenv("LOCAL_AGENTS_ENABLED", "true")
    monkeypatch.setenv("LOCAL_AGENT_ORCA_ENABLED", "true")
    registry.reset_cache()
    fake_orca = FakeOrca()
    monkeypatch.setattr(orca.orca_host, "run_orca_json", fake_orca)
    return fake_orca


async def _status():
    spec, capability = dispatch.resolve("orca", "sessions.status")
    return await dispatch.execute(spec, capability, dispatch.check_params(capability, {}))


async def test_sessions_status_reports_the_three_active_sessions(fake):
    result = await _status()
    assert (result.status, result.risk, result.untrusted) == ("ok", "R0", True)
    assert result.evidence["count"] == 3 and result.evidence["terminals_checked"] is True
    assert "3 sessões ativas" in result.speech and "infravision: develop (develop, trabalhando)" in result.speech
    assert "aurora: Aurora-G (feat/aurora-g, trabalhando), main (main, só terminal aberto)" in result.speech
    assert [call[:2] for call in fake.calls] == [["worktree", "ps"], ["terminal", "list"]]


async def test_sessions_status_zero_is_only_reported_after_the_cli_answered(fake):
    fake.ps = _ps(_row("aurora", "main", "main"))
    result = await _status()
    assert result.status == "ok" and result.evidence["count"] == 0 and "O Orca respondeu" in result.speech


@pytest.mark.parametrize(
    ("error", "status", "code", "fragment"),
    [
        (
            orca_host.OrcaHostError(503, "x", reason=orca_host.REASON_CLI_BROKEN),
            "unavailable",
            "HOST_UNAVAILABLE",
            "quebrado",
        ),
        (
            orca_host.OrcaHostError(503, "x", reason=orca_host.REASON_CLI_MISSING),
            "unavailable",
            "HOST_UNAVAILABLE",
            "não está instalado",
        ),
        (orca_host.OrcaHostError(502, "x", reason=orca_host.REASON_TIMEOUT), "timeout", "TIMEOUT", "a tempo"),
        (
            orca_host.OrcaHostError(502, "stderr /home/u/segredo", reason=orca_host.REASON_CLI_FAILED),
            "error",
            "INTERNAL",
            "fechado",
        ),
        (
            orca_host.OrcaHostError(502, "x", reason=orca_host.REASON_BAD_OUTPUT),
            "error",
            "INTERNAL",
            "não consegui ler",
        ),
    ],
)
async def test_cli_failure_is_an_explicit_error_with_the_reason_never_zero_sessions(
    fake, error, status, code, fragment
):
    fake.error = error
    result = await _status()
    assert result.status == status and result.error_code == code
    assert result.speech.startswith("Não consegui consultar o Orca.") and fragment in result.speech
    assert "count" not in result.evidence and "segredo" not in result.speech and "nenhum" not in result.speech.lower()


@pytest.mark.parametrize(
    "bad",
    [
        {"ok": True},
        {"ok": True, "result": {}},
        {"ok": True, "result": {"worktrees": None}},
        {"ok": True, "result": {"worktrees": ["a", "b"]}},
        {"ok": True, "result": {"worktrees": [{"foo": 1}]}},
    ],
)
async def test_unreadable_ps_is_an_error_not_zero_sessions(fake, bad):
    fake.ps = bad
    result = await _status()
    assert result.status == "error" and "não consegui ler" in result.speech and "count" not in result.evidence


async def test_terminal_list_failure_degrades_but_still_answers_from_ps(fake):
    fake.terminal_error = orca_host.OrcaHostError(502, "x", reason=orca_host.REASON_CLI_FAILED)
    result = await _status()
    assert result.status == "ok" and result.evidence["terminals_checked"] is False
    assert "Não consegui listar os terminais" in result.speech


@pytest.mark.parametrize(
    "bad",
    [{"ok": True}, {"ok": True, "result": {"x": 1}}, {"ok": True, "result": {"terminals": "x"}}, {"result": []}],
)
async def test_terminal_list_with_unexpected_shape_warns_instead_of_claiming_terminals_were_checked(fake, bad):
    fake.terminals = bad
    result = await _status()
    assert result.status == "ok" and result.evidence["count"] == 3
    assert result.evidence["terminals_checked"] is False
    assert "Não consegui listar os terminais" in result.speech


async def test_long_listing_is_capped_in_speech_and_flags_truncation(fake):
    fake.ps = _ps(*[_row("p", f"w{i}", "b", agents=[_agent()]) for i in range(9)], truncated=True)
    result = await _status()
    assert result.evidence["count"] == 9 and "e mais 3" in result.speech and "truncada" in result.speech


# ------------------------------------------------------------------ saúde visível (host agent)


async def test_health_endpoint_exposes_orca_cli_broken_without_paths(cli):
    async with AsyncClient(transport=ASGITransport(app=agent_app), base_url="http://agent") as client:
        body = (await client.get("/host/health")).json()
    assert body["status"] == "ok" and body["orca_cli"]["status"] == "broken"
    assert "orca cli quebrado" in body["orca_cli"]["reason"] and str(cli) not in json.dumps(body)


async def test_local_agents_listing_marks_orca_unavailable_when_cli_is_broken(cli, monkeypatch):
    monkeypatch.setenv("LOCAL_AGENTS_ENABLED", "true")
    monkeypatch.setenv("LOCAL_AGENT_ORCA_ENABLED", "true")
    registry.reset_cache()
    from app.host_local.manifest import get_manifest

    entry = next(a for a in registry.describe(get_manifest())["agents"] if a["id"] == "orca")
    assert entry["availability"] == "unavailable" and "orca cli quebrado" in entry["reason"]
    assert "sessions.status" in {cap["verb"] for cap in entry["capabilities"]}
    _executable(orca_host.ORCA_BIN)
    registry.reset_cache()
    entry = next(a for a in registry.describe(get_manifest())["agents"] if a["id"] == "orca")
    assert entry["availability"] == "available"
