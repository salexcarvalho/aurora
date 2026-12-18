from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.models import Agent, AgentMemory, Project, Task
from app.services import memory_conclave
from app.services.agent_registry import DayContext


async def test_conclave_retrieves_contextual_tiers_and_tracks_access(session_factory):
    async with session_factory() as s:
        agent = Agent(
            id="eco",
            name="Eco",
            role="Redes Sociais",
            color="red",
            enabled=True,
            order=1,
        )
        project = Project(name="Campanha Daily", priority="high", status="active")
        s.add_all([agent, project])
        await s.flush()
        await memory_conclave.upsert_memory(
            s,
            memory_type="agent",
            agent_id=agent.id,
            content="Eco deve priorizar publicações curtas da campanha Daily.",
            tags=["social", "daily"],
            importance=5,
        )
        await memory_conclave.upsert_memory(
            s,
            memory_type="project",
            project_id=project.id,
            content="Campanha Daily tem foco em conteúdo de redes sociais e teaser.",
            tags=["daily"],
            importance=4,
        )
        await memory_conclave.upsert_memory(
            s,
            memory_type="user",
            user_id="user-1",
            scope="user",
            content="Usuário prefere respostas concisas e com próximo passo claro.",
            importance=4,
        )
        await s.commit()

        ctx = DayContext(
            today="2026-06-10",
            projects=[{"id": project.id, "name": project.name, "priority": "high", "status": "active"}],
            open_tasks=[
                {
                    "title": "Postar teaser da campanha Daily",
                    "description": "Criar legenda curta para redes sociais",
                    "priority": "high",
                    "project_name": project.name,
                    "project_id": project.id,
                    "assignee_agent_id": agent.id,
                }
            ],
        )
        memories = await memory_conclave.retrieve_for_agent(
            s,
            agent=agent,
            ctx=ctx,
            command="Eco, o que temos da campanha Daily?",
            history=[{"role": "user", "text": "Ontem combinamos resposta curta."}],
            user_id="user-1",
            limit=6,
        )

        types = {memory["memory_type"] for memory in memories}
        assert {"short_term", "working", "agent", "project", "user"} <= types
        assert memories[0]["score"] >= memories[-1]["score"]

        rows = (await s.execute(select(AgentMemory))).scalars().all()
        assert any(row.access_count > 0 for row in rows)


async def test_conclave_upsert_and_compression_deduplicate(session_factory):
    async with session_factory() as s:
        s.add(Agent(id="pilar", name="Pilar", role="Arquitetura", color="red", enabled=True, order=1))
        await s.flush()
        first = await memory_conclave.upsert_memory(
            s,
            memory_type="agent",
            agent_id="pilar",
            content="Priorizar arquitetura simples. Priorizar arquitetura simples.",
            tags=["arquitetura"],
            importance=3,
        )
        second = await memory_conclave.upsert_memory(
            s,
            memory_type="agent",
            agent_id="pilar",
            content="Priorizar arquitetura simples. Priorizar arquitetura simples.",
            tags=["decisao"],
            importance=5,
        )
        await s.commit()
        assert first.id == second.id
        assert second.importance == 5
        assert second.summary == "Priorizar arquitetura simples."
        assert set(second.tags) == {"arquitetura", "decisao"}

        duplicate = AgentMemory(
            agent_id="pilar",
            memory_type="agent",
            scope="agent",
            content="Priorizar arquitetura simples.",
            summary="Priorizar arquitetura simples.",
            fingerprint=memory_conclave.memory_fingerprint("Priorizar arquitetura simples."),
            tags=["duplicada"],
            importance=2,
        )
        s.add(duplicate)
        await s.commit()

        stats = await memory_conclave.compress_existing(s, agent_id="pilar")
        await s.commit()
        assert stats["deduplicated"] == 1

        active = (
            (
                await s.execute(
                    select(AgentMemory).where(
                        AgentMemory.agent_id == "pilar",
                        AgentMemory.active.is_(True),
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(active) == 1


async def test_task_and_project_formation_create_memory_records(session_factory):
    async with session_factory() as s:
        s.add(Agent(id="bussola", name="Bússola", role="Prioridades", color="blue", enabled=True, order=1))
        project = Project(name="Operação Dia", priority="high", status="active", next_action="Priorizar tarefas")
        s.add(project)
        await s.flush()
        task = Task(
            title="Organizar prioridades críticas",
            description="Separar somente tarefas do Bússola",
            priority="high",
            status="open",
            project_id=project.id,
            project_name=project.name,
            assignee_agent_id="bussola",
        )
        s.add(task)
        await s.flush()

        await memory_conclave.record_project_memory(s, project, user_id="user-1")
        await memory_conclave.record_task_memory(s, task, user_id="user-1")
        await s.commit()

        rows = (await s.execute(select(AgentMemory))).scalars().all()
        assert {row.memory_type for row in rows} >= {"project", "agent", "working"}
        assert any(row.source_type == "task" and row.agent_id == "bussola" for row in rows)
        assert any(row.project_id == project.id for row in rows)


async def test_compress_deactivates_expired_and_orphaned_memories(session_factory):
    async with session_factory() as s:
        s.add(Agent(id="acervo", name="Acervo", role="Memória", color="green", enabled=True, order=1))
        s.add_all(
            [
                AgentMemory(
                    agent_id="acervo",
                    memory_type="agent",
                    scope="agent",
                    content="Memória expirada não deve entrar no contexto.",
                    summary="Memória expirada não deve entrar no contexto.",
                    active=True,
                    expires_at=datetime.now(timezone.utc) - timedelta(minutes=1),
                ),
                AgentMemory(
                    agent_id="acervo",
                    memory_type="agent",
                    scope="agent",
                    content="Memória de tarefa removida deve ser desativada.",
                    summary="Memória de tarefa removida deve ser desativada.",
                    active=True,
                    source_type="task",
                    source_id="missing-task",
                ),
            ]
        )
        await s.commit()

        stats = await memory_conclave.compress_existing(s, agent_id="acervo")
        await s.commit()

        assert stats["expired"] == 1
        assert stats["orphaned"] == 1
        active = (
            (
                await s.execute(
                    select(AgentMemory).where(
                        AgentMemory.agent_id == "acervo",
                        AgentMemory.active.is_(True),
                    )
                )
            )
            .scalars()
            .all()
        )
        assert active == []
