"""V5: push de branch aprovado, lado backend (ferramenta `solicitar_push`, decisão humana, execução e auditoria)."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.models import AuditLog, AuroraPlan, OrcaRun, Project, User
from app.services import (
    approval_token,
    aurora_alerts,
    aurora_chat_orca,
    aurora_push,
    aurora_tools,
    desktop_host,
    git_push_rules,
)
from app.services.aurora_tools import ToolContext

ORCH = "/api/aurora/orchestrator"
WORKTREE = "/home/dev/orca/workspaces/proj/aurora-x"
REPO = "/home/dev/proj"
BRANCH = "aurora/x"
SHA = "c" * 40
FAKE_GH_TOKEN = "ghp_" + "Q" * 36  # fictício
PREVIEW = {"worktree_path": WORKTREE, "branch": BRANCH, "sha": SHA, "remote": "origin", "ahead": 3}


def _push_ok(**_kwargs):
    assert approval_token.is_user_confirmed()  # o backend só emite a aprovação assinada após a confirmação
    return {"ok": True, "exit_code": 0, "branch": BRANCH, "sha": SHA, "output": "To origin", "untrusted": True}


@pytest.fixture(autouse=True)
def _flag_on(monkeypatch):
    monkeypatch.delenv(git_push_rules.FLAG_ENV, raising=False)
    monkeypatch.setattr(get_settings(), "aurora_git_push_enabled", True)


@pytest.fixture
def host(monkeypatch):
    preview = AsyncMock(return_value=dict(PREVIEW))
    push = AsyncMock(side_effect=_push_ok)
    dispatch = AsyncMock(return_value={"ok": True})
    monkeypatch.setattr(desktop_host, "git_push_preview", preview, raising=False)
    monkeypatch.setattr(desktop_host, "git_push", push, raising=False)
    monkeypatch.setattr(desktop_host, "orca_dispatch", dispatch, raising=False)
    return type("Host", (), {"preview": preview, "push": push, "dispatch": dispatch})


async def _setup(client, session_factory, *, project: dict | None = None, branch: str = BRANCH):
    """Projeto, plano do usuário e run com worktree. Devolve (user_id, run_id)."""
    data = {"id": "p-ok", "name": "Proj", "path": REPO, "default_branch": "main", "risk": "normal"}
    async with session_factory() as session:
        session.add(Project(**{**data, **(project or {})}))
        user = (await session.execute(select(User).where(User.email == "owner@example.com"))).scalar_one()
        await session.commit()
    plan = (
        await client.post(f"{ORCH}/plans", json={"request_text": "Testar cobertura e2e", "project_id": "p-ok"})
    ).json()
    async with session_factory() as session:
        run = OrcaRun(plan_id=plan["id"], project_id="p-ok", worktree_path=WORKTREE, branch=branch, state="done")
        session.add(run)
        await session.commit()
        return user.id, run.id


async def _request(session_factory, user_id: str, run_id: str, **kwargs) -> dict:
    async with session_factory() as session:
        ctx = ToolContext(session=session, actor_id=user_id, channel="cockpit")
        return await aurora_tools.execute(ctx, "solicitar_push", {"run_id": run_id}, allow_gated=True, **kwargs)


async def _audit(session_factory, action: str) -> list[AuditLog]:
    async with session_factory() as session:
        return list((await session.execute(select(AuditLog).where(AuditLog.action == action))).scalars())


async def _push_plans(session_factory) -> list[AuroraPlan]:
    async with session_factory() as session:
        query = select(AuroraPlan).where(AuroraPlan.catalog_version == aurora_push.PUSH_CATALOG_VERSION)
        return list((await session.execute(query)).scalars())


def _alerts() -> list[dict]:
    path = aurora_alerts.alerts_file()
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


async def _approved_request(client, session_factory) -> tuple[str, str]:
    user_id, run_id = await _setup(client, session_factory)
    result = await _request(session_factory, user_id, run_id)
    assert result["ok"], result
    return user_id, result["data"]["plan_id"]


# ------------------------------------------------------------------ pedido


async def test_request_only_registers_a_pending_plan_and_never_pushes(client, session_factory, host):
    user_id, run_id = await _setup(client, session_factory)

    result = await _request(session_factory, user_id, run_id)

    assert result["ok"] and result["risk"] == "R2"
    data = result["data"]
    assert data["status"] == "aguardando_aprovacao" and data["branch"] == BRANCH and data["sha"] == SHA[:8]
    assert data["commits_a_frente"] == 3
    host.preview.assert_awaited_once_with(WORKTREE, BRANCH)
    host.push.assert_not_awaited()
    (plan,) = await _push_plans(session_factory)
    assert plan.status == "pending_approval" and plan.id == data["plan_id"]
    assert plan.selection_json["push"] == {"run_id": run_id, "worktree_path": WORKTREE, "branch": BRANCH, "sha": SHA}
    async with session_factory() as session:
        loaded = await aurora_chat_orca.load_plan(session, plan.id)
        assert [(s.action_type, s.sensitive, s.requires_approval) for s in loaded.steps] == [("git.push", True, True)]
        assert loaded.approval.status == "pending"
    assert len(await _audit(session_factory, "aurora.push.requested")) == 1
    assert len(await _audit(session_factory, "aurora.tool.solicitar_push")) == 1


async def test_same_pending_request_is_reused(client, session_factory, host):
    user_id, run_id = await _setup(client, session_factory)

    first = await _request(session_factory, user_id, run_id)
    second = await _request(session_factory, user_id, run_id)

    assert first["data"]["plan_id"] == second["data"]["plan_id"]
    assert len(await _push_plans(session_factory)) == 1


async def test_request_card_shows_exactly_what_is_being_approved(client, session_factory, host):
    user_id, plan_id = await _approved_request(client, session_factory)

    async with session_factory() as session:
        card = await aurora_chat_orca.plan_card(session, plan_id, user_id)

    assert card is not None and card["status"] == "pending_approval"
    assert any(BRANCH in step and SHA[:8] in step for step in card["passos"])


async def test_flag_off_refuses_the_request(client, session_factory, host, monkeypatch):
    user_id, run_id = await _setup(client, session_factory)
    monkeypatch.setattr(get_settings(), "aurora_git_push_enabled", False)

    result = await _request(session_factory, user_id, run_id)

    assert not result["ok"] and "desligado" in result["error"]
    host.preview.assert_not_awaited()
    assert await _push_plans(session_factory) == []


@pytest.mark.parametrize(
    ("project", "branch", "fragment"),
    [
        ({"risk": "restricted"}, BRANCH, "restrito"),
        ({"project_group": "corp"}, BRANCH, "restrito"),
        (None, "main", "main"),
        (None, "master", "main"),
        (None, "feature/x", "aurora"),
        ({"default_branch": BRANCH}, BRANCH, "padrão"),
    ],
)
async def test_restricted_project_and_unsafe_branch_are_refused(
    client, session_factory, host, project, branch, fragment
):
    user_id, run_id = await _setup(client, session_factory, project=project, branch=branch)

    result = await _request(session_factory, user_id, run_id)

    assert not result["ok"] and fragment in result["error"]
    host.preview.assert_not_awaited()
    assert await _push_plans(session_factory) == []


async def test_run_of_another_user_is_not_found(client, session_factory, host):
    user_id, _ = await _setup(client, session_factory)

    result = await _request(session_factory, user_id, "run-que-nao-existe-1234")

    assert not result["ok"] and "run não encontrado" in result["error"]


async def test_host_refusal_is_reported_without_creating_a_plan(client, session_factory, host):
    user_id, run_id = await _setup(client, session_factory)
    host.preview.side_effect = desktop_host.DesktopHostUnavailable("Host agent: Projeto restrito: push recusado.")

    result = await _request(session_factory, user_id, run_id)

    assert not result["ok"] and "restrito" in result["error"]
    assert await _push_plans(session_factory) == []


async def test_downgraded_turn_cannot_request_a_push(client, session_factory, host):
    user_id, run_id = await _setup(client, session_factory)
    async with session_factory() as session:
        ctx = ToolContext(session=session, actor_id=user_id, channel="cockpit", downgraded=True)
        result = await aurora_tools.execute(ctx, "solicitar_push", {"run_id": run_id}, allow_gated=True)

    assert not result["ok"] and "rebaixada" in result["error"]
    host.preview.assert_not_awaited()


async def test_tool_is_not_offered_outside_the_chat(client, session_factory, host):
    user_id, run_id = await _setup(client, session_factory)
    async with session_factory() as session:
        ctx = ToolContext(session=session, actor_id=user_id, channel="cockpit")
        assert "solicitar_push" not in {spec.name for spec in aurora_tools.tool_specs(ctx)}
        assert "solicitar_push" in {spec.name for spec in aurora_tools.tool_specs(ctx, allow_gated=True)}
        result = await aurora_tools.execute(ctx, "solicitar_push", {"run_id": run_id})  # sem allow_gated

    assert not result["ok"]
    host.preview.assert_not_awaited()


@pytest.mark.parametrize("extra", ["force", "branch", "remote", "sha"])
async def test_tool_has_no_argument_for_force_or_other_targets(client, session_factory, host, extra):
    user_id, run_id = await _setup(client, session_factory)
    async with session_factory() as session:
        ctx = ToolContext(session=session, actor_id=user_id, channel="cockpit")
        result = await aurora_tools.execute(ctx, "solicitar_push", {"run_id": run_id, extra: "main"}, allow_gated=True)

    assert not result["ok"] and "desconhecido" in result["error"]
    host.preview.assert_not_awaited()


# --------------------------------------------------------------- decisão


async def test_approving_executes_the_exact_approved_push(client, session_factory, host):
    _, plan_id = await _approved_request(client, session_factory)

    response = await client.post(f"{ORCH}/plans/{plan_id}/decision", json={"decision": "approved"})

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "approved" and body["push_ok"] is True and body["push_reason"] is None
    assert body["run_id"] is None
    host.push.assert_awaited_once_with(worktree_path=WORKTREE, branch=BRANCH, sha=SHA)
    host.dispatch.assert_not_awaited()  # plano de push nunca vira worktree no Orca
    async with session_factory() as session:
        plan = await session.get(AuroraPlan, plan_id)
        assert plan.selection_json["push_result"]["ok"] is True
        assert (await session.execute(select(OrcaRun).where(OrcaRun.plan_id == plan_id))).first() is None
    (executed,) = await _audit(session_factory, "aurora.push.executed")
    assert executed.status == "ok" and executed.metadata_json["sha"] == SHA and executed.metadata_json["exit_code"] == 0
    assert [alert["level"] for alert in _alerts()] == ["info"]


async def test_rejecting_never_pushes(client, session_factory, host):
    _, plan_id = await _approved_request(client, session_factory)

    response = await client.post(f"{ORCH}/plans/{plan_id}/decision", json={"decision": "rejected"})

    assert response.status_code == 200 and response.json()["push_ok"] is None
    host.push.assert_not_awaited()
    assert await _audit(session_factory, "aurora.push.executed") == []


async def test_second_decision_does_not_push_again(client, session_factory, host):
    _, plan_id = await _approved_request(client, session_factory)

    await client.post(f"{ORCH}/plans/{plan_id}/decision", json={"decision": "approved"})
    again = await client.post(f"{ORCH}/plans/{plan_id}/decision", json={"decision": "approved"})

    assert again.status_code == 409
    assert host.push.await_count == 1


async def test_host_failure_keeps_the_approval_and_records_the_error(client, session_factory, host):
    _, plan_id = await _approved_request(client, session_factory)
    host.push.side_effect = desktop_host.DesktopHostUnavailable("Host agent: aprovação inválida (replayed)")

    response = await client.post(f"{ORCH}/plans/{plan_id}/decision", json={"decision": "approved"})

    body = response.json()
    assert response.status_code == 200 and body["status"] == "approved" and body["push_ok"] is False
    assert "replayed" in body["push_reason"]
    (executed,) = await _audit(session_factory, "aurora.push.executed")
    assert executed.status == "error"
    assert [alert["level"] for alert in _alerts()] == ["importante"]


async def test_git_refusal_is_recorded_with_redacted_output(client, session_factory, host):
    _, plan_id = await _approved_request(client, session_factory)
    host.push.side_effect = None
    host.push.return_value = {
        "ok": False,
        "exit_code": 1,
        "output": f"rejected https://u:{FAKE_GH_TOKEN}@example.invalid/r.git \x1b[0m",
    }

    body = (await client.post(f"{ORCH}/plans/{plan_id}/decision", json={"decision": "approved"})).json()

    assert body["push_ok"] is False and "código 1" in body["push_reason"]
    async with session_factory() as session:
        stored = json.dumps((await session.get(AuroraPlan, plan_id)).selection_json)
    assert FAKE_GH_TOKEN not in stored and "\\u001b" not in stored
    assert FAKE_GH_TOKEN not in json.dumps(
        [a.metadata_json for a in await _audit(session_factory, "aurora.push.executed")]
    )
    assert FAKE_GH_TOKEN not in json.dumps(_alerts())


async def test_flag_turned_off_before_approval_does_not_push(client, session_factory, host, monkeypatch):
    _, plan_id = await _approved_request(client, session_factory)
    monkeypatch.setattr(get_settings(), "aurora_git_push_enabled", False)

    body = (await client.post(f"{ORCH}/plans/{plan_id}/decision", json={"decision": "approved"})).json()

    assert body["push_ok"] is False and "desligado" in body["push_reason"]
    host.push.assert_not_awaited()


@pytest.mark.parametrize(
    "tampered",
    [{"branch": "main"}, {"branch": "aurora/x:main"}, {"sha": "xyz"}, {"worktree_path": "relativo"}],
)
async def test_tampered_plan_is_never_executed(client, session_factory, host, tampered):
    _, plan_id = await _approved_request(client, session_factory)
    async with session_factory() as session:
        plan = await session.get(AuroraPlan, plan_id)
        plan.selection_json = {**plan.selection_json, "push": {**plan.selection_json["push"], **tampered}}
        await session.commit()

    body = (await client.post(f"{ORCH}/plans/{plan_id}/decision", json={"decision": "approved"})).json()

    assert body["push_ok"] is False and "inválido" in body["push_reason"]
    host.push.assert_not_awaited()


async def test_plain_plan_with_a_push_key_is_not_a_push_plan(client, session_factory, host):
    """Só o catálogo `git-push` (criado por `solicitar_push`) é tratado como push."""
    await _setup(client, session_factory)
    plan = (
        await client.post(f"{ORCH}/plans", json={"request_text": "Testar cobertura e2e", "project_id": "p-ok"})
    ).json()
    async with session_factory() as session:
        row = await session.get(AuroraPlan, plan["id"])
        row.selection_json = {**row.selection_json, "push": {"branch": "aurora/x"}}
        await session.commit()

    body = (await client.post(f"{ORCH}/plans/{plan['id']}/decision", json={"decision": "approved"})).json()

    assert body["push_ok"] is None
    host.push.assert_not_awaited()
