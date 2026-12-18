"""Aprovações V5: TTL por tipo, nonce de uso único persistido, auditoria de reuso/expiração."""

from __future__ import annotations

import json

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

import app.db as db_module
from app.config import get_settings
from app.host_agent import app as agent_app
from app.models import ApprovalNonce, AuditLog
from app.services import approval_token, desktop_host

SECRET = "approval-secret-" + "z" * 32
STATIC = "static-token-" + "t" * 32
PAYLOAD = {"path": "/host/run-agent", "body": {"prompt": "x", "cwd": "/p"}}
RUN_BODY = {"prompt": "x", "cwd": "/p", "agent": "claude", "timeout": 900.0}


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("HOST_AGENT_APPROVAL_SECRET", SECRET)
    monkeypatch.setenv("DESKTOP_HOST_AGENT_TOKEN", STATIC)
    approval_token.reset_replay_cache()


async def _audit(session, action: str) -> list[AuditLog]:
    return list((await session.execute(select(AuditLog).where(AuditLog.action == action))).scalars())


def _claims(token: str) -> dict:
    return json.loads(approval_token._unb64(token.partition(".")[0]))


def test_default_ttl_is_30_minutes_for_plans_and_5_for_host_actions():
    assert approval_token.default_ttl("plan") == 1800
    assert approval_token.default_ttl("plan.execute") == 1800
    assert approval_token.default_ttl("run-agent") == 300
    assert approval_token.default_ttl("planetario") == 300
    plan = _claims(approval_token.issue("plan.execute", PAYLOAD, now=1_000.0))
    host = _claims(approval_token.issue("run-agent", PAYLOAD, now=1_000.0))
    assert plan["e"] - 1_000 == 1800 and host["e"] - 1_000 == 300


def test_explicit_ttl_still_wins():
    assert _claims(approval_token.issue("plan.execute", PAYLOAD, ttl=60, now=1_000.0))["e"] == 1_060


async def test_persisted_verify_consumes_nonce_once(session_factory):
    token = approval_token.issue("run-agent", PAYLOAD)
    async with session_factory() as session:
        await approval_token.verify_persisted(token, "run-agent", PAYLOAD, session=session)
        row = (await session.execute(select(ApprovalNonce))).scalar_one()
        assert row.nonce == _claims(token)["n"] and row.action == "run-agent"
        assert row.payload_hash == approval_token.payload_hash(PAYLOAD) and row.consumed_at is not None
        assert len(await _audit(session, "aurora.approval.consumed")) == 1


async def test_reuse_after_restart_is_denied_and_audited(session_factory):
    token = approval_token.issue("run-agent", PAYLOAD)
    async with session_factory() as session:
        await approval_token.verify_persisted(token, "run-agent", PAYLOAD, session=session)
    approval_token.reset_replay_cache()  # simula reinício: a memória some, o Postgres não
    async with session_factory() as session:
        with pytest.raises(approval_token.ApprovalError) as err:
            await approval_token.verify_persisted(token, "run-agent", PAYLOAD, session=session)
        assert err.value.code == "replayed"
        denied = await _audit(session, "aurora.approval.denied")
        assert len(denied) == 1 and denied[0].metadata_json == {"code": "replayed", "action": "run-agent"}
        assert (await session.execute(select(func.count()).select_from(ApprovalNonce))).scalar_one() == 1


async def test_expired_is_denied_audited_and_does_not_persist(session_factory):
    token = approval_token.issue("run-agent", PAYLOAD, now=1_000.0)
    async with session_factory() as session:
        with pytest.raises(approval_token.ApprovalError) as err:
            await approval_token.verify_persisted(token, "run-agent", PAYLOAD, session=session, now=1_000.0 + 301)
        assert err.value.code == "expired"
        denied = await _audit(session, "aurora.approval.denied")
        assert [row.metadata_json["code"] for row in denied] == ["expired"]
        assert (await session.execute(select(func.count()).select_from(ApprovalNonce))).scalar_one() == 0


async def test_wrong_payload_does_not_burn_the_persisted_nonce(session_factory):
    token = approval_token.issue("run-agent", PAYLOAD)
    async with session_factory() as session:
        with pytest.raises(approval_token.ApprovalError):
            await approval_token.verify_persisted(token, "run-agent", {"path": "/outro"}, session=session)
        await approval_token.verify_persisted(token, "run-agent", PAYLOAD, session=session)


async def test_plan_approval_is_valid_for_29_minutes_but_not_31(session_factory):
    token = approval_token.issue("plan.execute", PAYLOAD, now=1_000.0)
    async with session_factory() as session:
        await approval_token.verify_persisted(token, "plan.execute", PAYLOAD, session=session, now=1_000.0 + 29 * 60)
        late = approval_token.issue("plan.execute", PAYLOAD, now=1_000.0)
        with pytest.raises(approval_token.ApprovalError) as err:
            await approval_token.verify_persisted(late, "plan.execute", PAYLOAD, session=session, now=1_000.0 + 31 * 60)
        assert err.value.code == "expired"


async def test_audit_never_contains_the_token_or_secret(session_factory):
    token = approval_token.issue("run-agent", PAYLOAD, now=1_000.0)
    async with session_factory() as session:
        with pytest.raises(approval_token.ApprovalError):
            await approval_token.verify_persisted(token, "run-agent", PAYLOAD, session=session, now=9_999_999.0)
        dump = json.dumps([row.metadata_json for row in (await session.execute(select(AuditLog))).scalars()])
        assert token not in dump and SECRET not in dump and token.partition(".")[2] not in dump


async def test_without_session_falls_back_to_memory_replay():
    token = approval_token.issue("run-agent", PAYLOAD)
    await approval_token.verify_persisted(token, "run-agent", PAYLOAD)
    with pytest.raises(approval_token.ApprovalError) as err:
        await approval_token.verify_persisted(token, "run-agent", PAYLOAD)
    assert err.value.code == "replayed"


async def test_database_failure_degrades_to_memory_and_never_raises(session_factory):
    class BrokenSession:
        def add(self, _row):
            return None

        async def execute(self, *_args, **_kwargs):
            raise ConnectionRefusedError("banco fora")

        async def commit(self):
            raise ConnectionRefusedError("banco fora")

        async def rollback(self):
            return None

    token = approval_token.issue("run-agent", PAYLOAD)
    await approval_token.verify_persisted(token, "run-agent", PAYLOAD, session=BrokenSession())
    with pytest.raises(approval_token.ApprovalError) as err:
        await approval_token.verify_persisted(token, "run-agent", PAYLOAD, session=BrokenSession())
    assert err.value.code == "replayed"


async def test_not_configured_is_not_audited_as_denial(session_factory, monkeypatch):
    token = approval_token.issue("run-agent", PAYLOAD)
    monkeypatch.delenv("HOST_AGENT_APPROVAL_SECRET")
    async with session_factory() as session:
        with pytest.raises(approval_token.ApprovalNotConfigured):
            await approval_token.verify_persisted(token, "run-agent", PAYLOAD, session=session)
        assert await _audit(session, "aurora.approval.denied") == []


def test_sync_verify_stays_backward_compatible():
    token = approval_token.issue("run-agent", PAYLOAD)
    approval_token.verify(token, "run-agent", PAYLOAD)
    with pytest.raises(approval_token.ApprovalError):
        approval_token.verify(token, "run-agent", PAYLOAD)


# ------------------------------------------------- host agent com persistência


async def test_host_agent_uses_persisted_nonce_when_enabled(session_factory, monkeypatch):
    monkeypatch.setattr(get_settings(), "approval_nonce_persist", True)
    monkeypatch.setattr(db_module, "SessionLocal", session_factory)

    async def fake_run(**_kwargs):
        return {"status": "ok"}

    monkeypatch.setattr(desktop_host, "run_agent_headless", fake_run)
    token = approval_token.issue("run-agent", desktop_host.approval_payload("/host/run-agent", RUN_BODY))
    headers = {"X-Host-Agent-Token": STATIC, approval_token.APPROVAL_HEADER: token}
    async with AsyncClient(transport=ASGITransport(app=agent_app), base_url="http://agent") as client:
        assert (await client.post("/host/run-agent", json=RUN_BODY, headers=headers)).status_code == 200
        approval_token.reset_replay_cache()  # reinício do host agent
        assert (await client.post("/host/run-agent", json=RUN_BODY, headers=headers)).status_code == 403
    async with session_factory() as session:
        assert (await session.execute(select(func.count()).select_from(ApprovalNonce))).scalar_one() == 1
        assert [row.metadata_json["code"] for row in await _audit(session, "aurora.approval.denied")] == ["replayed"]
