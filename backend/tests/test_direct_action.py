"""Política de ação direta: Aurora executa pedidos simples; delega só por capacidade."""

from __future__ import annotations

import pytest

from app.models import Agent
from app.services import chief_agent, direct_action
from app.services.agent_registry import DayContext
from app.services.agent_tools import AGENT_TOOL_MAP, DomainTool


def _agents() -> list[Agent]:
    return [
        Agent(id="aurora", name="Aurora", role="Orquestrador", color="blue", enabled=True, order=0),
        Agent(id="pilar", name="Pilar", role="Arquitetura", color="red", enabled=True, order=2),
        Agent(id="eco", name="Eco", role="Redes", color="red-blue", enabled=True, order=3),
        Agent(id="engrenagem", name="Engrenagem", role="Automações", color="red-black", enabled=True, order=4),
    ]


def _select(command: str, *, semantic: str | None = None, explicit: list[str] | None = None):
    selected, conflicts, *_ = chief_agent.select_agents(
        agents=_agents(),
        ctx=DayContext(today="2026-06-11", open_tasks=[]),
        objective="direct_chat",
        mode="chat",
        target_agent_id="aurora",
        explicit_agent_ids=explicit or [],
        command=command,
        semantic_agent_id=semantic,
    )
    return [(item.agent.id, item.reason) for item in selected], conflicts


@pytest.mark.parametrize(
    "command",
    [
        "abre o navegador",
        "Aurora, abrir o navegador por favor.",
        "inicia o navegador",
        "abre o youtube",
        "abre o vscode",
        "abre o VS Code",
        "acessa github.com",
        "liga o spotify",
    ],
)
def test_pedido_simples_exige_acao_direta(command):
    assert direct_action.required_capability(command) == direct_action.HOST_OPEN


@pytest.mark.parametrize(
    "command",
    [
        "revisa a arquitetura do projeto X",
        "abre o app e revisa a arquitetura",
        "qual o status do projeto",
        "abre uma issue sobre segurança",
        "",
        None,
    ],
)
def test_pedido_de_especialidade_nao_e_acao_direta(command):
    assert direct_action.required_capability(command) is None


@pytest.mark.parametrize("command", ["abre o navegador", "abre o youtube", "abre o vscode"])
def test_acao_direta_nao_delega_nem_com_capacidade_ou_semantico(command):
    # mesmo que o roteador semântico/palavras-chave apontem um especialista, ele não executa.
    selected, _ = _select(command, semantic="pilar")
    assert selected == [("aurora", "chief_direct")]


def test_youtube_nao_cai_no_eco_por_palavra_chave():
    selected, _ = _select("abre o youtube")
    assert all(agent_id != "eco" for agent_id, _ in selected)


def test_especialidade_continua_delegada_ao_especialista_certo():
    selected, _ = _select("revisa a arquitetura do projeto X")
    assert selected[0] == ("pilar", "capability_match")


def test_semantico_valido_para_pedido_de_especialidade_e_mantido():
    selected, _ = _select("preciso de ajuda com isso", semantic="pilar")
    assert selected == [("pilar", "semantic_fallback")]


def test_pedido_explicito_ao_agente_e_sempre_respeitado():
    selected, _ = _select("aciona o agente pilar para abrir o navegador", explicit=["pilar"])
    assert selected == [("pilar", "explicit_mention")]


def test_especialista_sem_ferramenta_nao_executa_e_com_ferramenta_executa(monkeypatch):
    requirement = direct_action.HOST_OPEN
    assert direct_action.can_execute("pilar", requirement) is False
    assert direct_action.can_execute("pilar", None) is True
    tool = DomainTool(id="host_open_tool", domain="host", description="abre apps", side_effect=requirement)
    monkeypatch.setitem(AGENT_TOOL_MAP, "engrenagem", [*AGENT_TOOL_MAP["engrenagem"], tool])
    monkeypatch.setattr("app.services.agent_manifests.load_manifests", lambda: {})
    assert direct_action.executors(requirement, ["pilar", "engrenagem"]) == ["engrenagem"]


async def test_plan_nao_aciona_roteador_semantico_para_acao_direta(session_factory, monkeypatch):
    async def _boom(*_args, **_kwargs):
        raise AssertionError("roteador semântico não deve ser chamado")

    monkeypatch.setattr(chief_agent.semantic_router, "classify", _boom)
    agents = _agents()
    async with session_factory() as s:
        s.add_all(agents)
        await s.commit()
        plan = await chief_agent.plan(
            s,
            briefing_id="b-direct",
            agents=agents,
            ctx=DayContext(today="2026-06-11", open_tasks=[]),
            command="abre o navegador",
            mode="chat",
            target_agent_id="aurora",
            history=[],
            user_id="user-1",
        )
    assert plan.agent_ids == ["aurora"]
