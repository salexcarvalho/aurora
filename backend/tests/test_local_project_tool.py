"""Cobertura de `_fetch_local_projects` — catálogo de projetos como contexto."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

from app.services import agent_tools
from app.services.agent_tools import AGENT_TOOL_MAP, _fetch_local_projects


def _patch_host(list_local_projects):
    """Substitui a função no módulo real.

    `patch.dict("sys.modules", ...)` NÃO funciona aqui: `from app.services import
    desktop_host` resolve o atributo no pacote já importado, não em sys.modules —
    e os testes passariam pelo motivo errado (exceção da função real).
    """
    return patch(
        "app.services.desktop_host.list_local_projects",
        list_local_projects,
    )


async def test_returns_empty_when_host_agent_unavailable():
    """Host agent fora do ar não pode derrubar o turno do agente."""
    with _patch_host(AsyncMock(side_effect=RuntimeError("ConnectError"))):
        assert await _fetch_local_projects(AsyncMock(), MagicMock()) == ""


async def test_returns_empty_when_no_projects():
    with _patch_host(AsyncMock(return_value={"projects": []})):
        assert await _fetch_local_projects(AsyncMock(), MagicMock()) == ""


async def test_returns_empty_when_payload_has_no_key():
    with _patch_host(AsyncMock(return_value={})):
        assert await _fetch_local_projects(AsyncMock(), MagicMock()) == ""


async def test_formats_project_metadata():
    payload = {
        "projects": [
            {
                "name": "Aurora",
                "project_type": "git",
                "branch": "main",
                "technologies": ["python", "react"],
                "modified_at": "2026-08-20T15:20:29.369437Z",
            }
        ]
    }
    with _patch_host(AsyncMock(return_value=payload)):
        result = await _fetch_local_projects(AsyncMock(), MagicMock())

    assert "Aurora" in result
    assert "tipo=git" in result
    assert "branch=main" in result
    assert "stack=python,react" in result
    assert "modificado=2026-08-20" in result


async def test_omits_absent_fields_without_placeholders():
    payload = {"projects": [{"name": "Minimo"}]}
    with _patch_host(AsyncMock(return_value=payload)):
        result = await _fetch_local_projects(AsyncMock(), MagicMock())

    assert "- Minimo" in result
    for absent in ("tipo=", "branch=", "stack=", "modificado="):
        assert absent not in result


async def test_sorts_by_recency_and_caps_at_fifteen():
    payload = {
        "projects": [
            {"name": f"p{index:02d}", "modified_at": f"2026-01-{index + 1:02d}T00:00:00Z"} for index in range(20)
        ]
    }
    with _patch_host(AsyncMock(return_value=payload)):
        result = await _fetch_local_projects(AsyncMock(), MagicMock())

    listed = [line for line in result.splitlines() if line.startswith("- ")]
    assert len(listed) == 15
    # p19 é o mais recente; p00 (o mais antigo) fica de fora do corte.
    assert listed[0].startswith("- p19")
    assert "- p00" not in result
    # O cabeçalho informa o total real, não o truncado.
    assert "20 encontrados" in result


async def test_caps_technologies_at_five():
    payload = {"projects": [{"name": "Full", "technologies": [f"t{i}" for i in range(9)]}]}
    with _patch_host(AsyncMock(return_value=payload)):
        result = await _fetch_local_projects(AsyncMock(), MagicMock())

    assert "stack=t0,t1,t2,t3,t4" in result
    assert "t5" not in result


async def test_tool_is_wired_to_project_and_architecture_agents():
    """Regressão: a ferramenta já nasceu ligada ao agente errado uma vez."""
    for agent_id in ("atlas", "pilar"):
        tools = {tool.id: tool for tool in AGENT_TOOL_MAP[agent_id]}
        assert "local_project_catalog" in tools, agent_id
        assert tools["local_project_catalog"].fetch is agent_tools._fetch_local_projects

    assert "local_project_catalog" not in {tool.id for tool in AGENT_TOOL_MAP["bussola"]}


async def test_alicerce_has_a_tool_that_works_without_docker():
    """Docker não existe na imagem do backend; Alicerce não pode depender só dele."""
    tools = {tool.id: tool for tool in AGENT_TOOL_MAP["alicerce"]}
    assert "system_load" in tools
    assert tools["system_load"].fetch is agent_tools._fetch_system_load
