"""Deny da política/gate do catálogo bloqueia de fato o despacho ao Orca (e vence a aprovação humana).

Caminhos cobertos: decisão do plano (cockpit/Telegram) -> `orca_runs.dispatch_on_approval`, `executar_plano`
do chat, execução de tarefa da sessão orquestradora e o núcleo `orca_runs.dispatch_prepared`.
Nenhum processo real: `desktop_host.orca_dispatch` é sempre mockado.
"""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.models import AuditLog, AuroraPlan, OrcaRun, Project, User
from app.services import (
    approval_token,
    aurora_chat_orca,
    aurora_gates,
    aurora_plan_decision,
    aurora_tools,
    desktop_host,
    orca_runs,
    telegram_bot,
)
from tests.test_aurora_session_exec import BASE as SESSIONS
from tests.test_aurora_session_exec import SECRET, _approval, _execute, _session_id, _task

ORCH = "/api/aurora/orchestrator"
REPO = "/home/dev/proj"
WORKTREE = "/home/dev/orca/workspaces/proj/aurora-x"
QA_TEXT = "Planejar testes de regressão e cobertura com cenário e2e"
DENY = "deny"
RESTRICTED_VARIANTS = [{"risk": "restricted"}, {"project_group": "corp"}]
FORGED_GATES = {
    "gates": [{"gate": "before_write", "policy_decision": DENY, "sources": [], "risk": "R3", "reason": "x"}]
}


def _dispatch_ok(**_kwargs):
    assert approval_token.is_user_confirmed()
    return {"ok": True, "worktree_path": WORKTREE, "branch": "aurora/x", "name": "n"}


@pytest.fixture
def host_dispatch(monkeypatch):
    mock = AsyncMock(side_effect=_dispatch_ok)
    monkeypatch.setattr(desktop_host, "orca_dispatch", mock, raising=False)
    return mock


@pytest.fixture
def execution_on(monkeypatch):
    monkeypatch.setattr(get_settings(), "aurora_session_execution_enabled", True)
    monkeypatch.setenv(approval_token.SECRET_ENV, SECRET)
    approval_token.reset_replay_cache()
    yield
    approval_token.reset_replay_cache()


async def _add_project(session_factory, **overrides) -> None:
    data = {"id": "p-ok", "name": "Proj", "path": REPO, "default_branch": "main", "risk": "normal"}
    async with session_factory() as session:
        session.add(Project(**{**data, **overrides}))
        await session.commit()


async def _plan(client, project_id: str | None = "p-ok") -> dict:
    response = await client.post(f"{ORCH}/plans", json={"request_text": QA_TEXT, "project_id": project_id})
    assert response.status_code == 201, response.text
    return response.json()


async def _decide(client, plan_id: str, decision: str):
    return await client.post(f"{ORCH}/plans/{plan_id}/decision", json={"decision": decision})


async def _runs(session_factory) -> list[OrcaRun]:
    async with session_factory() as session:
        return list((await session.execute(select(OrcaRun))).scalars())


async def _audits(session_factory, action: str) -> list[AuditLog]:
    async with session_factory() as session:
        return list((await session.execute(select(AuditLog).where(AuditLog.action == action))).scalars())


async def _plan_row(session_factory, plan_id: str) -> AuroraPlan:
    async with session_factory() as session:
        return await aurora_chat_orca.load_plan(session, plan_id)


# ------------------------------------------------------------------ gate: unidade


def test_denied_gates_reads_stored_deny_and_recomputes_restriction():
    assert aurora_gates.denied_gates(None) == []
    assert aurora_gates.denied_gates({"gates": [{"gate": "always", "policy_decision": "needs_approval"}]}) == []
    assert aurora_gates.denied_gates(FORGED_GATES) == ["before_write"]
    live = {"gates": [{"gate": "before_publish"}, {"gate": "before_write"}, {"gate": "always"}, "lixo"]}
    assert aurora_gates.denied_gates(live) == []
    assert aurora_gates.denied_gates(live, project_restricted=True) == ["before_publish", "before_write"]
    assert aurora_gates.denied_gates({**live, "project_restricted": True}) == ["before_publish", "before_write"]


# ------------------------------------------------------------------ decisão do plano (cockpit)


@pytest.mark.parametrize("overrides", RESTRICTED_VARIANTS)
async def test_approve_denied_plan_is_403_and_never_dispatches(client, session_factory, host_dispatch, overrides):
    await _add_project(session_factory, **overrides)
    plan = await _plan(client)
    assert any(gate["policy_decision"] == DENY for gate in plan["selection"]["gates"])

    response = await _decide(client, plan["id"], "approved")

    assert response.status_code == 403
    assert "não reabilita" in response.json()["detail"]
    host_dispatch.assert_not_awaited()
    assert await _runs(session_factory) == []
    stored = await _plan_row(session_factory, plan["id"])
    assert stored.status == "pending_approval"
    assert stored.approval.status == "pending"
    assert stored.approval.audit_trail[-1]["event"] == "approve_denied_by_policy"
    audits = await _audits(session_factory, "aurora.plan.approve_denied")
    assert [(a.status, a.resource) for a in audits] == [("denied", plan["id"])]
    assert await _audits(session_factory, "aurora.plan.approved") == []


async def test_denied_plan_can_still_be_rejected(client, session_factory, host_dispatch):
    await _add_project(session_factory, risk="restricted")
    plan = await _plan(client)
    assert (await _decide(client, plan["id"], "approved")).status_code == 403
    response = await _decide(client, plan["id"], "rejected")
    assert response.status_code == 200 and response.json()["status"] == "rejected"
    host_dispatch.assert_not_awaited()


async def test_project_restricted_after_plan_still_denies(client, session_factory, host_dispatch):
    await _add_project(session_factory)
    plan = await _plan(client)
    assert all(gate["policy_decision"] != DENY for gate in plan["selection"]["gates"])
    async with session_factory() as session:
        (await session.get(Project, "p-ok")).risk = "restricted"
        await session.commit()

    assert (await _decide(client, plan["id"], "approved")).status_code == 403
    host_dispatch.assert_not_awaited()
    assert await _runs(session_factory) == []


async def test_forged_stored_deny_blocks_approval(client, session_factory, host_dispatch):
    await _add_project(session_factory)
    plan = await _plan(client)
    async with session_factory() as session:
        row = await session.get(AuroraPlan, plan["id"])
        row.selection_json = {**row.selection_json, **FORGED_GATES}
        await session.commit()

    assert (await _decide(client, plan["id"], "approved")).status_code == 403
    host_dispatch.assert_not_awaited()


async def test_allowed_plan_with_approval_gates_still_dispatches(client, session_factory, host_dispatch):
    await _add_project(session_factory)
    plan = await _plan(client)
    assert {gate["policy_decision"] for gate in plan["selection"]["gates"]} == {"needs_approval"}

    response = await _decide(client, plan["id"], "approved")

    assert response.status_code == 200
    assert response.json()["run_state"] == "dispatched"
    host_dispatch.assert_awaited_once()
    assert len(await _runs(session_factory)) == 1
    assert await _audits(session_factory, "aurora.plan.approve_denied") == []


# ------------------------------------------------------------------ decisão do plano (Telegram)


async def test_telegram_maps_policy_denied_to_clear_message():
    assert aurora_plan_decision.PolicyDenied in telegram_bot.DECISION_ERRORS
    assert "política negou" in telegram_bot.DECISION_ERRORS[aurora_plan_decision.PolicyDenied]


async def test_decide_service_raises_policy_denied_before_changing_plan(client, session_factory, host_dispatch):
    await _add_project(session_factory, risk="restricted")
    plan = await _plan(client)
    async with session_factory() as session:
        user = (await session.execute(select(User))).scalars().first()
        with pytest.raises(aurora_plan_decision.PolicyDenied):
            await aurora_plan_decision.decide(
                session, user, plan["id"], "approved", source=aurora_plan_decision.SOURCE_TELEGRAM
            )
    host_dispatch.assert_not_awaited()
    assert (await _plan_row(session_factory, plan["id"])).status == "pending_approval"


# ------------------------------------------------------------------ dispatch_on_approval (defesa em profundidade)


@pytest.mark.parametrize("overrides", RESTRICTED_VARIANTS + [{}])
async def test_dispatch_on_approval_refuses_approved_plan_with_denied_gate(
    client, session_factory, host_dispatch, overrides
):
    await _add_project(session_factory, **overrides)
    plan = await _plan(client)
    async with session_factory() as session:  # plano já `approved` (ex.: legado ou adulterado): deny ainda vence
        row = await session.get(AuroraPlan, plan["id"])
        row.status = "approved"
        row.selection_json = {**row.selection_json, **FORGED_GATES}
        await session.commit()
        assert await orca_runs.dispatch_on_approval(session, plan["id"], None) is None

    host_dispatch.assert_not_awaited()
    assert await _runs(session_factory) == []
    audits = await _audits(session_factory, "aurora.run.dispatch_denied")
    assert len(audits) == 1 and audits[0].status == "denied"
    assert audits[0].metadata_json["gates"]


async def test_dispatch_prepared_refuses_restricted_project_without_side_effects(session_factory, host_dispatch):
    await _add_project(session_factory, risk="restricted")
    async with session_factory() as session:
        project = await session.get(Project, "p-ok")
        with pytest.raises(orca_runs.DispatchDenied):
            await orca_runs.dispatch_prepared(session, project=project, name="n", branch="aurora/x", prompt="p")
    host_dispatch.assert_not_awaited()
    assert await _runs(session_factory) == []


# ------------------------------------------------------------------ chat -> Orca (executar_plano)


async def test_executar_plano_tool_refuses_denied_plan(client, session_factory, host_dispatch):
    await _add_project(session_factory)
    plan = await _plan(client)
    async with session_factory() as session:
        row = await session.get(AuroraPlan, plan["id"])
        row.selection_json = {**row.selection_json, **FORGED_GATES}
        await session.commit()
        actor = (await session.execute(select(User))).scalars().first()
        ctx = aurora_tools.ToolContext(session=session, actor_id=actor.id, channel="cockpit")
        result = await aurora_tools.execute(ctx, "executar_plano", {"plan_id": plan["id"]}, allow_gated=True)
    assert result["ok"] is False and "não reabilita" in result["error"]
    host_dispatch.assert_not_awaited()
    assert await _runs(session_factory) == []


# ------------------------------------------------------------------ sessão orquestradora


@pytest.mark.parametrize("overrides", RESTRICTED_VARIANTS)
async def test_session_execute_denied_audits_and_never_dispatches(
    client, session_factory, host_dispatch, execution_on, overrides
):
    await _add_project(session_factory, **overrides)
    sid = await _session_id(client)
    task_id = await _task(client, sid)

    response = await _execute(client, task_id, "qualquer")

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "project_restricted"
    host_dispatch.assert_not_awaited()
    assert await _runs(session_factory) == []
    audits = await _audits(session_factory, "aurora.session.task.execute_denied")
    assert [(a.status, a.resource) for a in audits] == [("denied", task_id)]
    events = (await client.get(f"{SESSIONS}/{sid}/events")).json()
    assert any(event["type"] == "task.execute_denied" for event in events)


async def test_session_deny_beats_valid_approval(client, session_factory, host_dispatch, execution_on):
    await _add_project(session_factory)
    task_id = await _task(client, await _session_id(client))
    token = await _approval(client, task_id)  # aprovação humana válida emitida enquanto o projeto era normal
    async with session_factory() as session:
        (await session.get(Project, "p-ok")).risk = "restricted"
        await session.commit()

    response = await _execute(client, task_id, token)

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "project_restricted"
    host_dispatch.assert_not_awaited()
    assert await _runs(session_factory) == []
    assert len(await _audits(session_factory, "aurora.session.task.execute_denied")) == 1


async def test_session_execute_allowed_with_approval_still_works(client, session_factory, host_dispatch, execution_on):
    await _add_project(session_factory)
    task_id = await _task(client, await _session_id(client))
    response = await _execute(client, task_id, await _approval(client, task_id))
    assert response.status_code == 201, response.text
    host_dispatch.assert_awaited_once()
    assert len(await _runs(session_factory)) == 1
    assert await _audits(session_factory, "aurora.session.task.execute_denied") == []
