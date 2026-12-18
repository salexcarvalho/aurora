"""Rota genérica `POST /host/local/{agent}/{verb}` do host agent: auth, flags, política e aprovação (AC4, AC8, AC13)."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.host_agent import app as agent_app
from app.host_local import dispatch, models, registry
from app.host_local.executors import launch
from app.host_local.manifest import parse_manifest
from app.services import approval_token, desktop_host

TOKEN = "test-token-123"
SECRET = "approval-secret-" + "x" * 32
CHROME_PATH = "/host/local/chrome/url.open"
URL_BODY = {"url": "https://example.com/"}


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("DESKTOP_HOST_AGENT_TOKEN", TOKEN)
    monkeypatch.setenv("HOST_AGENT_APPROVAL_SECRET", SECRET)
    monkeypatch.setenv("DESKTOP_HOST_CONTROL_ENABLED", "true")
    monkeypatch.setenv("LOCAL_AGENTS_ENABLED", "true")
    monkeypatch.setenv("LOCAL_AGENT_CHROME_ENABLED", "true")
    monkeypatch.setenv("LOCAL_AGENT_SYSTEM_ENABLED", "true")
    monkeypatch.setattr(launch, "ensure_powershell", lambda: None)
    approval_token.reset_replay_cache()
    registry.reset_cache()

    async def fake_shell(*argv):
        return 0, "777", ""

    monkeypatch.setattr(launch.desktop_host, "_run_host_command", fake_shell)


@pytest_asyncio.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=agent_app), base_url="http://agent") as c:
        yield c


def _auth(**extra) -> dict:
    return {"X-Host-Agent-Token": TOKEN, **extra}


def _signed(action: str, path: str, body: dict | None) -> dict:
    token = approval_token.issue(action, desktop_host.approval_payload(path, body))
    return _auth(**{approval_token.APPROVAL_HEADER: token})


async def test_r0_verb_runs_with_static_token_only(client):
    r = await client.post(CHROME_PATH, json=URL_BODY, headers=_auth())
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok" and body["agent"] == "chrome" and body["verb"] == "url.open"
    assert body["evidence"] == {"host": "example.com", "pid": 777}


async def test_hermes_agenda_sync_is_r1_through_the_generic_route(client, monkeypatch):
    async def fake_sync(_spec, _params):
        return models.Outcome({"captured_at": "2026-11-15T10:00:00-03:00", "job_status": "completed"}, "Feito.")

    monkeypatch.setenv("LOCAL_AGENT_HERMES_ENABLED", "true")
    monkeypatch.setitem(dispatch._EXECUTORS["hermes"], "agenda.sync", fake_sync)
    path = "/host/local/hermes/agenda.sync"

    r = await client.post(path, json={}, headers=_auth())
    assert r.status_code == 200 and r.json()["status"] == "ok" and r.json()["risk"] == "R1"
    assert (await client.post(path, json={"job_id": "x"}, headers=_auth())).status_code == 422
    monkeypatch.setenv("LOCAL_AGENT_HERMES_ENABLED", "false")
    off = await client.post(path, json={}, headers=_auth())
    assert off.status_code == 503 and "LOCAL_AGENT_HERMES_ENABLED" in off.json()["detail"]


async def test_requires_token(client):
    assert (await client.post(CHROME_PATH, json=URL_BODY)).status_code == 401
    wrong = await client.post(CHROME_PATH, json=URL_BODY, headers={"X-Host-Agent-Token": "x"})
    assert wrong.status_code == 401
    assert (await client.get("/host/local/agents")).status_code == 401


async def test_master_flag_off_returns_actionable_503(client, monkeypatch):
    monkeypatch.delenv("LOCAL_AGENTS_ENABLED")
    r = await client.post(CHROME_PATH, json=URL_BODY, headers=_auth())
    assert r.status_code == 503 and "LOCAL_AGENTS_ENABLED=true" in r.json()["detail"]
    listing = await client.get("/host/local/agents", headers=_auth())
    assert listing.status_code == 503


async def test_agent_flag_off_returns_503(client, monkeypatch):
    monkeypatch.setenv("LOCAL_AGENT_CHROME_ENABLED", "false")
    r = await client.post(CHROME_PATH, json=URL_BODY, headers=_auth())
    assert r.status_code == 503 and "LOCAL_AGENT_CHROME_ENABLED" in r.json()["detail"]


async def test_host_control_off_returns_503(client, monkeypatch):
    monkeypatch.setenv("DESKTOP_HOST_CONTROL_ENABLED", "false")
    assert (await client.post(CHROME_PATH, json=URL_BODY, headers=_auth())).status_code == 503


@pytest.mark.parametrize("path", ["/host/local/nope/app.open", "/host/local/chrome/page.read"])
async def test_unknown_agent_or_verb_is_404(client, path):
    assert (await client.post(path, json={}, headers=_auth())).status_code == 404


async def test_invalid_params_are_422_and_do_not_execute(client):
    for body in ({"url": "javascript:alert(1)"}, {"url": "https://a.com", "extra": 1}, {}):
        r = await client.post(CHROME_PATH, json=body, headers=_auth())
        assert r.status_code == 422, body
    bad_json = await client.post(CHROME_PATH, content=b"{", headers=_auth())
    assert bad_json.status_code == 422


async def test_listing_reports_agents_flags_and_verbs(client):
    r = await client.get("/host/local/agents", headers=_auth())
    assert r.status_code == 200
    data = r.json()
    by_id = {item["id"]: item for item in data["agents"]}
    assert set(by_id) == {"system", "chrome", "vscode", "teams", "hermes", "orca", "git"}
    assert by_id["chrome"]["enabled"] is True and by_id["vscode"]["enabled"] is False
    assert {cap["verb"] for cap in by_id["chrome"]["capabilities"]} == {"app.open", "url.open"}
    assert data["errors"] == {}
    assert "executables" not in json.dumps(data)


# --- R2: aprovação assinada obrigatória mesmo com token estático (AC4) -------------------------------------


@pytest.fixture
def r2_verb(monkeypatch):
    """Manifesto sintético com um verbo R2 (nenhum verbo R2 existe na F1) para provar o portão genérico."""
    raw = {
        "id": "system",
        "name": "Sistema",
        "app": {"kind": "windows_app"},
        "aliases": ["sistema"],
        "enabled_flag": "LOCAL_AGENT_SYSTEM_ENABLED",
        "capabilities": [
            {
                "verb": "app.close",
                "summary": "Fechar",
                "params": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["app"],
                    "properties": {"app": {"type": "string", "enum": ["spotify"]}},
                },
                "risk": "R2",
                "approval": "voice",
                "timeout_ms": 1000,
                "evidence": ["app"],
                "preview_template": "Fechar {app}",
            }
        ],
    }
    loaded = parse_manifest({"schema_version": 1, "agents": [raw]})
    assert loaded.errors == {}
    calls: list[dict] = []

    async def close(_spec, params):
        calls.append(params)
        return models.Outcome({"app": params["app"]}, "Fechei.")

    monkeypatch.setattr(dispatch, "get_manifest", lambda: loaded)
    monkeypatch.setitem(dispatch._EXECUTORS, "system", {"app.close": close})
    return calls


R2_PATH = "/host/local/system/app.close"
R2_BODY = {"app": "spotify"}


async def test_r2_without_approval_is_403_even_with_valid_token(client, r2_verb):
    r = await client.post(R2_PATH, json=R2_BODY, headers=_auth())
    assert r.status_code == 403 and r2_verb == []


async def test_r2_with_valid_approval_executes_once(client, r2_verb):
    headers = _signed("local.system.app.close", R2_PATH, R2_BODY)
    first = await client.post(R2_PATH, json=R2_BODY, headers=headers)
    assert first.status_code == 200 and first.json()["status"] == "ok" and r2_verb == [R2_BODY]
    replay = await client.post(R2_PATH, json=R2_BODY, headers=headers)
    assert replay.status_code == 403 and len(r2_verb) == 1


async def test_r2_approval_for_other_body_is_refused(client, r2_verb):
    headers = _signed("local.system.app.close", R2_PATH, {"app": "spotify", "x": 1})
    r = await client.post(R2_PATH, json=R2_BODY, headers=headers)
    assert r.status_code == 403 and r2_verb == []


async def test_r2_approval_for_other_action_is_refused(client, r2_verb):
    headers = _signed("local.chrome.url.open", R2_PATH, R2_BODY)
    assert (await client.post(R2_PATH, json=R2_BODY, headers=headers)).status_code == 403


async def test_r2_without_approval_secret_fails_closed(client, r2_verb, monkeypatch):
    headers = _signed("local.system.app.close", R2_PATH, R2_BODY)
    monkeypatch.delenv("HOST_AGENT_APPROVAL_SECRET")
    assert (await client.post(R2_PATH, json=R2_BODY, headers=headers)).status_code == 403


@pytest.mark.parametrize(
    ("path", "body"), [("/host/local/system/app.close", {"app": "spotify"}), ("/host/local/system/screen.read", {})]
)
async def test_real_manifest_r2_verbs_refuse_without_signed_approval(client, path, body):
    assert (await client.post(path, json=body, headers=_auth())).status_code == 403


# --- AC8: nenhum shell no pacote host_local ------------------------------------------------------------------

_HOST_LOCAL = Path(__file__).resolve().parents[1] / "app" / "host_local"
_FORBIDDEN_CALLS = {"system", "popen", "create_subprocess_shell", "getoutput", "getstatusoutput"}


def test_host_local_never_uses_a_shell():
    for source in _HOST_LOCAL.rglob("*.py"):
        tree = ast.parse(source.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.keyword) and node.arg == "shell":
                pytest.fail(f"{source.name}: argumento shell=")
            if isinstance(node, ast.Call):
                name = getattr(node.func, "attr", getattr(node.func, "id", ""))
                assert name not in _FORBIDDEN_CALLS, f"{source.name}: chamada {name}"
                assert name != "create_subprocess_exec", f"{source.name}: use os helpers de desktop_host"


async def test_claude_open_real_manifest_refuses_without_signed_approval_and_with_other_body(client, monkeypatch):
    monkeypatch.setenv("LOCAL_AGENT_VSCODE_ENABLED", "true")
    path = "/host/local/vscode/claude.open"
    body = {"project_id": "a" * 24, "prompt_enc": "teste"}
    assert (await client.post(path, json=body, headers=_auth())).status_code == 403
    other = _signed("local.vscode.claude.open", path, {**body, "prompt_enc": "outro"})
    assert (await client.post(path, json=body, headers=other)).status_code == 403
