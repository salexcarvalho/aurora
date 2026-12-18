"""Aprovação assinada: token HMAC, rotas de risco do host agent e escopo de confirmação."""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from app.host_agent import app as agent_app
from app.services import approval_token, desktop_host, operational_tools

SECRET = "approval-secret-" + "z" * 32
STATIC = "static-token-" + "t" * 32
PAYLOAD = {"path": "/host/run-agent", "body": {"prompt": "x", "cwd": "/p", "timeout": 900.0}}


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("HOST_AGENT_APPROVAL_SECRET", SECRET)
    monkeypatch.setenv("DESKTOP_HOST_AGENT_TOKEN", STATIC)
    approval_token.reset_replay_cache()


def test_valid_token_verifies():
    token = approval_token.issue("run-agent", PAYLOAD)
    approval_token.verify(token, "run-agent", PAYLOAD)


def test_token_is_compact_base64url():
    token = approval_token.issue("run-agent", PAYLOAD)
    body, _, signature = token.partition(".")
    assert body and signature
    assert not set(token) - set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_.")


def test_payload_hash_ignores_key_order():
    assert approval_token.payload_hash({"a": 1, "b": 2}) == approval_token.payload_hash({"b": 2, "a": 1})


def test_expired_token_is_rejected():
    token = approval_token.issue("run-agent", PAYLOAD, now=1_000.0)
    with pytest.raises(approval_token.ApprovalError) as err:
        approval_token.verify(token, "run-agent", PAYLOAD, now=1_000.0 + approval_token.DEFAULT_TTL_SECONDS + 1)
    assert err.value.code == "expired"


def test_token_valid_just_before_expiry():
    token = approval_token.issue("run-agent", PAYLOAD, now=1_000.0)
    approval_token.verify(token, "run-agent", PAYLOAD, now=1_000.0 + approval_token.DEFAULT_TTL_SECONDS - 1)


def test_wrong_action_is_rejected():
    token = approval_token.issue("open-app", PAYLOAD)
    with pytest.raises(approval_token.ApprovalError) as err:
        approval_token.verify(token, "run-agent", PAYLOAD)
    assert err.value.code == "wrong_action"


def test_tampered_payload_is_rejected():
    token = approval_token.issue("run-agent", PAYLOAD)
    tampered = {**PAYLOAD, "body": {**PAYLOAD["body"], "prompt": "rm -rf /"}}
    with pytest.raises(approval_token.ApprovalError) as err:
        approval_token.verify(token, "run-agent", tampered)
    assert err.value.code == "wrong_payload"


def test_wrong_payload_does_not_burn_the_nonce():
    token = approval_token.issue("run-agent", PAYLOAD)
    with pytest.raises(approval_token.ApprovalError):
        approval_token.verify(token, "run-agent", {"path": "/outro", "body": None})
    approval_token.verify(token, "run-agent", PAYLOAD)


def test_replay_is_rejected():
    token = approval_token.issue("run-agent", PAYLOAD)
    approval_token.verify(token, "run-agent", PAYLOAD)
    with pytest.raises(approval_token.ApprovalError) as err:
        approval_token.verify(token, "run-agent", PAYLOAD)
    assert err.value.code == "replayed"


def test_tampered_signature_and_body_are_rejected():
    token = approval_token.issue("run-agent", PAYLOAD)
    body, _, signature = token.partition(".")
    for forged in (f"{body}.{signature[:-2]}AA", f"{body[:-2]}AA.{signature}", "lixo", "", "a.b"):
        with pytest.raises(approval_token.ApprovalError):
            approval_token.verify(forged, "run-agent", PAYLOAD)
    with pytest.raises(approval_token.ApprovalError):
        approval_token.verify(None, "run-agent", PAYLOAD)


def test_token_signed_with_other_secret_is_rejected(monkeypatch):
    token = approval_token.issue("run-agent", PAYLOAD)
    monkeypatch.setenv("HOST_AGENT_APPROVAL_SECRET", "outro-segredo-" + "q" * 32)
    with pytest.raises(approval_token.ApprovalError) as err:
        approval_token.verify(token, "run-agent", PAYLOAD)
    assert err.value.code == "bad_signature"


def test_without_secret_fails_closed(monkeypatch):
    token = approval_token.issue("run-agent", PAYLOAD)
    monkeypatch.delenv("HOST_AGENT_APPROVAL_SECRET")
    with pytest.raises(approval_token.ApprovalNotConfigured):
        approval_token.issue("run-agent", PAYLOAD)
    with pytest.raises(approval_token.ApprovalNotConfigured):
        approval_token.verify(token, "run-agent", PAYLOAD)


def test_short_secret_or_same_as_static_token_is_not_configured(monkeypatch):
    monkeypatch.setenv("HOST_AGENT_APPROVAL_SECRET", "curto")
    with pytest.raises(approval_token.ApprovalNotConfigured):
        approval_token.issue("run-agent", PAYLOAD)
    monkeypatch.setenv("HOST_AGENT_APPROVAL_SECRET", STATIC)
    with pytest.raises(approval_token.ApprovalNotConfigured, match="diferente"):
        approval_token.issue("run-agent", PAYLOAD)


def test_replay_cache_is_pruned(monkeypatch):
    token = approval_token.issue("run-agent", PAYLOAD, now=1_000.0)
    approval_token.verify(token, "run-agent", PAYLOAD, now=1_001.0)
    assert len(approval_token._used_nonces) == 1
    other = approval_token.issue("run-agent", PAYLOAD, now=5_000.0)
    approval_token.verify(other, "run-agent", PAYLOAD, now=5_001.0)
    assert len(approval_token._used_nonces) == 1


# ---------------------------------------------------------------------------
# Rotas de risco do host agent
# ---------------------------------------------------------------------------


@pytest.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=agent_app), base_url="http://agent") as c:
        yield c


async def _fake_run(**_kwargs):
    return {"status": "ok", "text": "feito"}


def _headers(action, path, body=None, *, approve=True):
    headers = {"X-Host-Agent-Token": STATIC}
    if approve:
        headers[approval_token.APPROVAL_HEADER] = approval_token.issue(
            action, desktop_host.approval_payload(path, body)
        )
    return headers


RUN_BODY = {"prompt": "x", "cwd": "/p", "agent": "claude", "timeout": 900.0}


async def test_static_token_alone_cannot_run_agent(client, monkeypatch):
    monkeypatch.setattr(desktop_host, "run_agent_headless", _fake_run)
    r = await client.post(
        "/host/run-agent", json=RUN_BODY, headers=_headers("run-agent", "/host/run-agent", approve=False)
    )
    assert r.status_code == 403


async def test_signed_approval_runs_agent(client, monkeypatch):
    monkeypatch.setattr(desktop_host, "run_agent_headless", _fake_run)
    r = await client.post("/host/run-agent", json=RUN_BODY, headers=_headers("run-agent", "/host/run-agent", RUN_BODY))
    assert r.status_code == 200
    assert r.json()["text"] == "feito"


async def test_replayed_approval_is_403(client, monkeypatch):
    monkeypatch.setattr(desktop_host, "run_agent_headless", _fake_run)
    headers = _headers("run-agent", "/host/run-agent", RUN_BODY)
    assert (await client.post("/host/run-agent", json=RUN_BODY, headers=headers)).status_code == 200
    assert (await client.post("/host/run-agent", json=RUN_BODY, headers=headers)).status_code == 403


async def test_approval_for_other_body_is_403(client, monkeypatch):
    monkeypatch.setattr(desktop_host, "run_agent_headless", _fake_run)
    headers = _headers("run-agent", "/host/run-agent", RUN_BODY)
    forged = {**RUN_BODY, "prompt": "apague tudo"}
    assert (await client.post("/host/run-agent", json=forged, headers=headers)).status_code == 403


async def test_approval_for_other_action_or_path_is_403(client, monkeypatch):
    monkeypatch.setattr(desktop_host, "run_agent_headless", _fake_run)
    wrong_action = _headers("open-app", "/host/run-agent", RUN_BODY)
    assert (await client.post("/host/run-agent", json=RUN_BODY, headers=wrong_action)).status_code == 403
    wrong_path = _headers("run-agent", "/host/launch-agent", RUN_BODY)
    assert (await client.post("/host/run-agent", json=RUN_BODY, headers=wrong_path)).status_code == 403


async def test_no_secret_means_403_on_risky_routes(client, monkeypatch):
    monkeypatch.setattr(desktop_host, "run_agent_headless", _fake_run)
    headers = _headers("run-agent", "/host/run-agent", RUN_BODY)
    monkeypatch.delenv("HOST_AGENT_APPROVAL_SECRET")
    r = await client.post("/host/run-agent", json=RUN_BODY, headers=headers)
    assert r.status_code == 403
    assert "HOST_AGENT_APPROVAL_SECRET" in r.json()["detail"]


async def test_wrong_static_token_is_401_before_approval(client):
    headers = _headers("run-agent", "/host/run-agent", RUN_BODY)
    headers["X-Host-Agent-Token"] = "errado"
    assert (await client.post("/host/run-agent", json=RUN_BODY, headers=headers)).status_code == 401


async def test_project_routes_without_body_are_covered(client, monkeypatch):
    async def fake_open(project_id):
        return {"status": "ok", "project_id": project_id}

    monkeypatch.setattr(desktop_host, "open_project_in_claude", fake_open)
    path = "/host/projects/abc123/open-claude"
    assert (await client.post(path, headers=_headers("open-claude", path, approve=False))).status_code == 403
    r = await client.post(path, headers=_headers("open-claude", path))
    assert r.status_code == 200


async def test_read_only_routes_need_only_static_token(client, monkeypatch):
    async def fake_projects():
        return {"status": "ok", "projects": []}

    monkeypatch.setattr(desktop_host, "list_local_projects", fake_projects)
    r = await client.get("/host/projects", headers={"X-Host-Agent-Token": STATIC})
    assert r.status_code == 200


# ---------------------------------------------------------------------------
# Lado backend: aprovação só dentro do escopo de confirmação
# ---------------------------------------------------------------------------


def test_backend_refuses_to_sign_without_user_confirmation():
    with pytest.raises(desktop_host.DesktopHostError, match="sem confirmação"):
        desktop_host._approval_headers("run-agent", "/host/run-agent", {"a": 1})


def test_backend_without_secret_is_unavailable(monkeypatch):
    monkeypatch.delenv("HOST_AGENT_APPROVAL_SECRET")
    with approval_token.user_confirmed("t"), pytest.raises(desktop_host.DesktopHostUnavailable, match="bloqueadas"):
        desktop_host._approval_headers("run-agent", "/host/run-agent", {"a": 1})


def test_user_confirmed_scope_is_restored():
    assert not approval_token.is_user_confirmed()
    with approval_token.user_confirmed("t"):
        assert approval_token.is_user_confirmed()
    assert not approval_token.is_user_confirmed()


async def test_operational_tools_opens_confirmation_scope(monkeypatch):
    seen = {}

    async def fake_list():
        seen["confirmed"] = approval_token.is_user_confirmed()
        return {"status": "ok", "projects": []}

    monkeypatch.setattr(desktop_host, "list_local_projects", fake_list)
    result = await operational_tools.execute("desktop.list_projects", {}, confirmed=True)
    assert result["ok"] is True
    assert seen["confirmed"] is True


async def test_operational_tools_blocked_without_confirmation_never_enters_scope(monkeypatch):
    async def boom(*_a, **_k):
        raise AssertionError("não deveria executar")

    monkeypatch.setattr(desktop_host, "run_agent_headless_in_project", boom)
    result = await operational_tools.execute("code.run_headless", {"project_id": "x", "prompt": "p"}, confirmed=False)
    assert result["status"] == "requires_confirmation"
    assert not approval_token.is_user_confirmed()
