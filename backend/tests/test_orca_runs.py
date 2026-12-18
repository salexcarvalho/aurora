"""V3: execução de planos aprovados via Orca (despacho na aprovação, worker e endpoints)."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.models import OrcaRun, Project, User, UserRole
from app.services import approval_token, aurora_alerts, desktop_host, orca_runs
from app.services import auth as auth_service

ORCH = "/api/aurora/orchestrator"
RUNS = "/api/aurora/runs"
QA_TEXT = "Planejar testes de regressão e cobertura com cenário e2e"
CORP_TEXT = "Revisar o pull request do projeto Corp EXAMPLE"
WORKTREE = "/home/dev/orca/workspaces/proj/aurora-x"
REPO = "/home/dev/proj"


def _dispatch_ok(**_kwargs):
    assert approval_token.is_user_confirmed()
    return {"ok": True, "worktree_path": WORKTREE, "branch": "aurora/x", "name": "n", "terminal_handle": "t1"}


@pytest.fixture
def host_dispatch(monkeypatch):
    mock = AsyncMock(side_effect=_dispatch_ok)
    monkeypatch.setattr(desktop_host, "orca_dispatch", mock, raising=False)
    return mock


@pytest.fixture
def host_status(monkeypatch):
    mock = AsyncMock(return_value={"state": "running"})
    monkeypatch.setattr(desktop_host, "orca_status", mock, raising=False)
    return mock


async def _add_project(session_factory, **overrides) -> None:
    data = {"id": "p-ok", "name": "Proj", "path": REPO, "default_branch": "main", "risk": "normal"}
    async with session_factory() as session:
        session.add(Project(**{**data, **overrides}))
        await session.commit()


async def _approve(client, text: str = QA_TEXT, project_id: str | None = "p-ok") -> dict:
    plan = (await client.post(f"{ORCH}/plans", json={"request_text": text, "project_id": project_id})).json()
    response = await client.post(f"{ORCH}/plans/{plan['id']}/decision", json={"decision": "approved"})
    assert response.status_code == 200
    return response.json()


def _alerts() -> list[dict]:
    path = aurora_alerts.alerts_file()
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


async def _make_run(session_factory, plan_id: str, state: str = "running", **extra) -> str:
    async with session_factory() as session:
        run = OrcaRun(
            plan_id=plan_id, project_id="p-ok", worktree_path=WORKTREE, branch="aurora/x", state=state, **extra
        )
        session.add(run)
        await session.commit()
        return run.id


async def _plan_id(client, session_factory) -> str:
    """Plano só criado (sem aprovação): o FK do run basta, e nada é despachado."""
    await _add_project(session_factory)
    plan = (await client.post(f"{ORCH}/plans", json={"request_text": QA_TEXT, "project_id": "p-ok"})).json()
    return plan["id"]


# ------------------------------------------------------------------ despacho na aprovação


async def test_approve_dispatches_and_records_run(client, session_factory, host_dispatch):
    await _add_project(session_factory)
    plan = await _approve(client)
    assert plan["status"] == "approved"
    assert plan["run_state"] == "dispatched"
    host_dispatch.assert_awaited_once()
    kwargs = host_dispatch.await_args.kwargs
    assert kwargs["repo_path"] == REPO
    assert kwargs["base_branch"] == "main"
    assert kwargs["branch"].startswith("aurora/") and kwargs["branch"].endswith(plan["id"][:8])
    assert kwargs["model"] == "sonnet"
    assert kwargs["effort"] == "medium"
    run = (await client.get(f"{RUNS}/{plan['run_id']}")).json()
    assert run["worktree_path"] == WORKTREE
    assert run["state"] == "dispatched"
    assert run["project_name"] == "Proj"
    assert run["plan_id"] == plan["id"]


async def test_plan_without_project_does_not_dispatch(client, host_dispatch):
    plan = await _approve(client, project_id=None)
    assert plan["status"] == "approved"
    assert plan["run_id"] is None
    host_dispatch.assert_not_awaited()


async def test_rejected_plan_does_not_dispatch(client, session_factory, host_dispatch):
    await _add_project(session_factory)
    plan = (await client.post(f"{ORCH}/plans", json={"request_text": QA_TEXT, "project_id": "p-ok"})).json()
    await client.post(f"{ORCH}/plans/{plan['id']}/decision", json={"decision": "rejected"})
    host_dispatch.assert_not_awaited()


@pytest.mark.parametrize("overrides", [{"path": None}, {"default_branch": None}])
async def test_incomplete_project_does_not_dispatch(client, session_factory, host_dispatch, overrides):
    await _add_project(session_factory, **overrides)
    plan = await _approve(client, text=CORP_TEXT)
    assert plan["status"] == "approved"
    assert plan["run_id"] is None
    host_dispatch.assert_not_awaited()


async def test_host_failure_records_error_without_breaking_approval(client, session_factory, monkeypatch):
    failing = AsyncMock(side_effect=desktop_host.DesktopHostUnavailable("host fora do ar"))
    monkeypatch.setattr(desktop_host, "orca_dispatch", failing, raising=False)
    await _add_project(session_factory)
    plan = await _approve(client)
    assert plan["status"] == "approved"
    assert plan["run_state"] == "error"
    run = (await client.get(f"{RUNS}/{plan['run_id']}")).json()
    assert run["state"] == "error"
    assert run["finished_at"] is not None
    assert run["last_snapshot"]["error"] == "host fora do ar"
    assert [alert["level"] for alert in _alerts()] == ["importante"]


async def test_dispatch_without_worktree_path_is_error(client, session_factory, monkeypatch):
    monkeypatch.setattr(desktop_host, "orca_dispatch", AsyncMock(return_value={"ok": True}), raising=False)
    await _add_project(session_factory)
    plan = await _approve(client)
    assert plan["run_state"] == "error"


async def test_prompt_has_required_blocks(client, session_factory, host_dispatch, tmp_path, monkeypatch):
    (tmp_path / "CLAUDE.md").write_text("regra-especial-do-repo", encoding="utf-8")
    await _add_project(session_factory, path=str(tmp_path), test_cmd="pytest -q", lint_cmd="ruff check .")
    await _approve(client)
    prompt = host_dispatch.await_args.kwargs["prompt"]
    for block in (
        "## Objetivo",
        QA_TEXT,
        "## Critérios de aceite",
        "## Arquivos proibidos",
        ".env",
        "## Validação obrigatória",
        "pytest -q",
        "ruff check .",
        "commits pequenos",
        "NÃO faça merge",
        "abra o PR",
        "## Regras do repositório",
        "regra-especial-do-repo",
    ):
        assert block in prompt, block


@pytest.mark.parametrize("group", ["corp", "Corp", "CORP", " Corp "])
def test_grupo_corp_e_restrito_sem_diferenciar_caixa(group):
    assert orca_runs.is_restricted_group(group)
    assert orca_runs.project_is_restricted(Project(name="P", risk="normal", project_group=group))


@pytest.mark.parametrize("group", [None, "", "pessoal"])
def test_outros_grupos_nao_sao_restritos(group):
    assert not orca_runs.is_restricted_group(group)


def test_slug_and_names():
    assert orca_runs.make_slug("Criar página de Configurações: já!") == "criar-pagina-de-configuracoes-ja"
    assert orca_runs.make_slug("???") == "tarefa"


# ------------------------------------------------------------------ worker


@pytest.mark.parametrize(
    ("host_state", "level", "expected_state"),
    [("idle_done", "info", "done"), ("asking", "importante", "asking"), ("error", "importante", "error")],
)
async def test_worker_transition_alerts_once(client, session_factory, host_status, host_state, level, expected_state):
    run_id = await _make_run(session_factory, await _plan_id(client, session_factory))
    host_status.return_value = {"state": host_state, "pr_url": "https://example.test/pr/1", "tail": ["x"], "ahead": 2}
    assert await orca_runs.dispatcher.tick() == 1
    if expected_state == "asking":
        assert await orca_runs.dispatcher.tick() == 1
    else:
        assert await orca_runs.dispatcher.tick() == 0  # terminal: sai da fila
    assert [alert["level"] for alert in _alerts()] == [level]
    run = (await client.get(f"{RUNS}/{run_id}")).json()
    assert run["state"] == expected_state
    assert run["pr_url"] == "https://example.test/pr/1"
    assert run["last_snapshot"]["tail"] == ["x"]
    assert (run["finished_at"] is not None) == (expected_state != "asking")


async def test_asking_again_after_running_alerts_again(client, session_factory, host_status):
    await _make_run(session_factory, await _plan_id(client, session_factory))
    for state in ("asking", "asking", "running", "asking"):
        host_status.return_value = {"state": state}
        await orca_runs.dispatcher.tick()
    assert [alert["level"] for alert in _alerts()] == ["importante", "importante"]


async def test_host_error_in_polling_keeps_state_and_silent(client, session_factory, host_status):
    run_id = await _make_run(session_factory, await _plan_id(client, session_factory), state="asking")
    host_status.side_effect = desktop_host.DesktopHostError("falhou")
    await orca_runs.dispatcher.tick()
    assert (await client.get(f"{RUNS}/{run_id}")).json()["state"] == "asking"
    assert _alerts() == []


async def test_unknown_host_state_keeps_current(client, session_factory, host_status):
    run_id = await _make_run(session_factory, await _plan_id(client, session_factory), state="dispatched")
    host_status.return_value = {"state": "unknown"}
    await orca_runs.dispatcher.tick()
    assert (await client.get(f"{RUNS}/{run_id}")).json()["state"] == "dispatched"
    assert _alerts() == []


# ------------------------------------------------------------------ endpoints


async def test_list_and_detail_endpoints(client, session_factory):
    plan_id = await _plan_id(client, session_factory)
    first = await _make_run(session_factory, plan_id, state="done")
    second = await _make_run(session_factory, plan_id, state="running")
    listing = (await client.get(RUNS)).json()["items"]
    assert [item["id"] for item in listing] == [second, first]
    assert set(listing[0]) == {
        "id", "plan_id", "project_id", "project_name", "worktree_path", "branch",
        "state", "last_snapshot", "pr_url", "created_at", "finished_at",
    }  # fmt: skip
    assert (await client.get(f"{RUNS}/{first}")).json()["state"] == "done"
    assert (await client.get(f"{RUNS}/inexistente")).status_code == 404


async def test_endpoints_respect_rbac(client, session_factory):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as anon:
        assert (await anon.get(RUNS)).status_code == 401
        assert (await anon.get(f"{RUNS}/x")).status_code == 401
    async with session_factory() as session:
        user = User(email="semrole@example.com", name="s", password_hash=auth_service.hash_password("strong-password"))
        session.add(user)
        await session.flush()
        token = auth_service.create_access_token(user, await auth_service.user_permissions(session, user.id))
        viewer = User(email="v@example.com", name="v", password_hash=auth_service.hash_password("strong-password"))
        session.add(viewer)
        await session.flush()
        session.add(UserRole(user_id=viewer.id, role_id="viewer"))
        await session.commit()
        viewer_token = auth_service.create_access_token(viewer, await auth_service.user_permissions(session, viewer.id))
    headers = {"Authorization": f"Bearer {token}"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test", headers=headers) as no_perm:
        assert (await no_perm.get(RUNS)).status_code == 403
    headers = {"Authorization": f"Bearer {viewer_token}"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test", headers=headers) as viewer_client:
        assert (await viewer_client.get(RUNS)).status_code == 200


async def test_runs_are_scoped_to_plan_requester(client, session_factory):
    run_id = await _make_run(session_factory, await _plan_id(client, session_factory))
    assert (await client.get(f"{RUNS}/{run_id}")).status_code == 200
    async with session_factory() as session:
        other = User(email="b@example.com", name="b", password_hash=auth_service.hash_password("strong-password"))
        session.add(other)
        await session.flush()
        session.add(UserRole(user_id=other.id, role_id="manager"))
        await session.commit()
        token = auth_service.create_access_token(other, await auth_service.user_permissions(session, other.id))
    headers = {"Authorization": f"Bearer {token}"}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test", headers=headers) as user_b:
        assert (await user_b.get(RUNS)).json() == {"items": []}
        assert (await user_b.get(f"{RUNS}/{run_id}")).status_code == 404
    assert [item["id"] for item in (await client.get(RUNS)).json()["items"]] == [run_id]
