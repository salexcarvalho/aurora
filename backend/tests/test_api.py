"""Testes de integração da API com DB SQLite em memória."""

import asyncio


async def test_health(client):
    r = await client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"


async def test_project_crud(client):
    # criar
    r = await client.post("/api/projects", json={"name": "Teste", "priority": "high"})
    assert r.status_code == 201
    pid = r.json()["id"]

    # listar
    r = await client.get("/api/projects")
    assert any(p["name"] == "Teste" for p in r.json())

    # nome duplicado → 409
    r = await client.post("/api/projects", json={"name": "Teste"})
    assert r.status_code == 409

    # atualizar
    r = await client.patch(f"/api/projects/{pid}", json={"status": "planning"})
    assert r.json()["status"] == "planning"

    # deletar
    r = await client.delete(f"/api/projects/{pid}")
    assert r.status_code == 204


async def test_task_crud_and_filter(client):
    await client.post("/api/projects", json={"name": "Proj"})
    r = await client.post("/api/tasks", json={"project_name": "Proj", "title": "T1", "priority": "high"})
    assert r.status_code == 201
    tid = r.json()["id"]

    r = await client.get("/api/tasks?priority=high")
    assert any(t["id"] == tid for t in r.json())

    r = await client.patch(f"/api/tasks/{tid}", json={"status": "done"})
    assert r.json()["status"] == "done"

    r = await client.get("/api/tasks?status=open")
    assert all(t["id"] != tid for t in r.json())


async def test_prompts(client):
    r = await client.post("/api/prompts/codex", json={"contexto": "c", "objetivo": "o"})
    assert r.status_code == 200
    assert "# Contexto" in r.json()["prompt"]

    # contexto obrigatório
    r = await client.post("/api/prompts/codex", json={"objetivo": "o"})
    assert r.status_code == 422


async def test_briefing_full_flow_degraded(client, session_factory, monkeypatch):
    """Modo degradado (forçado) → respostas template. Precisa de agentes seedados."""
    from app.models import Agent, Project
    from app.services import llm

    # Força modo degradado independentemente do .env (engine não chama provider real).
    monkeypatch.setattr(llm, "llm_enabled", lambda: False)

    async with session_factory() as s:
        s.add(Project(name="InfraVision", priority="high", status="active"))
        for i, (aid, name) in enumerate(
            [("aurora", "Aurora"), ("bussola", "Bússola"), ("pilar", "Pilar")]
        ):
            s.add(Agent(id=aid, name=name, role="Papel", color="blue", enabled=True, order=i))
        await s.commit()

    r = await client.post("/api/briefing/run", json={"command": "olá"})
    assert r.status_code == 202
    bid = r.json()["briefing_id"]

    # a orquestração roda em background task; aguarda completar
    for _ in range(50):
        await asyncio.sleep(0.1)
        snap = (await client.get(f"/api/briefing/{bid}")).json()
        if snap["status"] in ("completed", "error"):
            break
    assert snap["status"] == "completed"
    # aurora (order 0) não entra como mensagem; bussola e pilar sim
    assert len(snap["messages"]) == 2
    assert snap["consolidation"]
    assert snap["report_id"]


async def test_briefing_target_agent_only(client, session_factory, monkeypatch):
    from app.models import Agent
    from app.services import llm

    monkeypatch.setattr(llm, "llm_enabled", lambda: False)

    async with session_factory() as s:
        for i, (aid, name) in enumerate(
            [("aurora", "Aurora"), ("bussola", "Bússola"), ("eco", "Eco")]
        ):
            s.add(Agent(id=aid, name=name, role="Papel", color="blue", enabled=True, order=i))
        await s.commit()

    r = await client.post(
        "/api/briefing/run",
        json={"command": "Eco, o que voce tem para fazer?", "target_agent_id": "eco"},
    )
    assert r.status_code == 202
    bid = r.json()["briefing_id"]

    for _ in range(50):
        await asyncio.sleep(0.1)
        snap = (await client.get(f"/api/briefing/{bid}")).json()
        if snap["status"] in ("completed", "error"):
            break
    assert snap["status"] == "completed"
    assert [m["agent_id"] for m in snap["messages"]] == ["eco"]
    assert snap["consolidation"] is None
