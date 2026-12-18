"""Execução de tarefa da sessão orquestradora no Orca: portão de aprovação, política e vínculo do run.

Nenhum processo real: `desktop_host.orca_dispatch`/`orca_status` são sempre mockados.
"""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.config import get_settings
from app.main import app
from app.models import AuditLog, AuroraSessionEvent, OrcaRun, Project, User, UserRole
from app.services import approval_token, aurora_session_exec, desktop_host, orca_runs
from app.services import auth as auth_service

BASE = "/api/aurora/sessions"
SECRET = "s" * 40
HEADER = approval_token.APPROVAL_HEADER
REPO = "/home/dev/proj"
WORKTREE = "/home/dev/orca/workspaces/proj/aurora-session-x"
PR_URL = "https://github.com/acme/proj/pull/7"
SONNET = "claude-sonnet-5-5"
HAIKU = "claude-haiku-5-5"
OBJECTIVE = "Implementar endpoint X"
CRITERIA = ["testes passam", "diff pequeno"]


def _dispatch_ok(**_kwargs):
    assert approval_token.is_user_confirmed()
    return {"ok": True, "worktree_path": WORKTREE, "branch": "aurora/session-x", "name": "n"}


@pytest.fixture(autouse=True)
def _execution_enabled(monkeypatch):
    monkeypatch.setattr(get_settings(), "aurora_session_execution_enabled", True)
    monkeypatch.setenv(approval_token.SECRET_ENV, SECRET)
    approval_token.reset_replay_cache()
    yield
    approval_token.reset_replay_cache()


@pytest.fixture
def host_dispatch(monkeypatch):
    mock = AsyncMock(side_effect=_dispatch_ok)
    monkeypatch.setattr(desktop_host, "orca_dispatch", mock, raising=False)
    return mock


async def _add_project(session_factory, **overrides) -> None:
    data = {"id": "p-ok", "name": "Proj", "path": REPO, "default_branch": "main", "risk": "normal"}
    async with session_factory() as session:
        session.add(Project(**{**data, **overrides}))
        await session.commit()


async def _client_for(session_factory, role: str, email: str) -> AsyncClient:
    async with session_factory() as session:
        user = User(email=email, name=role, password_hash=auth_service.hash_password("strong-password"))
        session.add(user)
        await session.flush()
        session.add(UserRole(user_id=user.id, role_id=role))
        await session.commit()
        token = auth_service.create_access_token(user, await auth_service.user_permissions(session, user.id))
    return AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", headers={"Authorization": f"Bearer {token}"}
    )


async def _session_id(client, project_id: str | None = "p-ok") -> str:
    response = await client.post(BASE, json={"title": "Sessão exec", "project_id": project_id})
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def _task(client, sid: str, dispatch: bool = True, **overrides) -> str:
    body = {"objective": OBJECTIVE, "acceptance_criteria": CRITERIA, "limits": ["só app/x.py"], **overrides}
    response = await client.post(f"{BASE}/{sid}/tasks", json=body)
    assert response.status_code == 201, response.text
    task_id = response.json()["id"]
    if dispatch:
        assert (await client.post(f"{BASE}/tasks/{task_id}/dispatch")).status_code == 200
    return task_id


async def _ready_task(client, session_factory, **overrides) -> str:
    await _add_project(session_factory)
    return await _task(client, await _session_id(client), **overrides)


async def _approval(client, task_id: str) -> str:
    response = await client.post(f"{BASE}/tasks/{task_id}/execute-approval")
    assert response.status_code == 200, response.text
    assert response.json()["header"] == HEADER
    return response.json()["approval_token"]


async def _execute(client, task_id: str, token: str | None):
    headers = {HEADER: token} if token else {}
    return await client.post(f"{BASE}/tasks/{task_id}/execute", headers=headers)


async def _events(client, sid: str) -> list[dict]:
    return (await client.get(f"{BASE}/{sid}/events")).json()


async def _session_of(client, task_id: str) -> str:
    for item in (await client.get(BASE)).json():
        detail = (await client.get(f"{BASE}/{item['id']}")).json()
        if any(task["id"] == task_id for task in detail["tasks"]):
            return item["id"]
    raise AssertionError("sessão da tarefa não encontrada")


# --- bloqueios: nada é despachado ------------------------------------------------------------
async def test_flag_off_denies_and_never_dispatches(client, session_factory, host_dispatch, monkeypatch):
    task_id = await _ready_task(client, session_factory)
    monkeypatch.setattr(get_settings(), "aurora_session_execution_enabled", False)
    for path in ("execute-approval", "execute"):
        response = await client.post(f"{BASE}/tasks/{task_id}/{path}")
        assert response.status_code == 403
        assert response.json()["detail"]["code"] == "execution_disabled"
    host_dispatch.assert_not_awaited()


def test_flag_defaults_to_off():
    assert type(get_settings()).model_fields["aurora_session_execution_enabled"].default is False


async def test_without_approval_blocks(client, session_factory, host_dispatch):
    task_id = await _ready_task(client, session_factory)
    response = await _execute(client, task_id, None)
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "approval_required"
    host_dispatch.assert_not_awaited()
    sid = await _session_of(client, task_id)
    assert "task.execute_denied" in [event["type"] for event in await _events(client, sid)]
    assert (await client.get(f"{BASE}/{sid}")).json()["runs"] == []


async def test_garbage_approval_blocks(client, session_factory, host_dispatch):
    task_id = await _ready_task(client, session_factory)
    response = await _execute(client, task_id, "nao-e-um-token")
    assert response.status_code == 403
    host_dispatch.assert_not_awaited()


async def test_approval_for_other_task_is_rejected(client, session_factory, host_dispatch):
    await _add_project(session_factory)
    sid = await _session_id(client)
    first, second = await _task(client, sid), await _task(client, sid, objective="Outra coisa")
    token = await _approval(client, first)
    response = await _execute(client, second, token)
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "approval_wrong_payload"
    host_dispatch.assert_not_awaited()


async def test_missing_secret_fails_closed(client, session_factory, host_dispatch, monkeypatch):
    task_id = await _ready_task(client, session_factory)
    monkeypatch.delenv(approval_token.SECRET_ENV)
    assert (await client.post(f"{BASE}/tasks/{task_id}/execute-approval")).status_code == 503
    response = await _execute(client, task_id, "x.y")
    assert response.status_code == 503
    host_dispatch.assert_not_awaited()


@pytest.mark.parametrize("overrides", [{"risk": "restricted"}, {"project_group": "corp"}])
async def test_restricted_project_never_executes(client, session_factory, host_dispatch, overrides):
    await _add_project(session_factory, **overrides)
    task_id = await _task(client, await _session_id(client))
    approval = await client.post(f"{BASE}/tasks/{task_id}/execute-approval")
    assert approval.status_code == 403
    assert approval.json()["detail"]["code"] == "project_restricted"
    response = await _execute(client, task_id, "qualquer")
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "project_restricted"
    host_dispatch.assert_not_awaited()


async def test_session_without_catalog_project_conflicts(client, host_dispatch):
    task_id = await _task(client, await _session_id(client, project_id=None))
    response = await client.post(f"{BASE}/tasks/{task_id}/execute-approval")
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "project_not_executable"
    host_dispatch.assert_not_awaited()


async def test_task_must_be_dispatched_first(client, session_factory, host_dispatch):
    await _add_project(session_factory)
    task_id = await _task(client, await _session_id(client), dispatch=False)
    response = await client.post(f"{BASE}/tasks/{task_id}/execute-approval")
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "task_not_dispatched"
    host_dispatch.assert_not_awaited()


async def test_sensitive_task_blocked_until_human_decision(client, session_factory, host_dispatch):
    await _add_project(session_factory)
    task_id = await _task(client, await _session_id(client), dispatch=False, sensitive_actions=["open_pr"])
    blocked = await client.post(f"{BASE}/tasks/{task_id}/execute-approval")
    assert blocked.status_code == 409
    assert blocked.json()["detail"]["code"] == "task_not_approved"
    assert (await _execute(client, task_id, "x")).status_code == 409
    host_dispatch.assert_not_awaited()
    decision = await client.post(f"{BASE}/tasks/{task_id}/decision", json={"decision": "approved"})
    assert decision.status_code == 200
    assert (await client.post(f"{BASE}/tasks/{task_id}/dispatch")).status_code == 200
    response = await _execute(client, task_id, await _approval(client, task_id))
    assert response.status_code == 201
    prompt = host_dispatch.await_args.kwargs["prompt"]
    assert "open_pr" in prompt and "NÃO estão autorizadas" in prompt


async def test_cross_user_gets_404(client, session_factory, host_dispatch):
    task_id = await _ready_task(client, session_factory)
    token = await _approval(client, task_id)
    async with await _client_for(session_factory, "manager", "manager@example.com") as other:
        assert (await other.post(f"{BASE}/tasks/{task_id}/execute-approval")).status_code == 404
        assert (await _execute(other, task_id, token)).status_code == 404
    host_dispatch.assert_not_awaited()


async def test_viewer_cannot_execute(client, session_factory, host_dispatch):
    task_id = await _ready_task(client, session_factory)
    async with await _client_for(session_factory, "viewer", "viewer@example.com") as viewer:
        assert (await viewer.post(f"{BASE}/tasks/{task_id}/execute")).status_code == 403
    host_dispatch.assert_not_awaited()


# --- execução com aprovação -------------------------------------------------------------------
async def test_execute_with_approval_dispatches_packet_via_orca(client, session_factory, host_dispatch):
    task_id = await _ready_task(client, session_factory)
    sid = await _session_of(client, task_id)
    token = await _approval(client, task_id)
    response = await _execute(client, task_id, token)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["task"]["status"] == "in_progress"
    assert body["run"]["state"] == "dispatched"
    assert body["run"]["session_task_id"] == task_id
    assert body["run"]["worktree_path"] == WORKTREE

    host_dispatch.assert_awaited_once()
    kwargs = host_dispatch.await_args.kwargs
    assert kwargs["repo_path"] == REPO and kwargs["base_branch"] == "main"
    assert kwargs["model"] == SONNET
    assert kwargs["effort"] == get_settings().aurora_runs_effort
    assert kwargs["branch"].startswith("aurora/session-") and kwargs["branch"].endswith(task_id[:8])
    assert kwargs["name"].startswith("aurora-session-") and "/" not in kwargs["name"]
    prompt = kwargs["prompt"]
    for expected in (OBJECTIVE, "só app/x.py", *CRITERIA, "push, merge, deploy, delete", "Sem push"):
        assert expected in prompt
    assert kwargs["branch"] in prompt and SONNET in prompt

    types = [event["type"] for event in await _events(client, sid)]
    assert types.count("task.execute_approval_issued") == 1 and types.count("task.executed") == 1
    for event in await _events(client, sid):
        assert token not in str(event["payload"])
    resume = (await client.post(f"{BASE}/{sid}/resume")).json()
    assert [(run["id"], run["state"]) for run in resume["runs"]] == [(body["run"]["id"], "dispatched")]
    async with session_factory() as db:
        actions = set((await db.execute(select(AuditLog.action))).scalars())
    assert {"aurora.session.task.execute", "aurora.run.dispatch"} <= actions


async def test_approval_is_single_use(client, session_factory, monkeypatch):
    failing = AsyncMock(side_effect=desktop_host.DesktopHostUnavailable("host fora do ar"))
    monkeypatch.setattr(desktop_host, "orca_dispatch", failing, raising=False)
    task_id = await _ready_task(client, session_factory)
    token = await _approval(client, task_id)
    first = await _execute(client, task_id, token)
    assert first.status_code == 201 and first.json()["run"]["state"] == "error"
    again = await _execute(client, task_id, token)
    assert again.status_code == 403
    assert again.json()["detail"]["code"] == "approval_replayed"
    assert failing.await_count == 1


async def test_failed_dispatch_can_be_retried_with_new_approval(client, session_factory, monkeypatch):
    calls = iter([desktop_host.DesktopHostUnavailable("fora do ar"), None])

    def flaky(**kwargs):
        failure = next(calls)
        if failure:
            raise failure
        return _dispatch_ok(**kwargs)

    mock = AsyncMock(side_effect=flaky)
    monkeypatch.setattr(desktop_host, "orca_dispatch", mock, raising=False)
    task_id = await _ready_task(client, session_factory)
    assert (await _execute(client, task_id, await _approval(client, task_id))).json()["run"]["state"] == "error"
    second = await _execute(client, task_id, await _approval(client, task_id))
    assert second.status_code == 201 and second.json()["run"]["state"] == "dispatched"
    assert mock.await_args_list[1].kwargs["branch"].endswith("-2")
    blocked = await client.post(f"{BASE}/tasks/{task_id}/execute-approval")
    assert blocked.status_code == 409 and blocked.json()["detail"]["code"] == "already_executed"


async def test_haiku_task_runs_with_haiku(client, session_factory, host_dispatch):
    task_id = await _ready_task(client, session_factory, executor_model=HAIKU, risk="low", mechanical=True)
    response = await _execute(client, task_id, await _approval(client, task_id))
    assert response.status_code == 201
    assert host_dispatch.await_args.kwargs["model"] == HAIKU


# --- retorno do run ---------------------------------------------------------------------------
async def test_run_done_records_event_and_summary_handoff(client, session_factory, host_dispatch, monkeypatch):
    task_id = await _ready_task(client, session_factory)
    sid = await _session_of(client, task_id)
    run_id = (await _execute(client, task_id, await _approval(client, task_id))).json()["run"]["id"]
    status = {"state": "done", "pr_url": PR_URL, "tail": ["texto livre do terminal"]}
    monkeypatch.setattr(desktop_host, "orca_status", AsyncMock(return_value=status), raising=False)
    assert await orca_runs.dispatcher.tick() == 1

    detail = (await client.get(f"{BASE}/{sid}")).json()
    assert detail["tasks"][0]["status"] == "handed_off"
    assert [run["state"] for run in detail["runs"]] == ["done"] and detail["runs"][0]["pr_url"] == PR_URL
    handoff = detail["handoffs"][0]
    assert handoff["from_role"] == "orca" and PR_URL in handoff["summary"]
    assert "texto livre" not in handoff["summary"]
    assert [item["kind"] for item in handoff["artifacts"]] == ["link"]
    events = await _events(client, sid)
    updated = [event for event in events if event["type"] == "task.run_updated"]
    assert len(updated) == 1 and updated[0]["payload"]["run_id"] == run_id
    assert await orca_runs.dispatcher.tick() == 0


async def test_run_error_records_event_without_closing_task(client, session_factory, host_dispatch, monkeypatch):
    task_id = await _ready_task(client, session_factory)
    sid = await _session_of(client, task_id)
    await _execute(client, task_id, await _approval(client, task_id))
    monkeypatch.setattr(desktop_host, "orca_status", AsyncMock(return_value={"state": "error"}), raising=False)
    await orca_runs.dispatcher.tick()
    detail = (await client.get(f"{BASE}/{sid}")).json()
    assert detail["tasks"][0]["status"] == "in_progress" and detail["handoffs"] == []
    assert [
        event["payload"]["state"] for event in await _events(client, sid) if event["type"] == "task.run_updated"
    ] == ["error"]
    resume = (await client.post(f"{BASE}/{sid}/resume")).json()
    assert [run["state"] for run in resume["runs"]] == ["error"]


async def test_session_run_does_not_leak_into_chat_runs(client, session_factory, host_dispatch):
    task_id = await _ready_task(client, session_factory)
    await _execute(client, task_id, await _approval(client, task_id))
    assert (await client.get("/api/aurora/runs")).json()["items"] == []
    async with session_factory() as db:
        run = (await db.execute(select(OrcaRun))).scalar_one()
        assert run.plan_id is None and run.session_task_id == task_id


# --- unidade ----------------------------------------------------------------------------------
def test_prompt_is_the_packet_and_forbids_external_actions():
    packet = {
        "packet_hash": "a" * 64,
        "executor_model": SONNET,
        "orchestrator_model": "claude-opus-5-5",
        "risk": "medium",
        "objective": OBJECTIVE,
        "minimal_context": "só o router",
        "limits": [],
        "acceptance_criteria": CRITERIA,
        "worktree": None,
        "sensitive_actions": [],
        "forbidden_actions": ["push", "merge", "deploy", "delete"],
        "rules": ["Trabalhe somente no worktree indicado."],
    }
    prompt = aurora_session_exec.build_execution_prompt(packet, "aurora/session-x", "main")
    assert "só o router" in prompt and "nenhum limite adicional" in prompt
    assert "aurora/session-x" in prompt and "base `main`" in prompt
    assert "push, merge, deploy, delete" in prompt and "Trabalhe somente no worktree" in prompt


async def test_dispatch_endpoint_still_never_executes(client, session_factory, host_dispatch):
    task_id = await _ready_task(client, session_factory)
    host_dispatch.assert_not_awaited()
    async with session_factory() as db:
        assert (await db.execute(select(OrcaRun))).first() is None
        types = set((await db.execute(select(AuroraSessionEvent.type))).scalars())
    assert "task.dispatched" in types and "task.executed" not in types
    assert task_id
