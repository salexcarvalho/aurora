from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.models import IntegrationAccount, NewsTopic, User
from app.services import agent_telemetry


def _agent(agents, agent_id):
    return next(a for a in agents if a["id"] == agent_id)


async def test_snapshot_empty_state_lists_only_dispatchers(client):
    response = await client.get("/api/autonomous/snapshot")
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    ids = {a["id"] for a in body["agents"]}
    assert ids == {"dispatcher:integration-sync", "dispatcher:briefing", "dispatcher:squad"}
    # Fora do lifespan da app (ASGITransport não roda startup), os dispatchers
    # nunca foram iniciados: o estado real é "error", nunca "ok" inventado.
    assert all(a["state"] == "error" for a in body["agents"])
    assert all(a["run"] is None for a in body["agents"])
    assert body["resumo"] == {"total": 3, "ok": 0, "atencao": 3, "off": 0, "pior": body["resumo"]["pior"]}
    assert body["resumo"]["pior"] in ids


async def test_snapshot_computes_account_and_news_states(client, session_factory):
    now = datetime.now(timezone.utc)
    async with session_factory() as session:
        user_id = (await session.execute(select(User.id))).scalar_one()

        ok_account = IntegrationAccount(
            id="acc-ok",
            user_id=user_id,
            provider="google",
            external_account_id="ext-ok",
            email="ok@example.com",
            display_name="Conta em dia",
            capabilities_json=["mail"],
            scopes_json=[],
            token_ciphertext="x",
            status="connected",
            sync_interval_minutes=10,
            last_sync_at=now - timedelta(minutes=2),
        )
        idle_account = IntegrationAccount(
            id="acc-idle",
            user_id=user_id,
            provider="google",
            external_account_id="ext-idle",
            email="idle@example.com",
            display_name="Conta nova",
            capabilities_json=["calendar"],
            scopes_json=[],
            token_ciphertext="x",
            status="connected",
            sync_interval_minutes=10,
            last_sync_at=None,
        )
        stale_account = IntegrationAccount(
            id="acc-stale",
            user_id=user_id,
            provider="microsoft",
            external_account_id="ext-stale",
            email="stale@example.com",
            display_name="Conta atrasada",
            capabilities_json=["mail", "calendar"],
            scopes_json=[],
            token_ciphertext="x",
            status="connected",
            sync_interval_minutes=10,
            last_sync_at=now - timedelta(minutes=40),
        )
        error_account = IntegrationAccount(
            id="acc-error",
            user_id=user_id,
            provider="google",
            external_account_id="ext-error",
            email="error@example.com",
            display_name="Conta quebrada",
            capabilities_json=["mail"],
            scopes_json=[],
            token_ciphertext="x",
            status="error",
            error_code="internal_error",
            error_message="A sincronização falhou internamente.",
            sync_interval_minutes=10,
            last_sync_at=now - timedelta(minutes=5),
        )
        ok_topic = NewsTopic(
            id="topic-ok",
            user_id=user_id,
            query="tecnologia",
            display_name="Tecnologia",
            enabled=True,
            refresh_interval_minutes=30,
            last_sync_at=now - timedelta(minutes=5),
        )
        off_topic = NewsTopic(
            id="topic-off",
            user_id=user_id,
            query="futebol",
            display_name="Futebol",
            enabled=False,
        )
        session.add_all([ok_account, idle_account, stale_account, error_account, ok_topic, off_topic])
        await session.commit()

    response = await client.get("/api/autonomous/snapshot")
    assert response.status_code == 200
    agents = response.json()["agents"]

    ok = _agent(agents, "integration:acc-ok")
    assert ok["state"] == "ok"
    assert ok["run"] == {"url": "/integrations/accounts/acc-ok/sync", "method": "POST", "body": None}

    idle = _agent(agents, "integration:acc-idle")
    assert idle["state"] == "idle"
    assert idle["last"] is None

    stale = _agent(agents, "integration:acc-stale")
    assert stale["state"] == "stale"

    error = _agent(agents, "integration:acc-error")
    assert error["state"] == "error"
    assert error["detail"] == "A sincronização falhou internamente."

    topic_ok = _agent(agents, "news:topic-ok")
    assert topic_ok["state"] == "ok"
    assert topic_ok["run"]["url"] == "/personal/news/refresh?topic_id=topic-ok"

    topic_off = _agent(agents, "news:topic-off")
    assert topic_off["state"] == "off"
    assert topic_off["run"] is None or topic_off["run"]["url"] == "/personal/news/refresh?topic_id=topic-off"

    resumo = response.json()["resumo"]
    assert resumo["total"] == len(agents)
    # pior tem que ser um dos estados "error" (maior severidade), nunca "ok"
    pior = _agent(agents, resumo["pior"])
    assert pior["state"] == "error"


async def test_account_entry_marks_never_synced_as_idle_not_ok():
    account = IntegrationAccount(
        id="acc-never",
        user_id="u1",
        provider="google",
        external_account_id="ext-never",
        email="n@example.com",
        display_name="Nunca rodou",
        capabilities_json=["mail"],
        scopes_json=[],
        token_ciphertext="x",
        status="connected",
        sync_interval_minutes=10,
        last_sync_at=None,
    )
    entry = agent_telemetry._account_entry(account, datetime.now(timezone.utc))
    assert entry["state"] == "idle"
    assert entry["phase"] is None
