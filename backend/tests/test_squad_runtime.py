from __future__ import annotations

from sqlalchemy import func, select

from app.models import Agent, SquadArtifact, SquadRun, SquadStepRun
from app.services import agent_registry, agent_runtime, auth, squad_registry, squad_runtime


async def test_runtime_stops_at_checkpoint_and_resumes(session_factory, monkeypatch):
    definition = squad_registry.get_squad("web-ux-council")
    async with session_factory() as session:
        user = await auth.create_owner(session, "squad@example.com", "strong-password", "Squad Owner")
        session.add_all(
            [
                Agent(
                    id=agent_id,
                    name=agent_id.title(),
                    role="Especialista",
                    color="cyan",
                    enabled=True,
                    order=index,
                    system_prompt="Analise o objetivo com dados disponíveis.",
                )
                for index, agent_id in enumerate(definition.agent_ids)
            ]
        )
        run = SquadRun(
            user_id=user.id,
            definition_id=definition.id,
            definition_version=definition.version,
            objective="Avaliar a experiência do Command Center.",
            status="queued",
            total_steps=len(definition.steps),
            max_output_tokens=definition.max_output_tokens,
        )
        session.add(run)
        await session.flush()
        session.add_all(
            [
                SquadStepRun(
                    run_id=run.id,
                    step_id=step.id,
                    sequence=index,
                    title=step.title,
                    agent_id=step.agent_id,
                    max_attempts=step.max_attempts,
                    checkpoint_after=step.checkpoint_after,
                )
                for index, step in enumerate(definition.steps)
            ]
        )
        await session.commit()
        run_id = run.id

    calls: list[str] = []

    async def fake_run_agent(**kwargs):
        calls.append(kwargs["agent_id"])
        assert kwargs["tool_context"] == ""
        assert "não publique" in kwargs["command"].lower()
        return agent_registry.AgentResult(
            kwargs["agent_id"],
            "OK",
            f"Análise validada por {kwargs['agent_id']} com evidências do contexto.",
            ["Registrar os critérios de aceitação"],
        )

    monkeypatch.setattr(agent_registry, "run_agent", fake_run_agent)
    monkeypatch.setattr(
        agent_runtime,
        "validate_result",
        lambda _result: agent_runtime.ValidationResult(True, False, "válido"),
    )

    await squad_runtime.run_squad(run_id, worker_id="worker-one")

    async with session_factory() as session:
        run = await session.get(SquadRun, run_id)
        first = (
            await session.execute(
                select(SquadStepRun).where(
                    SquadStepRun.run_id == run_id,
                    SquadStepRun.sequence == 0,
                )
            )
        ).scalar_one()
        assert run.status == "waiting_approval"
        assert run.current_step == 1
        assert first.status == "completed"
        assert first.attempt_count == 1
        assert first.approved_at is None
        first.approved_at = squad_runtime._now()
        first.approved_by_user_id = run.user_id
        run.status = "queued"
        run.pending_checkpoint = None
        run.checkpoint_payload_json = {}
        await session.commit()

    await squad_runtime.run_squad(run_id, worker_id="worker-two")

    async with session_factory() as session:
        run = await session.get(SquadRun, run_id)
        statuses = list(
            (
                await session.execute(
                    select(SquadStepRun.status).where(SquadStepRun.run_id == run_id).order_by(SquadStepRun.sequence)
                )
            ).scalars()
        )
        artifact_count = await session.scalar(
            select(func.count(SquadArtifact.id)).where(SquadArtifact.run_id == run_id)
        )
        assert run.status == "completed"
        assert run.current_step == 3
        assert statuses == ["completed", "completed", "completed"]
        assert artifact_count == 3
        assert calls == ["lume", "pilar", "crivo"]
