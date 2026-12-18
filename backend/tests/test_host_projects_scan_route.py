"""Rota `POST /host/projects/scan` do host agent e cliente `desktop_host.scan_projects` (R0, só o backend chama)."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.host_agent import app as agent_app
from app.services import desktop_host, repo_scan

TOKEN = "token-de-teste-scan"
URL = "/host/projects/scan"
HEADERS = {"X-Host-Agent-Token": TOKEN}
GIT_ENV = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.com",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.com",
}


def _make_repo(path: Path) -> Path:
    path.mkdir(parents=True)
    env = {**os.environ, **GIT_ENV}
    subprocess.run(["git", "-C", str(path), "init", "-b", "main"], check=True, capture_output=True, env=env)
    (path / "a.txt").write_text("x\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(path), "add", "a.txt"], check=True, capture_output=True, env=env)
    subprocess.run(["git", "-C", str(path), "commit", "-m", "base"], check=True, capture_output=True, env=env)
    return path


@pytest.fixture
def scan_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    base = tmp_path / "raiz"
    _make_repo(base / "alpha")
    _make_repo(base / "grupo" / "beta")
    _make_repo(base / "grupo" / "interno" / "gamma")
    monkeypatch.setenv("DESKTOP_HOST_AGENT_TOKEN", TOKEN)
    monkeypatch.setenv("DESKTOP_HOST_CONTROL_ENABLED", "true")
    monkeypatch.setenv("DESKTOP_ALLOWED_ROOTS", str(base))
    monkeypatch.setenv("PROJECT_SCAN_ROOTS", f"pessoal={base}")
    monkeypatch.delenv("PROJECT_SCAN_MAX_DEPTH", raising=False)
    monkeypatch.delenv("PROJECT_SCAN_MAX_REPOS", raising=False)
    monkeypatch.delenv("DESKTOP_HOST_AGENT_URL", raising=False)
    return base


@pytest_asyncio.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=agent_app), base_url="http://agent") as c:
        yield c


async def test_requires_the_static_token(client, scan_env):
    assert (await client.post(URL, json={})).status_code == 401
    assert (await client.post(URL, json={}, headers={"X-Host-Agent-Token": "errado"})).status_code == 401


async def test_refuses_when_agent_has_no_token(client, scan_env, monkeypatch):
    monkeypatch.setenv("DESKTOP_HOST_AGENT_TOKEN", "")
    assert (await client.post(URL, json={}, headers=HEADERS)).status_code == 503


async def test_refuses_when_host_control_is_disabled(client, scan_env, monkeypatch):
    monkeypatch.setenv("DESKTOP_HOST_CONTROL_ENABLED", "false")
    assert (await client.post(URL, json={}, headers=HEADERS)).status_code == 503


async def test_is_r0_without_signed_approval(client, scan_env, monkeypatch):
    monkeypatch.setenv("HOST_AGENT_APPROVAL_SECRET", "s" * 40)
    response = await client.post(URL, json={}, headers=HEADERS)
    assert response.status_code == 200


async def test_scan_uses_env_depth_by_default_and_body_overrides(client, scan_env):
    default = (await client.post(URL, json={}, headers=HEADERS)).json()
    assert default["max_depth"] == 2
    assert {repo["name"] for repo in default["repos"]} == {"alpha", "beta"}
    deeper = (await client.post(URL, json={"max_depth": 3}, headers=HEADERS)).json()
    assert {repo["name"] for repo in deeper["repos"]} == {"alpha", "beta", "gamma"}
    assert deeper["roots"][0]["label"] == "pessoal" and deeper["roots"][0]["ok"] is True


async def test_scan_respects_depth_env(client, scan_env, monkeypatch):
    monkeypatch.setenv("PROJECT_SCAN_MAX_DEPTH", "1")
    body = (await client.post(URL, json={}, headers=HEADERS)).json()
    assert {repo["name"] for repo in body["repos"]} == {"alpha"}


async def test_scan_answers_known_paths_beyond_depth(client, scan_env):
    gamma = scan_env / "grupo" / "interno" / "gamma"
    outside = scan_env.parent / "fora"
    outside.mkdir()
    body = (await client.post(URL, json={"known_paths": [str(gamma), str(outside)]}, headers=HEADERS)).json()
    present, absent = body["known"]
    assert present["present"] is True and present["is_repo"] is True
    assert absent == {"path": str(outside), "canonical": None, "present": False, "is_repo": False}


@pytest.mark.parametrize(
    "body",
    [
        {"max_depth": 0},
        {"max_depth": 5},
        {"max_depth": "dois"},
        {"known_paths": "um-caminho"},
        {"known_paths": [""]},
        {"known_paths": ["x" * 1001]},
        {"known_paths": ["/x"] * (desktop_host.PROJECT_SCAN_MAX_KNOWN_PATHS + 1)},
        {"roots": ["/etc"]},
        {"max_repos": 5},
    ],
)
async def test_validation_rejects_bad_bodies(client, scan_env, body):
    assert (await client.post(URL, json=body, headers=HEADERS)).status_code == 422


async def test_accepts_exactly_the_known_paths_ceiling(client, scan_env):
    body = {"known_paths": [f"/nao/existe/{index}" for index in range(desktop_host.PROJECT_SCAN_MAX_KNOWN_PATHS)]}
    response = await client.post(URL, json=body, headers=HEADERS)
    assert response.status_code == 200 and len(response.json()["known"]) == desktop_host.PROJECT_SCAN_MAX_KNOWN_PATHS


async def test_scan_does_not_log_paths(client, scan_env, caplog):
    with caplog.at_level("DEBUG"):
        await client.post(URL, json={"known_paths": [str(scan_env / "alpha")]}, headers=HEADERS)
    text = " ".join(record.getMessage() for record in caplog.records)
    assert str(scan_env) not in text and "alpha" not in text


async def test_route_is_not_shadowed_by_project_id_routes(client, scan_env):
    """`scan` não pode ser interpretado como `project_id` das rotas `/{id}/open-claude` e `/{id}/summary`."""
    assert (await client.get("/host/projects/scan/summary", headers=HEADERS)).status_code in {404, 422, 503}
    assert (await client.get(URL, headers=HEADERS)).status_code == 405


# --------------------------------------------------------------------------- cliente (backend -> host agent)


async def test_client_proxies_to_agent_and_omits_unset_depth(monkeypatch, scan_env):
    monkeypatch.setenv("DESKTOP_HOST_AGENT_URL", "http://host.docker.internal:8092")
    calls = []

    async def fake_via_agent(method, path, payload=None, **kwargs):
        calls.append((method, path, payload, kwargs))
        return {"status": "ok"}

    monkeypatch.setattr(desktop_host, "_via_agent", fake_via_agent)
    assert await desktop_host.scan_projects() == {"status": "ok"}
    assert await desktop_host.scan_projects(max_depth=9, known_paths=["/a", "/a", "/b"]) == {"status": "ok"}
    assert calls[0][:3] == ("POST", URL, {})
    assert calls[1][2] == {"max_depth": 4, "known_paths": ["/a", "/b"]}
    assert calls[0][3]["timeout"] > repo_scan.TIME_BUDGET_CEILING_SECONDS


async def test_client_requires_host_control(monkeypatch, scan_env):
    monkeypatch.setenv("DESKTOP_HOST_CONTROL_ENABLED", "false")
    with pytest.raises(desktop_host.DesktopHostUnavailable):
        await desktop_host.scan_projects()


async def test_client_rejects_too_many_known_paths(scan_env):
    too_many = [f"/p/{index}" for index in range(desktop_host.PROJECT_SCAN_MAX_KNOWN_PATHS + 1)]
    with pytest.raises(desktop_host.DesktopHostError):
        await desktop_host.scan_projects(known_paths=too_many)


async def test_client_local_mode_runs_the_scanner(scan_env):
    payload = await desktop_host.scan_projects(max_depth=1)
    assert [repo["name"] for repo in payload["repos"]] == ["alpha"]


async def test_client_maps_agent_unavailable(monkeypatch, scan_env):
    monkeypatch.setenv("DESKTOP_HOST_AGENT_URL", "http://localhost:9")
    with pytest.raises(desktop_host.DesktopHostUnavailable):
        await desktop_host.scan_projects()


def test_runner_allowlists_the_scan_variables():
    from app import host_agent_runner

    expected = {"PROJECT_SCAN_ROOTS", "PROJECT_SCAN_MAX_DEPTH", "PROJECT_SCAN_MAX_REPOS", "PROJECT_SCAN_EXTRA_IGNORE"}
    assert expected <= host_agent_runner._ALLOWED_KEYS
