from __future__ import annotations

from datetime import date

from sqlalchemy import select

from app.models import Agent, AgentMemory, Project, Task
from app.services import memory_conclave, obsidian_kb


def _use_tmp_vault(monkeypatch, tmp_path):
    monkeypatch.setattr(obsidian_kb.settings, "obsidian_vault_dir", str(tmp_path / "vault"))
    return tmp_path / "vault"


def test_vault_structure_note_backlink_and_summary(monkeypatch, tmp_path):
    vault = _use_tmp_vault(monkeypatch, tmp_path)

    status = obsidian_kb.vault_status()
    assert status["path"] == str(vault)
    for folder in obsidian_kb.FOLDERS:
        assert (vault / folder).is_dir()

    source = obsidian_kb.create_note(
        kind="Knowledge",
        title="Playbook de Atendimento",
        body="Passo um. Passo dois. Passo dois.",
        metadata={"tags": ["playbook"]},
    )
    target = obsidian_kb.create_note(
        kind="Agents",
        title="Bússola",
        body="Agente de prioridades.",
        metadata={"agent_id": "bussola"},
    )
    linked = obsidian_kb.add_backlink(source.path, target.path, "Responsável")

    assert "[[Agents/" in linked.body
    assert "Responsável" in linked.body
    assert linked.summary

    found = obsidian_kb.search_notes(query="atendimento", kind="Knowledge")
    assert found[0]["path"] == source.path


async def test_sync_all_exports_entities_and_is_idempotent(monkeypatch, tmp_path, session_factory):
    _use_tmp_vault(monkeypatch, tmp_path)
    async with session_factory() as s:
        agent = Agent(
            id="pilar",
            name="Pilar",
            role="Arquitetura",
            color="red",
            enabled=True,
            order=1,
            system_prompt="Projetar sistemas simples.",
        )
        project = Project(name="Aurora", priority="high", status="active", next_action="Sincronizar Obsidian")
        s.add_all([agent, project])
        await s.flush()
        memory = await memory_conclave.upsert_memory(
            s,
            memory_type="agent",
            agent_id=agent.id,
            content="Pilar deve revisar a arquitetura do Obsidian.",
            tags=["obsidian"],
            importance=5,
        )
        await s.commit()

        first = await obsidian_kb.sync_all(s, user_id="user-1")
        await s.commit()
        second = await obsidian_kb.sync_all(s, user_id="user-1")
        await s.commit()

        assert first["exported"] >= 3
        assert second["imported"] == 0
        await s.refresh(memory)
        assert memory.metadata_json["obsidian_path"].startswith("Memories/")
        assert obsidian_kb.find_by_jarvis_id(f"project:{project.id}")
        assert obsidian_kb.find_by_jarvis_id(f"agent:{agent.id}")


async def test_imported_obsidian_memory_updates_same_note_without_duplication(monkeypatch, tmp_path, session_factory):
    _use_tmp_vault(monkeypatch, tmp_path)
    obsidian_kb.create_note(
        kind="Memories",
        title="Preferência de resposta",
        body="Usuário prefere respostas curtas, objetivas e com próximo passo.",
        metadata={
            "jarvis_type": "memory",
            "memory_type": "user",
            "scope": "user",
            "tags": ["preferencia"],
        },
        jarvis_id="manual:memory:preferencia-resposta",
    )

    async with session_factory() as s:
        imported = await obsidian_kb.import_memories_from_vault(s, created_by_user_id="user-1")
        await s.commit()
        assert imported == 1

        memory = (await s.execute(select(AgentMemory))).scalar_one()
        assert memory.source_type == "obsidian"
        original_path = memory.metadata_json["obsidian_path"]

        await obsidian_kb.export_memory(s, memory)
        await s.commit()
        notes = [note for note in obsidian_kb.list_notes("Memories") if note.frontmatter.get("jarvis_type") == "memory"]
        assert len(notes) == 1
        assert notes[0].path == original_path
        assert notes[0].frontmatter["memory_id"] == memory.id


async def test_export_task_creates_note_with_project_backlink(monkeypatch, tmp_path):
    _use_tmp_vault(monkeypatch, tmp_path)

    project = Project(
        id="proj-1",
        name="Aurora Core",
        priority="high",
        status="active",
    )
    await obsidian_kb.export_project(project)

    task = Task(
        id="task-1",
        title="Integrar Obsidian",
        description="Sincronizar notas automaticamente.",
        project_id="proj-1",
        project_name="Aurora Core",
        priority="high",
        status="open",
        start_date=date(2026, 6, 11),
        end_date=date(2026, 6, 20),
    )
    note = await obsidian_kb.export_task(task)

    assert note.path.startswith("Tasks/")
    assert "Integrar Obsidian" in note.title
    assert "high" in note.body
    assert "open" in note.body
    assert "Aurora Core" in note.body or "proj-1" in note.body
    assert note.frontmatter["task_id"] == "task-1"
    assert note.frontmatter["project_id"] == "proj-1"


async def test_export_task_is_idempotent(monkeypatch, tmp_path):
    _use_tmp_vault(monkeypatch, tmp_path)

    task = Task(
        id="task-2",
        title="Tarefa Idempotente",
        description="",
        priority="medium",
        status="open",
        start_date=date(2026, 6, 11),
        end_date=date(2026, 6, 11),
    )
    first = await obsidian_kb.export_task(task)
    task.status = "done"
    second = await obsidian_kb.export_task(task)

    assert first.path == second.path
    assert "done" in second.body
    notes = obsidian_kb.list_notes("Tasks")
    assert sum(1 for n in notes if n.frontmatter.get("task_id") == "task-2") == 1


def test_export_decision_creates_note_in_decisions_folder(monkeypatch, tmp_path):
    _use_tmp_vault(monkeypatch, tmp_path)

    note = obsidian_kb.export_decision(
        "Usar OpenRouter como provider padrão",
        "Optamos pelo OpenRouter por suportar múltiplos modelos via API unificada.",
        agent_id="pilar",
        tags=["architecture", "llm"],
    )

    assert note.path.startswith("Decisions/")
    assert note.frontmatter["jarvis_type"] == "decision"
    assert "decision" in note.frontmatter.get("tags", [])
    assert "architecture" in note.frontmatter.get("tags", [])
    assert "pilar" in note.body


def test_export_decision_is_idempotent(monkeypatch, tmp_path):
    _use_tmp_vault(monkeypatch, tmp_path)

    obsidian_kb.export_decision("Decisão Única", "Conteúdo A.")
    obsidian_kb.export_decision("Decisão Única", "Conteúdo B.")

    notes = obsidian_kb.list_notes("Decisions")
    # Same jarvis_id → same note updated, not duplicated
    assert sum(1 for n in notes if n.frontmatter.get("jarvis_id") == "decision:decisao-unica") == 1


async def test_sync_all_includes_tasks(monkeypatch, tmp_path, session_factory):
    _use_tmp_vault(monkeypatch, tmp_path)
    async with session_factory() as s:
        project = Project(id="proj-sync", name="Sync Test", priority="medium", status="active")
        s.add(project)
        await s.flush()
        task = Task(
            id="task-sync",
            title="Tarefa de Sync",
            project_id="proj-sync",
            project_name="Sync Test",
            priority="low",
            status="open",
            start_date=date(2026, 6, 11),
            end_date=date(2026, 6, 11),
        )
        s.add(task)
        await s.commit()

        result = await obsidian_kb.sync_all(s, user_id="user-1")
        await s.commit()

        assert result["exported"] >= 2
        task_note = obsidian_kb.find_by_jarvis_id("task:task-sync")
        assert task_note is not None
        assert task_note.path.startswith("Tasks/")

        # Idempotent — second run doesn't duplicate
        result2 = await obsidian_kb.sync_all(s, user_id="user-1")
        await s.commit()
        tasks_after = obsidian_kb.list_notes("Tasks")
        assert sum(1 for n in tasks_after if n.frontmatter.get("task_id") == "task-sync") == 1
        assert result2["imported"] == 0


async def test_knowledge_api_allows_agents_to_manage_notes(client, monkeypatch, tmp_path):
    _use_tmp_vault(monkeypatch, tmp_path)

    r = await client.get("/api/knowledge/vault/status")
    assert r.status_code == 200
    assert "Projects" in r.json()["folders"]

    r = await client.post(
        "/api/knowledge/notes",
        json={
            "kind": "Meetings",
            "title": "Reunião Aurora",
            "body": "Decidimos sincronizar Memory Conclave com Obsidian.",
            "tags": ["meeting"],
        },
    )
    assert r.status_code == 201
    note_path = r.json()["path"]

    r = await client.patch(
        f"/api/knowledge/notes/{note_path}",
        json={"body": "# Reunião Aurora\n\nResumo atualizado com backlink pendente."},
    )
    assert r.status_code == 200

    r = await client.post(f"/api/knowledge/notes/{note_path}/summary")
    assert r.status_code == 200
    assert "Resumo atualizado" in r.json()["summary"]

    r = await client.get("/api/knowledge/notes?query=Aurora&kind=Meetings")
    assert r.status_code == 200
    assert any(item["path"] == note_path for item in r.json())
