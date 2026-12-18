"""Testes da rodada coletiva de feedback (mode=feedback) do briefing."""

import asyncio
from datetime import date

from app.models import Agent, Task


async def _seed_agents(session_factory, *, with_disabled=True):
    async with session_factory() as s:
        s.add(Agent(id="aurora", name="Aurora", role="Orquestrador", color="blue", enabled=True, order=0))
        s.add(
            Agent(
                id="atlas", name="Atlas", role="Projetos", color="blue-red", enabled=True, order=1
            )
        )
        s.add(Agent(id="acervo", name="Acervo", role="Dados", color="violet", enabled=True, order=2))
        s.add(Agent(id="eco", name="Eco", role="Redes", color="red-blue", enabled=True, order=3))
        if with_disabled:
            s.add(Agent(id="crivo", name="Crivo", role="Infra", color="green", enabled=False, order=4))
        await s.commit()


async def _run_feedback(client, command="Aurora, iniciar agentes e fornecer feedback"):
    r = await client.post("/api/briefing/run", json={"command": command, "mode": "feedback"})
    assert r.status_code == 202
    bid = r.json()["briefing_id"]
    snap = None
    for _ in range(50):
        await asyncio.sleep(0.1)
        snap = (await client.get(f"/api/briefing/{bid}")).json()
        if snap["status"] in ("completed", "error"):
            break
    return snap


async def test_feedback_round_all_enabled_agents_in_order(client, session_factory, monkeypatch):
    from app.services import llm

    monkeypatch.setattr(llm, "llm_enabled", lambda: False)
    await _seed_agents(session_factory)

    snap = await _run_feedback(client)
    assert snap["status"] == "completed"
    # todos os habilitados (order > 0), em ordem determinística; desabilitado fora;
    # cada agente exatamente uma vez; aurora não fala como agente
    assert [m["agent_id"] for m in snap["messages"]] == [
        "atlas",
        "acervo",
        "eco",
    ]
    # rodada de feedback não tem consolidação (Aurora não fala pelos agentes)
    assert snap["consolidation"] is None


async def test_feedback_round_each_agent_reports_only_own_tasks(client, session_factory, monkeypatch):
    from app.services import llm

    monkeypatch.setattr(llm, "llm_enabled", lambda: False)
    await _seed_agents(session_factory)
    async with session_factory() as s:
        s.add(
            Task(
                title="Publicar release",
                priority="high",
                status="open",
                assignee_agent_id="eco",
                start_date=date.today(),
                end_date=date.today(),
            )
        )
        await s.commit()

    snap = await _run_feedback(client)
    assert snap["status"] == "completed"
    by_agent = {m["agent_id"]: m for m in snap["messages"]}

    # O Chief Agent roteia a rodada para quem tem tarefa atribuída; os demais
    # ficam em silêncio em vez de narrar que não têm nada.
    assert list(by_agent) == ["eco"]
    assert "Publicar release" in by_agent["eco"]["summary"]


async def test_feedback_round_continues_after_agent_failure(client, session_factory, monkeypatch):
    from app.services import agent_registry, llm

    monkeypatch.setattr(llm, "llm_enabled", lambda: False)
    await _seed_agents(session_factory)

    original = agent_registry.run_agent

    async def flaky_run_agent(**kwargs):
        if kwargs["agent_id"] == "acervo":
            raise RuntimeError("explosão no turno do Acervo")
        return await original(**kwargs)

    monkeypatch.setattr(agent_registry, "run_agent", flaky_run_agent)

    snap = await _run_feedback(client)
    # falha isolada não cancela a rodada: todos os turnos acontecem
    assert snap["status"] == "completed"
    by_agent = {m["agent_id"]: m for m in snap["messages"]}
    assert set(by_agent) == {"atlas", "acervo", "eco"}
    # agente com falha informa erro de consulta, sem inventar status
    assert by_agent["acervo"]["status"] == "Pendente"
    assert "não foi possível" in by_agent["acervo"]["summary"].lower()
    # demais agentes seguem normais
    assert by_agent["eco"]["status"] != "Pendente"


async def test_feedback_round_error_log_has_no_task_content(client, session_factory, monkeypatch, caplog):
    from app.services import agent_registry, llm

    monkeypatch.setattr(llm, "llm_enabled", lambda: False)
    await _seed_agents(session_factory, with_disabled=False)

    async def failing_run_agent(**kwargs):
        raise RuntimeError("token=SEGREDO-NUNCA-LOGAR")

    monkeypatch.setattr(agent_registry, "run_agent", failing_run_agent)

    with caplog.at_level("WARNING", logger="app.services.briefing"):
        snap = await _run_feedback(client)

    assert snap["status"] == "completed"
    # log registra o tipo do erro, nunca a mensagem (que pode conter dado sensível)
    assert "SEGREDO-NUNCA-LOGAR" not in caplog.text
    assert "RuntimeError" in caplog.text


async def test_full_mode_still_consolidates(client, session_factory, monkeypatch):
    """Regressão: protocolo completo continua com consolidação."""
    from app.services import llm

    monkeypatch.setattr(llm, "llm_enabled", lambda: False)
    await _seed_agents(session_factory)

    r = await client.post("/api/briefing/run", json={"command": "bom dia"})
    bid = r.json()["briefing_id"]
    snap = None
    for _ in range(50):
        await asyncio.sleep(0.1)
        snap = (await client.get(f"/api/briefing/{bid}")).json()
        if snap["status"] in ("completed", "error"):
            break
    assert snap["status"] == "completed"
    assert snap["consolidation"]


# ---- Modo chat (conversa direcionada, sem relatório de tarefas) ----
async def test_chat_mode_does_not_answer_with_task_status(client, session_factory, monkeypatch):
    """Cenário 2: pedido operacional/conversa não recebe status de tarefas."""
    from app.services import llm

    monkeypatch.setattr(llm, "llm_enabled", lambda: False)
    await _seed_agents(session_factory, with_disabled=False)

    r = await client.post(
        "/api/briefing/run",
        json={
            "command": "abra o navegador e acesse o google",
            "target_agent_id": "atlas",
            "mode": "chat",
            "history": [{"role": "agent", "text": "Não tenho tarefa específica agora."}],
        },
    )
    assert r.status_code == 202
    bid = r.json()["briefing_id"]
    snap = None
    for _ in range(50):
        await asyncio.sleep(0.1)
        snap = (await client.get(f"/api/briefing/{bid}")).json()
        if snap["status"] in ("completed", "error"):
            break

    assert snap["status"] == "completed"
    assert [m["agent_id"] for m in snap["messages"]] == ["atlas"]
    summary = snap["messages"][0]["summary"].lower()
    # não repete o status de tarefas que ninguém pediu
    assert "não tenho tarefa" not in summary
    assert "tarefa" not in summary
    assert snap["consolidation"] is None


async def test_chat_history_reaches_agent_prompt(client, session_factory, monkeypatch):
    from app.services import agent_registry, llm

    monkeypatch.setattr(llm, "llm_enabled", lambda: False)
    await _seed_agents(session_factory, with_disabled=False)

    received = {}
    original = agent_registry.run_agent

    async def spying_run_agent(**kwargs):
        received.update(kwargs)
        return await original(**kwargs)

    monkeypatch.setattr(agent_registry, "run_agent", spying_run_agent)

    r = await client.post(
        "/api/briefing/run",
        json={
            "command": "e agora?",
            "target_agent_id": "acervo",
            "mode": "chat",
            "history": [{"role": "user", "text": "abra o google"}],
        },
    )
    bid = r.json()["briefing_id"]
    for _ in range(50):
        await asyncio.sleep(0.1)
        snap = (await client.get(f"/api/briefing/{bid}")).json()
        if snap["status"] in ("completed", "error"):
            break

    assert received["chat"] is True
    assert received["history"] == [{"role": "user", "text": "abra o google"}]


async def test_status_request_requeries_tasks(client, session_factory, monkeypatch):
    """Cenário 4: novo pedido de status consulta a fonte oficial novamente."""
    from datetime import date

    from app.services import llm

    monkeypatch.setattr(llm, "llm_enabled", lambda: False)
    await _seed_agents(session_factory, with_disabled=False)

    async def run_status():
        r = await client.post(
            "/api/briefing/run",
            json={"command": "minhas tarefas", "target_agent_id": "eco", "mode": "full"},
        )
        bid = r.json()["briefing_id"]
        snap = None
        for _ in range(50):
            await asyncio.sleep(0.1)
            snap = (await client.get(f"/api/briefing/{bid}")).json()
            if snap["status"] in ("completed", "error"):
                break
        return snap["messages"][0]["summary"]

    first = await run_status()
    assert "não possuo nada para acrescentar" in first.lower()

    # estado muda: nova tarefa atribuída
    async with session_factory() as s:
        s.add(
            Task(
                title="Nova missão",
                priority="high",
                status="open",
                assignee_agent_id="eco",
                start_date=date.today(),
                end_date=date.today(),
            )
        )
        await s.commit()

    second = await run_status()
    # fonte consultada de novo: resposta reflete o estado atual, não a antiga
    assert "Nova missão" in second
