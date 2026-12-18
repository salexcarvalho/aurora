"""`POST /api/projects/sync` e filtros de `GET /api/projects` (AC15): RBAC por papel, 401/403/409/503/200."""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.models import Project, User, UserRole
from app.services import auth, desktop_host, project_sync

URL = "/api/projects/sync"
ROOT = {"label": "pessoal", "name": "Pessoal", "ok": True, "truncated": False, "dirs_visited": 3, "repos": 1}
REPO = {
    "project_id": "a" * 24,
    "name": "novo",
    "path": "/disco/Pessoal/novo",
    "root": "pessoal",
    "depth": 1,
    "branch": "main",
    "last_commit_at": "2026-11-17T21:04:11-03:00",
    "remote": None,
    "is_worktree": False,
    "parent_path": None,
}


def _payload(**extra):
    return {"status": "ok", "truncated": False, "roots": [ROOT], "repos": [REPO], "known": [], **extra}


@pytest.fixture
def fake_host(monkeypatch):
    async def scan(**_kwargs):
        return _payload()

    monkeypatch.setattr(desktop_host, "scan_projects", scan)


async def _client_with_role(session_factory, role: str) -> AsyncClient:
    async with session_factory() as s:
        user = User(email=f"{role}@example.com", name=role, password_hash=auth.hash_password("strong-password"))
        s.add(user)
        await s.flush()
        s.add(UserRole(user_id=user.id, role_id=role))
        await s.commit()
        token = auth.create_access_token(user, await auth.user_permissions(s, user.id))
    return AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", headers={"Authorization": f"Bearer {token}"}
    )


async def test_owner_sincroniza_e_recebe_o_resumo(client, fake_host, session_factory):
    response = await client.post(URL)
    assert response.status_code == 200
    body = response.json()
    assert (body["status"], body["trigger"], body["novos"], body["total"]) == ("ok", "api", 1, 1)
    assert body["novos_nomes"] == ["novo"] and body["roots"]["pessoal"]["ok"] is True
    listed = (await client.get("/api/projects", params={"git": "false"})).json()
    assert [p["name"] for p in listed] == ["novo"]
    assert listed[0]["disk_status"] == "ativo" and listed[0]["discovered_source"] == "disco"
    assert listed[0]["status"] == "descoberto" and listed[0]["git_branch"] == "main"
    assert listed[0]["last_commit_at"] and listed[0]["last_seen_at"]


async def test_manager_tem_automations_e_pode(client, session_factory, fake_host):
    async with await _client_with_role(session_factory, "manager") as manager:
        assert (await manager.post(URL)).status_code == 200


@pytest.mark.parametrize("role", ["agent", "viewer"])
async def test_sem_automations_responde_403_e_nao_varre(client, session_factory, monkeypatch, role):
    called = []

    async def scan(**_kwargs):
        called.append(1)
        return _payload()

    monkeypatch.setattr(desktop_host, "scan_projects", scan)
    async with await _client_with_role(session_factory, role) as other:
        assert (await other.get("/api/projects", params={"git": "false"})).status_code == 200  # tem projects.*
        assert (await other.post(URL)).status_code == 403
    assert called == []


async def test_sem_token_responde_401(client):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as anonymous:
        assert (await anonymous.post(URL)).status_code == 401


async def test_host_fora_responde_503_e_nada_muda(client, monkeypatch, session_factory):
    async def down(**_kwargs):
        raise desktop_host.DesktopHostUnavailable("fora")

    monkeypatch.setattr(desktop_host, "scan_projects", down)
    response = await client.post(URL)
    assert response.status_code == 503
    assert (await client.get("/api/projects", params={"git": "false"})).json() == []


async def test_sync_em_andamento_responde_409(client, fake_host):
    async with project_sync._LOCK:
        response = await client.post(URL)
    assert response.status_code == 409
    assert (await client.post(URL)).status_code == 200


async def test_listagem_filtra_por_status_e_disk_status(client, session_factory):
    async with session_factory() as s:
        s.add_all(
            [
                Project(id="a", name="A", status="active"),
                Project(id="b", name="B", status="descoberto", disk_status="ativo"),
                Project(id="c", name="C", status="descoberto", disk_status="nao_encontrado"),
            ]
        )
        await s.commit()
    async def listing(**params):
        return sorted(p["name"] for p in (await client.get("/api/projects", params={"git": "false", **params})).json())

    assert await listing() == ["A", "B", "C"]
    assert await listing(status="descoberto") == ["B", "C"]
    assert await listing(disk_status="nao_encontrado") == ["C"]
    assert await listing(status="descoberto", disk_status="ativo") == ["B"]
    assert (await client.get("/api/projects", params={"disk_status": "qualquer"})).status_code == 422


async def test_status_git_so_no_recorte_com_teto_e_sem_ausentes(client, session_factory, monkeypatch):
    from app.routers import projects as router
    from app.services import project_git

    monkeypatch.setattr(router, "GIT_STATUS_LIMIT", 2)
    probed: list[str] = []

    async def fake(paths):
        probed.extend(paths)
        return {path: ({"branch": "main"}, None) for path in paths}

    monkeypatch.setattr(project_git, "collect_git_status", fake)
    async with session_factory() as s:
        s.add_all(
            [
                Project(id="a", name="A", status="active", path="/p/a"),
                Project(id="b", name="B", status="descoberto", path="/p/b", disk_status="ativo"),
                Project(id="c", name="C", status="active", path="/p/c"),
                Project(id="d", name="D", status="active", path="/p/d", disk_status="nao_encontrado"),
            ]
        )
        await s.commit()
    body = {p["name"]: p for p in (await client.get("/api/projects")).json()}
    assert sorted(probed) == ["/p/a", "/p/c"]  # curados primeiro, teto 2, ausente fora
    assert body["A"]["git"] == {"branch": "main"} and body["B"]["git"] is None and body["D"]["git"] is None
