from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select

from app.models import Agent, SquadRun, SquadStepRun, User
from app.services import squad_jobs, squad_registry


async def _seed_agents(session, definition_id: str) -> None:
    definition = squad_registry.get_squad(definition_id)
    session.add_all(
        [
            Agent(
                id=agent_id,
                name=agent_id.replace("-", " ").title(),
                role="Especialista",
                color="cyan",
                enabled=True,
                order=index,
                system_prompt="Analise somente o objetivo informado.",
            )
            for index, agent_id in enumerate(definition.agent_ids)
        ]
    )
    await session.commit()


async def test_catalog_and_create_run(client, session_factory, monkeypatch):
    submitted: list[str] = []
    monkeypatch.setattr(squad_jobs.dispatcher, "submit", submitted.append)
    async with session_factory() as session:
        await _seed_agents(session, "web-ux-council")

    catalog = await client.get("/api/squads/definitions")
    assert catalog.status_code == 200
    assert len(catalog.json()) == 3

    response = await client.post(
        "/api/squads/runs",
        json={
            "definition_id": "web-ux-council",
            "objective": "Revisar a hierarquia e a acessibilidade do painel principal.",
        },
    )
    assert response.status_code == 202
    run_id = response.json()["run_id"]
    assert submitted == [run_id]

    detail = await client.get(f"/api/squads/runs/{run_id}")
    assert detail.status_code == 200
    payload = detail.json()
    assert payload["definition_name"] == "Conselho Web/UX"
    assert payload["status"] == "queued"
    assert [step["agent_id"] for step in payload["steps"]] == ["lume", "pilar", "crivo"]
    assert payload["events"][0]["event_type"] == "queued"


async def test_create_rejects_missing_agent(client, session_factory, monkeypatch):
    monkeypatch.setattr(squad_jobs.dispatcher, "submit", lambda _run_id: None)
    async with session_factory() as session:
        definition = squad_registry.get_squad("web-ux-council")
        session.add(
            Agent(
                id=definition.agent_ids[0],
                name="Lume",
                role="UX",
                color="cyan",
                enabled=True,
                order=0,
            )
        )
        await session.commit()

    response = await client.post(
        "/api/squads/runs",
        json={"definition_id": "web-ux-council", "objective": "Avaliar esta interface."},
    )
    assert response.status_code == 409
    assert "Agentes indisponíveis" in response.json()["detail"]


async def test_approve_retry_and_cancel_are_state_guarded(client, session_factory, monkeypatch):
    submitted: list[str] = []
    monkeypatch.setattr(squad_jobs.dispatcher, "submit", submitted.append)
    async with session_factory() as session:
        user = (await session.execute(select(User))).scalars().first()
        run = SquadRun(
            user_id=user.id,
            definition_id="web-ux-council",
            definition_version=1,
            objective="Validar estados do workflow.",
            status="waiting_approval",
            total_steps=3,
            max_output_tokens=2400,
            current_step=1,
            pending_checkpoint="ux-diagnosis",
            checkpoint_payload_json={"summary": "Direção proposta"},
        )
        session.add(run)
        await session.flush()
        session.add_all(
            [
                SquadStepRun(
                    run_id=run.id,
                    step_id="ux-diagnosis",
                    sequence=0,
                    title="Diagnóstico",
                    agent_id=None,
                    status="completed",
                    checkpoint_after=True,
                ),
                SquadStepRun(
                    run_id=run.id,
                    step_id="architecture",
                    sequence=1,
                    title="Arquitetura",
                    agent_id=None,
                    status="pending",
                ),
                SquadStepRun(
                    run_id=run.id,
                    step_id="quality",
                    sequence=2,
                    title="Qualidade",
                    agent_id=None,
                    status="pending",
                ),
            ]
        )
        await session.commit()
        run_id = run.id

    approved = await client.post(f"/api/squads/runs/{run_id}/approve", json={"note": "Aprovado"})
    assert approved.status_code == 202
    assert approved.json()["status"] == "queued"
    assert submitted == [run_id]
    async with session_factory() as session:
        approved_step = (
            await session.execute(
                select(SquadStepRun).where(
                    SquadStepRun.run_id == run_id,
                    SquadStepRun.sequence == 0,
                )
            )
        ).scalar_one()
        assert approved_step.output_json["approval_note"] == "Aprovado"

    invalid_approval = await client.post(f"/api/squads/runs/{run_id}/approve", json={})
    assert invalid_approval.status_code == 409

    async with session_factory() as session:
        run = await session.get(SquadRun, run_id)
        run.status = "error"
        run.error_type = "timeout"
        step = (
            await session.execute(
                select(SquadStepRun).where(
                    SquadStepRun.run_id == run_id,
                    SquadStepRun.sequence == 1,
                )
            )
        ).scalar_one()
        step.status = "error"
        step.error_type = "timeout"
        step.finished_at = datetime.now(timezone.utc)
        await session.commit()

    retried = await client.post(f"/api/squads/runs/{run_id}/retry")
    assert retried.status_code == 202
    assert submitted == [run_id, run_id]

    cancelled = await client.post(f"/api/squads/runs/{run_id}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    repeated = await client.post(f"/api/squads/runs/{run_id}/cancel")
    assert repeated.status_code == 409


async def test_dispatcher_is_alive_reflects_supervisor_lifecycle():
    dispatcher = squad_jobs.SquadDispatcher()
    assert dispatcher.is_alive() is False
    await dispatcher.start()
    assert dispatcher.is_alive() is True
    await dispatcher.stop()
    assert dispatcher.is_alive() is False
