"""Testes do host agent (sidecar WSL) e do modo proxy do desktop_host."""

from __future__ import annotations

import httpx
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.host_agent import app as agent_app
from app.services import approval_token, desktop_host

TOKEN = "test-token-123"
SECRET = "approval-secret-" + "x" * 32


@pytest.fixture(autouse=True)
def approval_secret(monkeypatch):
    monkeypatch.setenv("HOST_AGENT_APPROVAL_SECRET", SECRET)
    approval_token.reset_replay_cache()


def _signed(action: str, path: str, body: dict | None = None) -> dict:
    """Headers de uma chamada de risco: token estático + aprovação assinada."""
    approval = approval_token.issue(action, desktop_host.approval_payload(path, body))
    return {"X-Host-Agent-Token": TOKEN, approval_token.APPROVAL_HEADER: approval}


@pytest_asyncio.fixture
async def agent_client(monkeypatch):
    monkeypatch.setenv("DESKTOP_HOST_AGENT_TOKEN", TOKEN)
    transport = ASGITransport(app=agent_app)
    async with AsyncClient(transport=transport, base_url="http://agent") as c:
        yield c


# ---------------------------------------------------------------------------
# host agent — auth e endpoints
# ---------------------------------------------------------------------------


async def test_health_open(agent_client):
    r = await agent_client.get("/host/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert "host_control_enabled" in body


async def test_agent_requires_token(agent_client):
    r = await agent_client.post("/host/open-app", json={"name_or_path": "chrome"})
    assert r.status_code == 401


async def test_agent_wrong_token(agent_client):
    r = await agent_client.post(
        "/host/open-app",
        json={"name_or_path": "chrome"},
        headers={"X-Host-Agent-Token": "errado"},
    )
    assert r.status_code == 401


async def test_agent_no_token_configured_503(monkeypatch):
    monkeypatch.delenv("DESKTOP_HOST_AGENT_TOKEN", raising=False)
    transport = ASGITransport(app=agent_app)
    async with AsyncClient(transport=transport, base_url="http://agent") as c:
        r = await c.post(
            "/host/open-app",
            json={"name_or_path": "chrome"},
            headers={"X-Host-Agent-Token": "qualquer"},
        )
    assert r.status_code == 503


async def test_agent_open_app_success(agent_client, monkeypatch):
    async def fake_open(name, **_kwargs):
        return {"status": "ok", "pid": 99, "app_name": name, "launch_method": "powershell"}

    monkeypatch.setattr(desktop_host, "open_application", fake_open)
    body = {"name_or_path": "chrome"}
    r = await agent_client.post("/host/open-app", json=body, headers=_signed("open-app", "/host/open-app", body))
    assert r.status_code == 200
    assert r.json()["pid"] == 99


async def test_agent_open_app_unavailable_503(agent_client, monkeypatch):
    async def fake_open(name, **_kwargs):
        raise desktop_host.DesktopHostUnavailable("gate off")

    monkeypatch.setattr(desktop_host, "open_application", fake_open)
    body = {"name_or_path": "chrome"}
    r = await agent_client.post("/host/open-app", json=body, headers=_signed("open-app", "/host/open-app", body))
    assert r.status_code == 503


async def test_agent_launch_agent_success(agent_client, monkeypatch):
    async def fake_launch(*, prompt, cwd, agent, model):
        return {"status": "ok", "agent": agent, "pid": 42, "cwd": cwd}

    monkeypatch.setattr(desktop_host, "launch_agent_terminal", fake_launch)
    body = {"prompt": "do it", "cwd": "/home/proj", "agent": "claude"}
    r = await agent_client.post(
        "/host/launch-agent", json=body, headers=_signed("launch-agent", "/host/launch-agent", body)
    )
    assert r.status_code == 200
    assert r.json()["pid"] == 42
    assert r.json()["cwd"] == "/home/proj"


async def test_agent_launch_agent_requires_token(agent_client):
    r = await agent_client.post(
        "/host/launch-agent",
        json={"prompt": "x", "cwd": "/home/proj"},
    )
    assert r.status_code == 401


async def test_agent_launch_agent_invalid_422(agent_client, monkeypatch):
    async def fake_launch(*, prompt, cwd, agent, model):
        raise desktop_host.DesktopHostError("Caminho do projeto (cwd) é obrigatório.")

    monkeypatch.setattr(desktop_host, "launch_agent_terminal", fake_launch)
    body = {"prompt": "x", "cwd": "", "agent": "claude"}
    r = await agent_client.post(
        "/host/launch-agent", json=body, headers=_signed("launch-agent", "/host/launch-agent", body)
    )
    assert r.status_code == 422


async def test_agent_open_app_error_422(agent_client, monkeypatch):
    async def fake_open(name, **_kwargs):
        raise desktop_host.DesktopHostError("não encontrei")

    monkeypatch.setattr(desktop_host, "open_application", fake_open)
    body = {"name_or_path": "x"}
    r = await agent_client.post("/host/open-app", json=body, headers=_signed("open-app", "/host/open-app", body))
    assert r.status_code == 422
    assert "não encontrei" in r.json()["detail"]


async def test_agent_screenshot_and_read_text(agent_client, monkeypatch):
    async def fake_shot(region=None):
        return {"status": "ok", "screenshot_base64": "QQ==", "extracted_text": "t", "timestamp": "ts"}

    async def fake_read():
        return {"status": "ok", "extracted_text": "leve", "timestamp": "ts"}

    monkeypatch.setattr(desktop_host, "take_screenshot_and_read", fake_shot)
    monkeypatch.setattr(desktop_host, "read_screen_text", fake_read)

    body = {"region": None}
    r = await agent_client.post(
        "/host/screenshot", json=body, headers=_signed("screen-capture", "/host/screenshot", body)
    )
    assert r.status_code == 200
    assert r.json()["extracted_text"] == "t"

    r = await agent_client.get("/host/read-text", headers=_signed("screen-capture", "/host/read-text"))
    assert r.status_code == 200
    assert r.json()["extracted_text"] == "leve"


# ---------------------------------------------------------------------------
# desktop_host — modo proxy
# ---------------------------------------------------------------------------


def _proxy_env(monkeypatch, url="http://agent:8092"):
    monkeypatch.setenv("DESKTOP_HOST_CONTROL_ENABLED", "true")
    monkeypatch.setenv("DESKTOP_HOST_AGENT_URL", url)
    monkeypatch.setenv("DESKTOP_HOST_AGENT_TOKEN", TOKEN)


class _FakeResponse:
    def __init__(self, status_code: int, payload: dict):
        self.status_code = status_code
        self._payload = payload
        self.text = str(payload)

    def json(self):
        return self._payload


class _FakeAsyncClient:
    """Substitui httpx.AsyncClient capturando a requisição do proxy."""

    captured: dict = {}
    response: _FakeResponse | None = None
    raise_error: Exception | None = None

    def __init__(self, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def request(self, method, url, json=None, headers=None):
        if _FakeAsyncClient.raise_error:
            raise _FakeAsyncClient.raise_error
        _FakeAsyncClient.captured = {
            "method": method,
            "url": url,
            "json": json,
            "headers": headers,
        }
        return _FakeAsyncClient.response


@pytest.fixture
def fake_httpx(monkeypatch):
    _FakeAsyncClient.captured = {}
    _FakeAsyncClient.response = None
    _FakeAsyncClient.raise_error = None
    monkeypatch.setattr(httpx, "AsyncClient", _FakeAsyncClient)
    return _FakeAsyncClient


async def test_proxy_open_application(monkeypatch, fake_httpx):
    _proxy_env(monkeypatch)
    fake_httpx.response = _FakeResponse(
        200, {"status": "ok", "pid": 5, "app_name": "chrome", "launch_method": "powershell"}
    )
    with approval_token.user_confirmed("t"):
        result = await desktop_host.open_application("chrome")
    assert result["pid"] == 5
    assert fake_httpx.captured["url"] == "http://agent:8092/host/open-app"
    assert fake_httpx.captured["json"] == {
        "name_or_path": "chrome",
        "cwd": None,
        "prefer_wsl": False,
    }
    assert fake_httpx.captured["headers"]["X-Host-Agent-Token"] == TOKEN
    approval = fake_httpx.captured["headers"][approval_token.APPROVAL_HEADER]
    approval_token.verify(
        approval, "open-app", desktop_host.approval_payload("/host/open-app", fake_httpx.captured["json"])
    )


async def test_agent_capabilities_requires_token(agent_client):
    response = await agent_client.get("/host/capabilities")
    assert response.status_code == 401


async def test_agent_capabilities_success(agent_client, monkeypatch):
    async def fake_capabilities():
        return {"status": "ok", "is_wsl": True, "cloud_code_installed": False}

    monkeypatch.setattr(desktop_host, "host_capabilities", fake_capabilities)
    response = await agent_client.get("/host/capabilities", headers={"X-Host-Agent-Token": TOKEN})
    assert response.status_code == 200
    assert response.json()["is_wsl"] is True


async def test_proxy_screenshot(monkeypatch, fake_httpx):
    _proxy_env(monkeypatch)
    fake_httpx.response = _FakeResponse(
        200, {"status": "ok", "screenshot_base64": "QQ==", "extracted_text": "t", "timestamp": "ts"}
    )
    with approval_token.user_confirmed("t"):
        result = await desktop_host.take_screenshot_and_read({"left": 0, "top": 0, "width": 5, "height": 5})
    assert result["extracted_text"] == "t"
    assert fake_httpx.captured["url"].endswith("/host/screenshot")


async def test_proxy_read_text(monkeypatch, fake_httpx):
    _proxy_env(monkeypatch)
    fake_httpx.response = _FakeResponse(200, {"status": "ok", "extracted_text": "x", "timestamp": "ts"})
    with approval_token.user_confirmed("t"):
        result = await desktop_host.read_screen_text()
    assert result["extracted_text"] == "x"
    assert fake_httpx.captured["method"] == "GET"


async def test_proxy_agent_down_unavailable(monkeypatch, fake_httpx):
    _proxy_env(monkeypatch)
    fake_httpx.raise_error = httpx.ConnectError("connection refused")
    with pytest.raises(desktop_host.DesktopHostUnavailable, match="inacessível"), approval_token.user_confirmed("t"):
        await desktop_host.open_application("chrome")


async def test_proxy_agent_401_unavailable(monkeypatch, fake_httpx):
    _proxy_env(monkeypatch)
    fake_httpx.response = _FakeResponse(401, {"detail": "Token do host agent inválido."})
    with pytest.raises(desktop_host.DesktopHostUnavailable, match="Token"), approval_token.user_confirmed("t"):
        await desktop_host.read_screen_text()


async def test_proxy_agent_422_error(monkeypatch, fake_httpx):
    _proxy_env(monkeypatch)
    fake_httpx.response = _FakeResponse(422, {"detail": "Não encontrei a aplicação 'x'."})
    with pytest.raises(desktop_host.DesktopHostError, match="Não encontrei"), approval_token.user_confirmed("t"):
        await desktop_host.open_application("x")


async def test_proxy_gate_still_applies(monkeypatch, fake_httpx):
    monkeypatch.delenv("DESKTOP_HOST_CONTROL_ENABLED", raising=False)
    monkeypatch.setenv("DESKTOP_HOST_AGENT_URL", "http://agent:8092")
    with pytest.raises(desktop_host.DesktopHostUnavailable):
        await desktop_host.open_application("chrome")
    assert fake_httpx.captured == {}  # nem chegou a chamar o agent


async def test_no_agent_url_runs_local(monkeypatch):
    monkeypatch.setenv("DESKTOP_HOST_CONTROL_ENABLED", "true")
    monkeypatch.delenv("DESKTOP_HOST_AGENT_URL", raising=False)
    monkeypatch.setattr(desktop_host.shutil, "which", lambda name: "/usr/bin/fake")
    monkeypatch.setattr(desktop_host, "_spawn_linux", lambda resolved: 11)
    result = await desktop_host.open_application("fake")
    assert result["launch_method"] == "which"


# ---------------------------------------------------------------------------
# /host/projects/git-status — leitura, só token estático
# ---------------------------------------------------------------------------


@pytest.fixture
def git_roots(monkeypatch, tmp_path):
    from app.services import project_catalog

    inside = tmp_path / "repo"
    inside.mkdir()
    outside = tmp_path.parent / f"{tmp_path.name}-fora"
    outside.mkdir()
    monkeypatch.setenv("DESKTOP_ALLOWED_ROOTS", str(tmp_path))
    monkeypatch.setenv("DESKTOP_HOST_CONTROL_ENABLED", "true")
    calls = []

    def fake_git_status(path):
        calls.append(path)
        return {
            "branch": "main",
            "last_commit": {"sha": "abc", "subject": "s", "date": "d"},
            "ahead": 0,
            "behind": 0,
            "worktrees": [],
        }

    monkeypatch.setattr(project_catalog, "git_status", fake_git_status, raising=False)
    return inside, outside, calls


async def test_git_status_requires_static_token_only(agent_client, git_roots):
    inside, _outside, calls = git_roots
    body = {"paths": [str(inside)]}
    assert (await agent_client.post("/host/projects/git-status", json=body)).status_code == 401
    r = await agent_client.post("/host/projects/git-status", json=body, headers={"X-Host-Agent-Token": TOKEN})
    assert r.status_code == 200
    assert r.json()["items"][str(inside)]["branch"] == "main"
    assert calls == [inside.resolve()]


async def test_git_status_validates_each_path(agent_client, git_roots):
    inside, outside, _calls = git_roots
    body = {"paths": [str(inside), str(outside), str(inside / "nao-existe")]}
    r = await agent_client.post("/host/projects/git-status", json=body, headers={"X-Host-Agent-Token": TOKEN})
    items = r.json()["items"]
    assert items[str(inside)]["branch"] == "main"
    assert items[str(outside)] == {"error": "path indisponível"}
    assert items[str(inside / "nao-existe")] == {"error": "path indisponível"}


async def test_git_status_error_has_no_existence_oracle(agent_client, git_roots):
    inside, outside, calls = git_roots
    a_file = inside / "arquivo.txt"
    a_file.write_text("x")
    link = inside / "link-fora"
    link.symlink_to(outside)
    paths = [
        str(outside),  # existe, fora das raízes
        str(outside.parent / "inexistente-fora"),  # não existe, fora das raízes
        str(inside / "nao-existe"),  # não existe, dentro das raízes
        str(a_file),  # não-diretório dentro das raízes
        str(link),  # symlink dentro das raízes apontando para fora
        str(inside / ".." / ".." / "etc"),  # escapa por ..
    ]
    r = await agent_client.post(
        "/host/projects/git-status", json={"paths": paths}, headers={"X-Host-Agent-Token": TOKEN}
    )
    items = r.json()["items"]
    assert [items[p] for p in paths] == [{"error": "path indisponível"}] * len(paths)
    assert calls == []


async def test_git_status_item_failure_is_isolated(agent_client, git_roots, monkeypatch):
    from app.services import project_catalog

    inside, _outside, _calls = git_roots

    def boom(path):
        raise OSError("git quebrou")

    monkeypatch.setattr(project_catalog, "git_status", boom, raising=False)
    r = await agent_client.post(
        "/host/projects/git-status", json={"paths": [str(inside)]}, headers={"X-Host-Agent-Token": TOKEN}
    )
    assert r.status_code == 200
    assert "OSError" in r.json()["items"][str(inside)]["error"]


async def test_git_status_limits_paths(agent_client, git_roots):
    headers = {"X-Host-Agent-Token": TOKEN}
    ok = await agent_client.post("/host/projects/git-status", json={"paths": ["/x"] * 200}, headers=headers)
    assert ok.status_code == 200
    too_many = await agent_client.post("/host/projects/git-status", json={"paths": ["/x"] * 201}, headers=headers)
    assert too_many.status_code == 422
    empty = await agent_client.post("/host/projects/git-status", json={"paths": []}, headers=headers)
    assert empty.status_code == 422


async def test_git_status_proxy_from_backend(monkeypatch, fake_httpx):
    _proxy_env(monkeypatch)
    fake_httpx.response = _FakeResponse(200, {"items": {"/p": {"branch": "main"}}})
    result = await desktop_host.projects_git_status(["/p"])
    assert result["items"]["/p"]["branch"] == "main"
    assert fake_httpx.captured["url"].endswith("/host/projects/git-status")
    assert approval_token.APPROVAL_HEADER not in fake_httpx.captured["headers"]
