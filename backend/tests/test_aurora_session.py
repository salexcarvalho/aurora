"""Sessão persistente orquestrada (Opus): modelo de dados, política, aprovação, handoff e isolamento.

Nenhum teste chama o CLI real: o cliente de assinatura é sempre um fake injetado.
"""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.main import app
from app.models import AuditLog, AuroraSessionEvent, AuroraSessionTask, User, UserRole
from app.routers.aurora_session import get_suggest_client
from app.services import aurora_session as svc
from app.services import auth, claude_cli

BASE = "/api/aurora/sessions"
OPUS = "claude-opus-5-5"
SONNET = "claude-sonnet-5-5"
HAIKU = "claude-haiku-5-5"
CRITERIA = ["testes passam", "diff pequeno"]
WORKTREE = "orca/workspaces/aurora/Aurora-G-Sessao-Orquestradora"


class FakeOpus:
    """Cliente de assinatura falso: registra chamadas, nunca toca em CLI/rede."""

    def __init__(self, reply: str = "1. Revisar handoff\n2. Abrir PR (com aprovação)") -> None:
        self.reply = reply
        self.calls: list[tuple[str, str, str]] = []

    async def __call__(self, system: str, prompt: str, model: str) -> str:
        self.calls.append((system, prompt, model))
        return self.reply


@pytest.fixture
def fake_opus():
    fake = FakeOpus()
    app.dependency_overrides[get_suggest_client] = lambda: fake
    yield fake
    app.dependency_overrides.pop(get_suggest_client, None)


async def _client_for(session_factory, role: str, email: str) -> AsyncClient:
    async with session_factory() as session:
        user = User(email=email, name=role, password_hash=auth.hash_password("strong-password"))
        session.add(user)
        await session.flush()
        session.add(UserRole(user_id=user.id, role_id=role))
        await session.commit()
        token = auth.create_access_token(user, await auth.user_permissions(session, user.id))
    return AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", headers={"Authorization": f"Bearer {token}"}
    )


def _task_body(**overrides):
    body = {"objective": "Implementar endpoint X", "acceptance_criteria": CRITERIA, "worktree": WORKTREE}
    body.update(overrides)
    return body


async def _new_session(client, title="Sessão de teste") -> str:
    response = await client.post(BASE, json={"title": title})
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def _new_task(client, sid, **overrides) -> dict:
    response = await client.post(f"{BASE}/{sid}/tasks", json=_task_body(**overrides))
    assert response.status_code == 201, response.text
    return response.json()


async def _event_types(client, sid) -> list[str]:
    response = await client.get(f"{BASE}/{sid}/events")
    assert response.status_code == 200
    return [event["type"] for event in response.json()]


# --- criação e dados ------------------------------------------------------------------------
async def test_create_session_fixes_opus_as_orchestrator(client):
    response = await client.post(BASE, json={"title": "Sessão Opus", "project_id": "proj-1"})
    assert response.status_code == 201
    data = response.json()
    assert data["orchestrator_model"] == OPUS
    assert data["status"] == "active"
    assert data["project_id"] == "proj-1"
    assert data["owner_user_id"]
    listing = (await client.get(BASE)).json()
    assert [item["id"] for item in listing] == [data["id"]]
    assert (await client.get(f"{BASE}/{data['id']}")).json()["title"] == "Sessão Opus"


async def test_context_and_decision_lifecycle(client):
    sid = await _new_session(client)
    goal = (await client.post(f"{BASE}/{sid}/context", json={"kind": "goal", "content": "Entregar V6"})).json()
    await client.post(f"{BASE}/{sid}/context", json={"kind": "constraint", "content": "Sem push"})
    off = await client.post(f"{BASE}/{sid}/context/{goal['id']}/deactivate")
    assert off.status_code == 200 and off.json()["active"] is False
    decision = await client.post(
        f"{BASE}/{sid}/decisions",
        json={"title": "Usar SQLite nos testes", "rationale": "isolamento", "alternatives": ["Postgres", " "]},
    )
    assert decision.status_code == 201
    assert decision.json()["alternatives"] == ["Postgres"]
    assert decision.json()["status"] == "proposed"
    detail = (await client.get(f"{BASE}/{sid}")).json()
    assert len(detail["context"]) == 2
    assert len(detail["decisions"]) == 1


async def test_invalid_payloads_are_rejected(client):
    sid = await _new_session(client)
    assert (await client.post(BASE, json={"title": ""})).status_code == 422
    assert (await client.post(f"{BASE}/{sid}/context", json={"kind": "opinion", "content": "x"})).status_code == 422
    no_criteria = await client.post(f"{BASE}/{sid}/tasks", json=_task_body(acceptance_criteria=[]))
    assert no_criteria.status_code == 422
    blank_criteria = await client.post(f"{BASE}/{sid}/tasks", json=_task_body(acceptance_criteria=["  "]))
    assert blank_criteria.status_code == 422
    bad_action = await client.post(f"{BASE}/{sid}/tasks", json=_task_body(sensitive_actions=["rm -rf"]))
    assert bad_action.status_code == 422
    traversal = await client.post(f"{BASE}/{sid}/tasks", json=_task_body(worktree="../../etc"))
    assert traversal.status_code == 422


# --- política de modelo ---------------------------------------------------------------------
async def test_default_executor_is_sonnet(client):
    sid = await _new_session(client)
    task = await _new_task(client, sid)
    assert task["executor_model"] == SONNET
    assert task["status"] == "ready"


async def test_haiku_denied_for_medium_risk_and_non_mechanical(client):
    sid = await _new_session(client)
    medium = await client.post(
        f"{BASE}/{sid}/tasks", json=_task_body(executor_model=HAIKU, risk="medium", mechanical=True)
    )
    assert medium.status_code == 422
    assert medium.json()["detail"]["code"] == "haiku_restricted"
    not_mechanical = await client.post(
        f"{BASE}/{sid}/tasks", json=_task_body(executor_model=HAIKU, risk="low", mechanical=False)
    )
    assert not_mechanical.status_code == 422
    sensitive = await client.post(
        f"{BASE}/{sid}/tasks",
        json=_task_body(executor_model=HAIKU, risk="low", mechanical=True, sensitive_actions=["push"]),
    )
    assert sensitive.status_code == 422


async def test_haiku_allowed_only_for_low_risk_mechanical(client):
    sid = await _new_session(client)
    task = await _new_task(client, sid, executor_model=HAIKU, risk="low", mechanical=True)
    assert task["executor_model"] == HAIKU


async def test_opus_denied_as_executor(client):
    sid = await _new_session(client)
    response = await client.post(f"{BASE}/{sid}/tasks", json=_task_body(executor_model=OPUS))
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "opus_not_executor"
    assert not (await client.get(f"{BASE}/{sid}")).json()["tasks"]


# --- aprovação ------------------------------------------------------------------------------
@pytest.mark.parametrize("action", ["push", "merge", "deploy", "delete", "open_pr", "external"])
async def test_sensitive_action_requires_approval(client, action):
    sid = await _new_session(client)
    task = await _new_task(client, sid, sensitive_actions=[action])
    assert task["status"] == "pending_approval"


async def test_dispatch_blocked_until_approved_and_approval_executes_nothing(client, session_factory):
    sid = await _new_session(client)
    task = await _new_task(client, sid, sensitive_actions=["push", "open_pr"])
    blocked = await client.post(f"{BASE}/tasks/{task['id']}/dispatch")
    assert blocked.status_code == 409

    approved = await client.post(f"{BASE}/tasks/{task['id']}/decision", json={"decision": "approved", "note": "ok"})
    assert approved.status_code == 200
    assert approved.json()["status"] == "ready"
    # Aprovar não executa/despacha: a tarefa continua sem entrar em execução.
    events = (await client.get(f"{BASE}/{sid}/events")).json()
    approval = next(item for item in events if item["type"] == "task.approved")
    assert approval["payload"]["executed"] is False
    assert "task.dispatched" not in [item["type"] for item in events]

    packet = await client.post(f"{BASE}/tasks/{task['id']}/dispatch")
    assert packet.status_code == 200
    body = packet.json()
    assert body["approval"] == "approved"
    assert body["executes_automatically"] is False
    again = await client.post(f"{BASE}/tasks/{task['id']}/dispatch")
    assert again.status_code == 409
    async with session_factory() as db:
        stored = await db.get(AuroraSessionTask, task["id"])
        assert stored.status == "in_progress"


async def test_rejected_task_is_blocked_and_cannot_be_dispatched(client):
    sid = await _new_session(client)
    task = await _new_task(client, sid, sensitive_actions=["deploy"])
    rejected = await client.post(f"{BASE}/tasks/{task['id']}/decision", json={"decision": "rejected"})
    assert rejected.json()["status"] == "blocked"
    assert (await client.post(f"{BASE}/tasks/{task['id']}/dispatch")).status_code == 409
    assert (await client.post(f"{BASE}/tasks/{task['id']}/decision", json={"decision": "approved"})).status_code == 409


async def test_decision_on_non_sensitive_task_is_conflict(client):
    sid = await _new_session(client)
    task = await _new_task(client, sid)
    response = await client.post(f"{BASE}/tasks/{task['id']}/decision", json={"decision": "approved"})
    assert response.status_code == 409


# --- despacho e handoff ---------------------------------------------------------------------
async def test_dispatch_packet_contract_and_event(client):
    sid = await _new_session(client)
    task = await _new_task(client, sid, minimal_context="Só o módulo X", limits=["não tocar em config.py"], risk="low")
    packet = (await client.post(f"{BASE}/tasks/{task['id']}/dispatch")).json()
    assert packet["objective"] == "Implementar endpoint X"
    assert packet["minimal_context"] == "Só o módulo X"
    assert packet["limits"] == ["não tocar em config.py"]
    assert packet["acceptance_criteria"] == CRITERIA
    assert packet["worktree"] == WORKTREE
    assert packet["executor_model"] == SONNET
    assert packet["orchestrator_model"] == OPUS
    assert packet["approval"] == "not_required"
    assert {"push", "merge", "deploy", "delete"} <= set(packet["forbidden_actions"])
    assert any("NÃO fazer push, merge, deploy nem exclusão" in rule for rule in packet["rules"])
    assert len(packet["packet_hash"]) == 64
    events = (await client.get(f"{BASE}/{sid}/events")).json()
    dispatched = next(item for item in events if item["type"] == "task.dispatched")
    assert dispatched["payload"]["packet"]["packet_hash"] == packet["packet_hash"]


async def test_handoff_requires_dispatched_task(client):
    sid = await _new_session(client)
    task = await _new_task(client, sid)
    early = await client.post(f"{BASE}/tasks/{task['id']}/handoff", json={"summary": "cedo demais"})
    assert early.status_code == 409


async def test_full_handoff_flow_and_resume(client):
    sid = await _new_session(client)
    await client.post(f"{BASE}/{sid}/context", json={"kind": "goal", "content": "Entregar a feature"})
    task = await _new_task(client, sid)
    await client.post(f"{BASE}/tasks/{task['id']}/dispatch")
    handoff = await client.post(
        f"{BASE}/tasks/{task['id']}/handoff",
        json={
            "summary": "Endpoint pronto, testes verdes",
            "next_steps": ["Revisar diff", "Pedir aprovação para abrir PR"],
            "artifacts": [
                {"kind": "commit", "label": "feat: endpoint", "uri": "git:abc1234"},
                {"kind": "report", "label": "Cobertura", "uri": "file:///tmp/report.md"},
            ],
        },
    )
    assert handoff.status_code == 201, handoff.text
    data = handoff.json()
    assert data["from_role"] == "executor" and data["to_role"] == "orchestrator"
    assert len(data["artifacts"]) == 2

    resumed = (await client.post(f"{BASE}/{sid}/resume")).json()
    assert [item["content"] for item in resumed["active_context"]] == ["Entregar a feature"]
    assert list(resumed["tasks_by_status"]) == ["handed_off"]
    assert resumed["recent_handoffs"][0]["summary"] == "Endpoint pronto, testes verdes"
    assert {item["label"] for item in resumed["artifacts"]} == {"feat: endpoint", "Cobertura"}
    assert resumed["suggestion"] == {"requested": False, "model": None, "text": None, "error": None}

    types = await _event_types(client, sid)
    assert types.count("artifact.added") == 2
    assert {"task.created", "task.dispatched", "task.handed_off", "session.resumed"} <= set(types)


async def _handed_off_task(client, sid) -> dict:
    task = await _new_task(client, sid)
    await client.post(f"{BASE}/tasks/{task['id']}/dispatch")
    assert (await client.post(f"{BASE}/tasks/{task['id']}/handoff", json={"summary": "pronto"})).status_code == 201
    return task


async def test_complete_done_after_handoff_reflects_in_resume_and_event(client):
    sid = await _new_session(client)
    task = await _handed_off_task(client, sid)
    response = await client.post(f"{BASE}/tasks/{task['id']}/complete", json={"outcome": "done", "note": "revisado"})
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "done"
    resumed = (await client.post(f"{BASE}/{sid}/resume")).json()
    assert list(resumed["tasks_by_status"]) == ["done"]
    events = (await client.get(f"{BASE}/{sid}/events")).json()
    completed = next(item for item in events if item["type"] == "task.completed")
    assert completed["payload"]["outcome"] == "done"
    assert completed["payload"]["note"] == "revisado"
    assert completed["payload"]["from_status"] == "handed_off"
    assert completed["payload"]["executed"] is False


async def test_complete_writes_audit_log(client, session_factory):
    sid = await _new_session(client)
    task = await _handed_off_task(client, sid)
    assert (await client.post(f"{BASE}/tasks/{task['id']}/complete", json={"outcome": "done"})).status_code == 200
    async with session_factory() as db:
        query = select(AuditLog).where(AuditLog.action == "aurora.session.task.completed")
        rows = list((await db.execute(query)).scalars())
    assert [row.resource for row in rows] == [task["id"]]
    assert rows[0].status == "ok"


async def test_complete_failed_from_in_progress(client):
    sid = await _new_session(client)
    task = await _new_task(client, sid)
    await client.post(f"{BASE}/tasks/{task['id']}/dispatch")
    response = await client.post(f"{BASE}/tasks/{task['id']}/complete", json={"outcome": "failed", "note": "quebrou"})
    assert response.status_code == 200 and response.json()["status"] == "failed"
    assert (await client.get(f"{BASE}/{sid}")).json()["tasks"][0]["status"] == "failed"


async def test_complete_blocked_from_in_progress_is_terminal(client):
    sid = await _new_session(client)
    task = await _new_task(client, sid)
    await client.post(f"{BASE}/tasks/{task['id']}/dispatch")
    url = f"{BASE}/tasks/{task['id']}/complete"
    assert (await client.post(url, json={"outcome": "blocked"})).json()["status"] == "blocked"
    for outcome in ("done", "failed", "blocked"):
        assert (await client.post(url, json={"outcome": outcome})).status_code == 409


async def test_complete_rejects_invalid_transitions(client):
    sid = await _new_session(client)
    ready = await _new_task(client, sid)
    url = f"{BASE}/tasks/{ready['id']}/complete"
    assert (await client.post(url, json={"outcome": "done"})).status_code == 409
    pending = await _new_task(client, sid, sensitive_actions=["deploy"])
    pending_url = f"{BASE}/tasks/{pending['id']}/complete"
    assert (await client.post(pending_url, json={"outcome": "failed"})).status_code == 409
    await client.post(f"{BASE}/tasks/{ready['id']}/dispatch")
    assert (await client.post(url, json={"outcome": "done"})).status_code == 409
    handed = await _handed_off_task(client, sid)
    assert (await client.post(f"{BASE}/tasks/{handed['id']}/complete", json={"outcome": "blocked"})).status_code == 409
    assert (await client.post(url, json={"outcome": "unknown"})).status_code == 422
    assert (await client.post(url, json={"outcome": "failed", "note": "x" * 2001})).status_code == 422
    assert "task.completed" not in await _event_types(client, sid)


async def test_complete_is_owner_only(client, session_factory):
    sid = await _new_session(client)
    task = await _handed_off_task(client, sid)
    async with await _client_for(session_factory, "manager", "manager@example.com") as other:
        response = await other.post(f"{BASE}/tasks/{task['id']}/complete", json={"outcome": "done"})
        assert response.status_code == 404
    assert (await client.get(f"{BASE}/{sid}")).json()["tasks"][0]["status"] == "handed_off"


async def test_artifact_attached_to_task_and_session(client):
    sid = await _new_session(client)
    task = await _new_task(client, sid)
    loose = await client.post(f"{BASE}/{sid}/artifacts", json={"kind": "link", "label": "Doc", "uri": "https://x"})
    linked = await client.post(
        f"{BASE}/{sid}/artifacts",
        json={"kind": "file", "label": "a.py", "uri": "file:a.py", "task_id": task["id"]},
    )
    assert loose.status_code == 201 and loose.json()["task_id"] is None
    assert linked.json()["task_id"] == task["id"]
    other_sid = await _new_session(client, "Outra")
    cross = await client.post(
        f"{BASE}/{other_sid}/artifacts",
        json={"kind": "file", "label": "z", "uri": "file:z", "task_id": task["id"]},
    )
    assert cross.status_code == 404


# --- retomada com Opus por assinatura -------------------------------------------------------
async def test_resume_with_suggestion_uses_injected_subscription_client(client, fake_opus):
    sid = await _new_session(client)
    await client.post(f"{BASE}/{sid}/context", json={"kind": "goal", "content": "Meta da sessão"})
    response = await client.post(f"{BASE}/{sid}/resume", json={"suggest": True})
    assert response.status_code == 200
    suggestion = response.json()["suggestion"]
    assert suggestion["requested"] is True
    assert suggestion["model"] == OPUS
    assert suggestion["text"] == fake_opus.reply
    assert suggestion["error"] is None
    assert len(fake_opus.calls) == 1
    assert fake_opus.calls[0][2] == OPUS
    assert "Meta da sessão" in fake_opus.calls[0][1]


async def test_resume_suggestion_failure_degrades_without_leaking_detail(client):
    async def broken(system: str, prompt: str, model: str) -> str:
        raise claude_cli.ClaudeCliError("not_configured", "token ausente sk-secret-123")

    app.dependency_overrides[get_suggest_client] = lambda: broken
    try:
        sid = await _new_session(client)
        response = await client.post(f"{BASE}/{sid}/resume", json={"suggest": True})
    finally:
        app.dependency_overrides.pop(get_suggest_client, None)
    assert response.status_code == 200
    suggestion = response.json()["suggestion"]
    assert suggestion["text"] is None
    assert suggestion["error"] == "not_configured"
    assert "sk-secret" not in response.text


async def test_default_suggest_client_is_subscription_cli():
    assert get_suggest_client() is svc.subscription_client


async def test_paused_session_resumes_and_closed_session_is_frozen(client):
    sid = await _new_session(client)
    paused = await client.post(f"{BASE}/{sid}/status", json={"status": "paused"})
    assert paused.json()["status"] == "paused"
    resumed = (await client.post(f"{BASE}/{sid}/resume")).json()
    assert resumed["session"]["status"] == "active"
    closed = await client.post(f"{BASE}/{sid}/status", json={"status": "closed"})
    assert closed.json()["status"] == "closed"
    assert (await client.post(f"{BASE}/{sid}/resume")).status_code == 409
    assert (await client.post(f"{BASE}/{sid}/context", json={"kind": "note", "content": "x"})).status_code == 409
    assert (await client.post(f"{BASE}/{sid}/tasks", json=_task_body())).status_code == 409


# --- permissões e isolamento ----------------------------------------------------------------
async def test_endpoints_require_authentication(client):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as anon:
        assert (await anon.get(BASE)).status_code == 401
        assert (await anon.post(BASE, json={"title": "x"})).status_code == 401
        assert (await anon.post(f"{BASE}/x/resume")).status_code == 401
        assert (await anon.post(f"{BASE}/tasks/x/dispatch")).status_code == 401
        assert (await anon.get(f"{BASE}/x/events")).status_code == 401


async def test_viewer_reads_but_cannot_write(client, session_factory):
    sid = await _new_session(client)
    task = await _new_task(client, sid, sensitive_actions=["push"])
    async with await _client_for(session_factory, "viewer", "viewer@example.com") as viewer:
        assert (await viewer.get(BASE)).status_code == 200
        assert (await viewer.post(BASE, json={"title": "x"})).status_code == 403
        assert (await viewer.post(f"{BASE}/{sid}/resume")).status_code == 403
        assert (await viewer.post(f"{BASE}/tasks/{task['id']}/dispatch")).status_code == 403
        assert (
            await viewer.post(f"{BASE}/tasks/{task['id']}/decision", json={"decision": "approved"})
        ).status_code == 403


async def test_users_cannot_see_or_touch_each_others_sessions(client, session_factory):
    sid = await _new_session(client)
    task = await _new_task(client, sid, sensitive_actions=["merge"])
    async with await _client_for(session_factory, "manager", "manager@example.com") as other:
        assert (await other.get(BASE)).json() == []
        for path in (f"{BASE}/{sid}", f"{BASE}/{sid}/events"):
            assert (await other.get(path)).status_code == 404
        assert (await other.post(f"{BASE}/{sid}/resume")).status_code == 404
        assert (await other.post(f"{BASE}/{sid}/tasks", json=_task_body())).status_code == 404
        assert (await other.post(f"{BASE}/{sid}/context", json={"kind": "note", "content": "x"})).status_code == 404
        assert (
            await other.post(f"{BASE}/tasks/{task['id']}/decision", json={"decision": "approved"})
        ).status_code == 404
        assert (await other.post(f"{BASE}/tasks/{task['id']}/dispatch")).status_code == 404
        assert (await other.post(f"{BASE}/tasks/{task['id']}/handoff", json={"summary": "x"})).status_code == 404
    mine = await client.get(f"{BASE}/{sid}")
    assert mine.status_code == 200 and mine.json()["tasks"][0]["status"] == "pending_approval"


# --- auditoria ------------------------------------------------------------------------------
async def test_every_mutation_generates_an_event(client):
    sid = await _new_session(client)
    ctx = (await client.post(f"{BASE}/{sid}/context", json={"kind": "fact", "content": "f"})).json()
    await client.post(f"{BASE}/{sid}/context/{ctx['id']}/deactivate")
    await client.post(f"{BASE}/{sid}/decisions", json={"title": "d"})
    task = await _new_task(client, sid, sensitive_actions=["push"])
    await client.post(f"{BASE}/tasks/{task['id']}/decision", json={"decision": "approved"})
    await client.post(f"{BASE}/tasks/{task['id']}/dispatch")
    await client.post(f"{BASE}/{sid}/artifacts", json={"kind": "link", "label": "l", "uri": "u"})
    await client.post(f"{BASE}/tasks/{task['id']}/handoff", json={"summary": "s"})
    await client.post(f"{BASE}/{sid}/status", json={"status": "paused"})
    await client.post(f"{BASE}/{sid}/resume")
    assert await _event_types(client, sid) == [
        "session.created",
        "context.added",
        "context.deactivated",
        "decision.added",
        "task.created",
        "task.approved",
        "task.dispatched",
        "artifact.added",
        "task.handed_off",
        "session.status_changed",
        "session.resumed",
    ]
    events = (await client.get(f"{BASE}/{sid}/events")).json()
    assert all(item["actor"] for item in events)


async def test_events_are_append_only(client, session_factory):
    sid = await _new_session(client)
    async with session_factory() as db:
        event = (
            (await db.execute(select(AuroraSessionEvent).where(AuroraSessionEvent.session_id == sid))).scalars().first()
        )
        event.type = "adulterado"
        with pytest.raises(RuntimeError, match="append-only"):
            await db.flush()
        await db.rollback()
    async with session_factory() as db:
        with pytest.raises((RuntimeError, SQLAlchemyError)):
            await db.delete(await db.get(AuroraSessionEvent, 1))
            await db.flush()
        await db.rollback()
    assert await _event_types(client, sid) == ["session.created"]


async def test_policy_is_enforced_in_service_layer():
    with pytest.raises(svc.PolicyViolation):
        svc.resolve_executor(OPUS, risk="low", mechanical=True, sensitive_actions=[])
    with pytest.raises(svc.PolicyViolation):
        svc.resolve_executor("gpt-x", risk="low", mechanical=True, sensitive_actions=[])
    assert svc.resolve_executor(None, risk="high", mechanical=False, sensitive_actions=["deploy"]) == SONNET
    assert svc.needs_approval(["open_pr"]) and not svc.needs_approval([])
