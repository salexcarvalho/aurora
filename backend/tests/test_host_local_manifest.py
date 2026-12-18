"""Manifesto de agentes locais: carga, validação (AC1) e parâmetros."""

from __future__ import annotations

import copy
import json

import pytest

from app.host_local import manifest as manifest_module
from app.host_local.manifest import get_manifest, load_manifest, parse_manifest
from app.host_local.params import validate_params

F1_VERBS = {
    "system": {"app.open", "folder.open", "app.close", "screen.read"},
    "chrome": {"app.open", "url.open"},
    "vscode": {"project.open", "file.open", "claude.open"},
    "teams": {"app.open", "meeting.join"},
    "hermes": {"agenda.sync"},
    "orca": {"app.open", "project.open", "worktree.list", "sessions.status"},
    "git": {"worktree.add"},
}


def _agent(**overrides) -> dict:
    base = {
        "id": "demo",
        "name": "Demo",
        "app": {"kind": "cli", "executables": ["demo"], "protocol": None},
        "aliases": ["demo"],
        "enabled_flag": "LOCAL_AGENT_DEMO_ENABLED",
        "capabilities": [
            {
                "verb": "thing.open",
                "summary": "Abrir",
                "params": {"type": "object", "additionalProperties": False, "properties": {}},
                "risk": "R0",
                "approval": "none",
                "timeout_ms": 1000,
                "evidence": ["pid"],
            }
        ],
    }
    base.update(overrides)
    return base


def _capability(**overrides) -> dict:
    cap = copy.deepcopy(_agent()["capabilities"][0])
    cap.update(overrides)
    return cap


def _parse(*agents: dict):
    return parse_manifest({"schema_version": 1, "agents": list(agents)})


def test_real_manifest_loads_f1_agents_without_errors():
    loaded = get_manifest()
    assert loaded.errors == {}
    assert {key: {cap.verb for cap in spec.capabilities} for key, spec in loaded.agents.items()} == F1_VERBS


R2_VERBS = {
    ("system", "app.close"),
    ("system", "screen.read"),
    ("vscode", "claude.open"),
    ("git", "worktree.add"),
}
R1_VERBS = {("hermes", "agenda.sync"), ("orca", "app.open"), ("orca", "project.open"), ("orca", "worktree.list")}


def test_real_manifest_f1_verbs_are_r0_except_the_declared_r2():
    for spec in get_manifest().agents.values():
        for cap in spec.capabilities:
            key = (spec.id, cap.verb)
            expected = ("R2", "voice") if key in R2_VERBS else ("R1", "none") if key in R1_VERBS else ("R0", "none")
            assert (cap.risk, cap.approval) == expected
            assert cap.destructive is False
            assert bool(cap.preview_template) == (cap.risk == "R2")


def test_destructive_verb_requires_voice_phrase_with_confirm_phrase():
    base = {"risk": "R2", "approval": "voice_phrase", "preview_template": "Derrubar", "destructive": True}
    assert "demo" in _parse(_agent(capabilities=[_capability(**base, confirm_phrase="confirma derrubar")])).agents
    assert "demo" in _parse(_agent(capabilities=[_capability(**base)])).errors  # sem frase
    plain = {**base, "approval": "voice", "confirm_phrase": "confirma derrubar"}
    assert "demo" in _parse(_agent(capabilities=[_capability(**plain)])).errors  # frase sem voice_phrase
    no_phrase = {**base, "approval": "voice", "confirm_phrase": None}
    assert "demo" in _parse(_agent(capabilities=[_capability(**no_phrase)])).errors  # destrutivo sem voice_phrase


def test_r2_verb_without_preview_template_is_rejected():
    cap = _capability(risk="R2", approval="voice")
    loaded = _parse(_agent(capabilities=[cap]))
    assert "demo" not in loaded.agents
    assert "preview_template" in loaded.errors["demo"]


def test_r2_verb_with_preview_template_is_accepted():
    cap = _capability(risk="R2", approval="voice", preview_template="Fechar {app}")
    assert "demo" in _parse(_agent(capabilities=[cap])).agents


def test_risk_below_policy_floor_is_rejected():
    cap = _capability(verb="app.close", risk="R0")
    loaded = _parse(_agent(id="system", enabled_flag="LOCAL_AGENT_SYSTEM_ENABLED", capabilities=[cap]))
    assert "abaixo do piso" in loaded.errors["system"]


def test_params_without_additional_properties_false_is_rejected():
    cap = _capability(params={"type": "object", "properties": {}})
    assert "demo" in _parse(_agent(capabilities=[cap])).errors


@pytest.mark.parametrize("risk", ["R3", "R9"])
def test_undeclarable_risk_is_rejected(risk):
    assert "demo" in _parse(_agent(capabilities=[_capability(risk=risk)])).errors


def test_approval_must_match_risk():
    assert "demo" in _parse(_agent(capabilities=[_capability(approval="voice")])).errors


def test_invalid_agent_does_not_disable_the_others():
    bad = _agent(id="Bad Id")
    loaded = _parse(bad, _agent(id="good", enabled_flag="LOCAL_AGENT_GOOD_ENABLED"))
    assert list(loaded.agents) == ["good"]
    assert "Bad Id" in loaded.errors


def test_duplicate_agent_id_is_reported():
    loaded = _parse(_agent(), _agent())
    assert list(loaded.agents) == ["demo"]
    assert loaded.errors["demo"] == "id duplicado"


def test_wrong_schema_version_disables_everything():
    loaded = parse_manifest({"schema_version": 2, "agents": [_agent()]})
    assert loaded.agents == {}
    assert "manifest" in loaded.errors


def test_missing_or_broken_file_returns_error_not_exception(tmp_path):
    assert "manifest" in load_manifest(tmp_path / "nope.json").errors
    broken = tmp_path / "broken.json"
    broken.write_text("{", encoding="utf-8")
    assert "manifest" in load_manifest(broken).errors


def test_load_manifest_reads_given_path(tmp_path):
    path = tmp_path / "m.json"
    path.write_text(json.dumps({"schema_version": 1, "agents": [_agent()]}), encoding="utf-8")
    assert list(load_manifest(path).agents) == ["demo"]
    assert manifest_module.manifest_path().name == "local-agents.json"


def test_manifest_path_follows_reference_dir(tmp_path, monkeypatch):
    """No container REFERENCE_DIR aponta para /app/docs/reference; o manifesto segue o mesmo mecanismo."""
    from app.config import get_settings

    (tmp_path / "configs").mkdir()
    monkeypatch.setenv("REFERENCE_DIR", str(tmp_path))
    get_settings.cache_clear()
    try:
        assert manifest_module.manifest_path() == tmp_path / "configs" / "local-agents.json"
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


def test_manifest_path_default_is_repo_reference(monkeypatch):
    """Host agent (sem REFERENCE_DIR) lê do repo e o arquivo existe."""
    from app.config import get_settings

    monkeypatch.delenv("REFERENCE_DIR", raising=False)
    monkeypatch.setenv("REFERENCE_DIR", "")
    get_settings.cache_clear()
    try:
        assert manifest_module.manifest_path().is_file()
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["name"],
    "properties": {"name": {"type": "string", "enum": ["a", "b"]}, "tag": {"type": "string", "pattern": "^[a-z]+$"}},
}


@pytest.mark.parametrize(
    "params",
    [
        {"name": "a"},
        {"name": "b", "tag": "abc"},
    ],
)
def test_validate_params_accepts(params):
    assert validate_params(SCHEMA, params) is None


@pytest.mark.parametrize(
    "params",
    [
        [],
        {},
        {"name": "c"},
        {"name": 1},
        {"name": "a", "extra": "x"},
        {"name": "a", "tag": "A1"},
        {"name": "a", "tag": "ab;rm"},
        {"name": "a", "tag": "--flag"},
        {"name": "a", "tag": "ab\ncd"},
    ],
)
def test_validate_params_rejects(params):
    assert validate_params(SCHEMA, params) is not None


def test_policy_local_prefix_floor_and_fail_closed():
    from app.services import aurora_policy

    allowed = aurora_policy.check("host:local.chrome.url.open", {"declared_risk": "R0"})
    assert allowed.allowed
    # Risco declarado nunca reduz o piso: app.close segue R2 mesmo declarado R0.
    assert aurora_policy.check("host:local.system.app.close", {"declared_risk": "R0"}).needs_approval
    # Verbo desconhecido sem risco declarado: fail-closed (R2).
    assert aurora_policy.check("host:local.novo.verbo").needs_approval
    # Verbos fora do prefixo local não ganham o risco declarado.
    assert aurora_policy.check("host:open-app", {"declared_risk": "R0"}).needs_approval


def test_hermes_agenda_sync_contract():
    spec = get_manifest().agents["hermes"]
    cap = spec.capability("agenda.sync")
    assert spec.enabled_flag == "LOCAL_AGENT_HERMES_ENABLED"
    assert cap is not None and cap.risk == "R1" and cap.approval == "none"
    assert cap.timeout_ms == 180_000 and cap.evidence == ["captured_at", "job_status"]
    assert cap.params == {"type": "object", "additionalProperties": False, "properties": {}}
    assert validate_params(cap.params, {}) is None
    assert validate_params(cap.params, {"job_id": "outro"}) is not None
