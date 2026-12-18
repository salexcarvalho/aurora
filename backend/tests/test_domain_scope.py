"""Isolamento de contexto por domínio: cada agente vê só dados da própria área."""

import asyncio
import logging
from datetime import date

from app.models import Agent, Project, Task
from app.services import briefing as briefing_service
from app.services.agent_registry import NO_CONTENT_MESSAGE, AgentResult, DayContext
from app.services.briefing import (
    _filter_context_for_agent,
    _log_suspicious_similarity,
    _similarity,
)


def _agent(agent_id: str, name: str, role: str) -> Agent:
    return Agent(id=agent_id, name=name, role=role, color="blue", enabled=True, order=1)


def _ctx() -> DayContext:
    return DayContext(
        today="2026-06-10",
        projects=[
            {"name": "Cluster K8s", "priority": "high", "status": "active", "next_action": "migrar nós"},
            {
                "name": "Campanha Lançamento",
                "priority": "medium",
                "status": "active",
                "next_action": "revisar criativos",
            },
        ],
        open_tasks=[
            {
                "title": "Atualizar servidores",
                "description": "",
                "priority": "high",
                "project_name": "Cluster K8s",
                "start_date": "2026-06-10",
                "end_date": "2026-06-10",
                "assignee_agent_id": "pilar",
            },
            {
                "title": "Postar teaser",
                "description": "",
                "priority": "medium",
                "project_name": "Campanha Lançamento",
                "start_date": "2026-06-10",
                "end_date": "2026-06-10",
                "assignee_agent_id": "eco",
            },
        ],
        goals=[
            {"name": "Crescer redes", "description": "Eco dobra engajamento"},
            {"name": "Meta geral", "description": "sem dono específico"},
        ],
    )


# ---- filtragem por domínio (antes do modelo) ----
def test_scoped_context_keeps_only_own_tasks_and_projects():
    scoped = _filter_context_for_agent(_ctx(), _agent("pilar", "Pilar", "Infraestrutura"))
    assert [t["title"] for t in scoped.open_tasks] == ["Atualizar servidores"]
    # projeto vem só por vínculo com a tarefa do agente; o de marketing fica fora
    assert [p["name"] for p in scoped.projects] == ["Cluster K8s"]
    # meta global sem vínculo confiável NÃO é atribuída ao agente
    assert scoped.goals == []


def test_scoped_context_for_social_media_agent():
    scoped = _filter_context_for_agent(_ctx(), _agent("eco", "Eco", "Redes Sociais"))
    assert [t["title"] for t in scoped.open_tasks] == ["Postar teaser"]
    assert [p["name"] for p in scoped.projects] == ["Campanha Lançamento"]
    # meta que menciona o agente explicitamente entra no escopo dele
    assert [g["name"] for g in scoped.goals] == ["Crescer redes"]


def test_agent_without_links_gets_empty_context():
    scoped = _filter_context_for_agent(_ctx(), _agent("crivo", "Crivo", "DevOps"))
    assert scoped.open_tasks == []
    assert scoped.projects == []
    assert scoped.goals == []


def test_shared_event_appears_in_both_scopes():
    ctx = _ctx()
    ctx.open_tasks.append(
        {
            "title": "Indisponibilidade do cluster",
            "description": "impacta Pilar e Crivo no pipeline",
            "priority": "high",
            "project_name": "Cluster K8s",
            "start_date": "2026-06-10",
            "end_date": "2026-06-10",
            "assignee_agent_id": "pilar",
        }
    )
    infra = _filter_context_for_agent(ctx, _agent("pilar", "Pilar", "Infraestrutura"))
    devops = _filter_context_for_agent(ctx, _agent("crivo", "Crivo", "DevOps"))
    assert any("Indisponibilidade" in t["title"] for t in infra.open_tasks)
    assert any("Indisponibilidade" in t["title"] for t in devops.open_tasks)
    # mas o DevOps não herda a outra tarefa de infraestrutura
    assert all(t["title"] != "Atualizar servidores" for t in devops.open_tasks)


# ---- similaridade entre feedbacks ----
def test_similarity_metric():
    assert _similarity("deploy travado no cluster", "deploy travado no cluster") > 0.99
    assert _similarity("campanha lancamento criativos", "metricas alcance engajamento") < 0.01


def test_suspicious_similarity_is_logged(caplog):
    results = [
        AgentResult("pilar", "OK", "Revisar o projeto InfraVision e priorizar tarefas", []),
        AgentResult("eco", "OK", "Revisar o projeto InfraVision e priorizar as tarefas", []),
    ]
    with caplog.at_level(logging.WARNING, logger="app.services.briefing"):
        _log_suspicious_similarity(results)
    assert "pilar" in caplog.text and "eco" in caplog.text
    # diagnóstico expõe ids e score, nunca o conteúdo do feedback
    assert "InfraVision" not in caplog.text


def test_no_content_coincidence_is_not_flagged(caplog):
    results = [
        AgentResult("pilar", "OK", NO_CONTENT_MESSAGE, []),
        AgentResult("eco", "OK", NO_CONTENT_MESSAGE, []),
    ]
    with caplog.at_level(logging.WARNING, logger="app.services.briefing"):
        _log_suspicious_similarity(results)
    assert "feedback suspeito" not in caplog.text


def test_distinct_feedbacks_are_not_flagged(caplog):
    results = [
        AgentResult("pilar", "OK", "Cluster atualizado, sem riscos pendentes.", []),
        AgentResult("eco", "OK", "Engajamento subiu 12% após o teaser.", []),
    ]
    with caplog.at_level(logging.WARNING, logger="app.services.briefing"):
        _log_suspicious_similarity(results)
    assert "feedback suspeito" not in caplog.text


# ---- integração: prompt isolado por agente na rodada coletiva ----
async def test_feedback_round_prompts_are_domain_isolated(client, session_factory, monkeypatch):
    from app.services import agent_registry

    async with session_factory() as s:
        s.add(Agent(id="aurora", name="Aurora", role="Orquestrador", color="blue", enabled=True, order=0))
        s.add(
            Agent(id="pilar", name="Pilar", role="Infraestrutura", color="red-gold", enabled=True, order=1)
        )
        s.add(
            Agent(id="eco", name="Eco", role="Redes Sociais", color="red-blue", enabled=True, order=2)
        )
        s.add(Project(name="Cluster K8s", priority="high", status="active"))
        s.add(Project(name="Campanha Lançamento", priority="medium", status="active"))
        s.add(
            Task(
                title="Atualizar servidores",
                priority="high",
                status="open",
                project_name="Cluster K8s",
                assignee_agent_id="pilar",
                start_date=date.today(),
                end_date=date.today(),
            )
        )
        s.add(
            Task(
                title="Postar teaser",
                priority="medium",
                status="open",
                project_name="Campanha Lançamento",
                assignee_agent_id="eco",
                start_date=date.today(),
                end_date=date.today(),
            )
        )
        await s.commit()

    prompts: dict[str, str] = {}

    async def fake_complete(*, system, user, model, max_tokens, **kwargs):
        # indexa o prompt pelo agente (system contém o nome via seed; aqui
        # diferenciamos pelo conteúdo do contexto filtrado)
        prompts[len(prompts)] = user
        return '{"status": "OK", "summary": "ok", "suggested_actions": []}'

    monkeypatch.setattr(agent_registry.llm, "llm_enabled", lambda: True)
    monkeypatch.setattr(agent_registry.llm, "complete", fake_complete)

    r = await client.post("/api/briefing/run", json={"command": "feedback", "mode": "feedback"})
    bid = r.json()["briefing_id"]
    for _ in range(50):
        await asyncio.sleep(0.1)
        snap = (await client.get(f"/api/briefing/{bid}")).json()
        if snap["status"] in ("completed", "error"):
            break
    assert snap["status"] == "completed"

    infra_prompt, social_prompt = prompts[0], prompts[1]
    # infraestrutura não vê marketing/redes — e vice-versa
    assert "Atualizar servidores" in infra_prompt
    assert "Postar teaser" not in infra_prompt
    assert "Campanha Lançamento" not in infra_prompt
    assert "Postar teaser" in social_prompt
    assert "Atualizar servidores" not in social_prompt
    # área explícita e limites de domínio no prompt
    assert "Sua área de atuação: Infraestrutura" in infra_prompt
    assert "Sua área de atuação: Redes Sociais" in social_prompt
    for prompt in (infra_prompt, social_prompt):
        assert "SOMENTE a sua área" in prompt
        assert NO_CONTENT_MESSAGE in prompt
        assert "perspectiva da SUA" in prompt


def test_briefing_module_exports_similarity_threshold():
    assert 0 < briefing_service.SIMILARITY_THRESHOLD <= 1
