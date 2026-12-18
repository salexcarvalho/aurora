from __future__ import annotations


async def test_memory_crud_and_filters(client, session_factory):
    from app.models import Agent

    async with session_factory() as s:
        s.add(Agent(id="aurora", name="Aurora", role="Orquestrador", color="blue", enabled=True, order=0))
        s.add(Agent(id="pilar", name="Pilar", role="Arquitetura", color="red", enabled=True, order=1))
        await s.commit()

    r = await client.post(
        "/api/memories",
        json={
            "agent_id": "pilar",
            "memory_type": "agent",
            "scope": "agent",
            "content": "Priorizar arquitetura simples e reversível.",
            "tags": ["arquitetura", "decisão"],
            "importance": 5,
        },
    )
    assert r.status_code == 201
    memory = r.json()
    assert memory["agent_id"] == "pilar"
    assert memory["memory_type"] == "agent"
    assert memory["summary"] == "Priorizar arquitetura simples e reversível."
    assert memory["importance"] == 5

    r = await client.post(
        "/api/memories",
        json={
            "scope": "global",
            "content": "Respostas devem ser curtas e acionáveis.",
            "importance": 4,
        },
    )
    assert r.status_code == 201

    r = await client.get("/api/memories?agent_id=pilar&include_global=true")
    assert r.status_code == 200
    assert len(r.json()) == 2

    r = await client.patch(f"/api/memories/{memory['id']}", json={"active": False})
    assert r.status_code == 200
    assert r.json()["active"] is False

    r = await client.get("/api/memories?agent_id=pilar&active=true")
    assert all(item["id"] != memory["id"] for item in r.json())

    r = await client.delete(f"/api/memories/{memory['id']}")
    assert r.status_code == 204


async def test_memory_rejects_unknown_agent(client):
    r = await client.post(
        "/api/memories",
        json={
            "agent_id": "missing-agent",
            "scope": "agent",
            "content": "Isso não deve ser salvo.",
        },
    )
    assert r.status_code == 404


async def test_memory_conclave_api_retrieve_and_compress(client, session_factory):
    from app.models import Agent, AgentMemory
    from app.services.memory_conclave import memory_fingerprint

    async with session_factory() as s:
        s.add(Agent(id="eco", name="Eco", role="Redes Sociais", color="red", enabled=True, order=1))
        fp = memory_fingerprint("Responder curto sobre campanhas sociais.")
        s.add_all(
            [
                AgentMemory(
                    agent_id="eco",
                    memory_type="agent",
                    scope="agent",
                    content="Responder curto sobre campanhas sociais.",
                    summary="Responder curto sobre campanhas sociais.",
                    fingerprint=fp,
                    importance=5,
                    active=True,
                ),
                AgentMemory(
                    agent_id="eco",
                    memory_type="agent",
                    scope="agent",
                    content="Responder curto sobre campanhas sociais.",
                    summary="Responder curto sobre campanhas sociais.",
                    fingerprint=fp,
                    importance=3,
                    active=True,
                ),
            ]
        )
        await s.commit()

    r = await client.post(
        "/api/memories/conclave/retrieve",
        json={"agent_id": "eco", "query": "campanhas sociais", "limit": 4},
    )
    assert r.status_code == 200
    assert any(item["memory_type"] == "agent" for item in r.json())

    r = await client.post("/api/memories/conclave/compress?agent_id=eco")
    assert r.status_code == 200
    assert r.json()["deduplicated"] == 1


async def test_short_term_memory_is_virtual_not_persisted(client):
    r = await client.post(
        "/api/memories",
        json={
            "memory_type": "short_term",
            "scope": "agent",
            "content": "Não persista histórico curto manualmente.",
        },
    )
    assert r.status_code == 422
