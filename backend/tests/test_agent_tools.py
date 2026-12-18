"""Tests for agent_tools — domain tool selection, context building, routing."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services import agent_tools
from app.services.agent_tools import (
    DomainTool,
    _fetch_error_memories,
    _fetch_failed_tasks,
    _fetch_memory_conclave,
    _fetch_obsidian_recent,
    _fetch_security_scan,
    _fetch_system_load,
    build_tool_context,
    route_by_capability,
    tools_for_agent,
)

# ---------------------------------------------------------------------------
# tools_for_agent
# ---------------------------------------------------------------------------


def test_tools_for_known_agent_returns_nonempty():
    tools = tools_for_agent("alicerce")
    assert len(tools) >= 1
    assert all(isinstance(t, DomainTool) for t in tools)


def test_tools_for_unknown_agent_returns_empty():
    assert tools_for_agent("unknown-agent-xyz") == []


def test_all_16_agents_have_tools():
    agent_ids = [
        "aurora",
        "bussola",
        "atlas",
        "pilar",
        "crivo",
        "farol",
        "eco",
        "cume",
        "alicerce",
        "sentinela",
        "vigia",
        "acervo",
        "lume",
        "sonda",
        "orbita",
        "engrenagem",
    ]
    for agent_id in agent_ids:
        tools = tools_for_agent(agent_id)
        assert len(tools) >= 1, f"{agent_id} has no tools"


def test_each_tool_has_required_fields():
    for agent_id, tools in agent_tools.AGENT_TOOL_MAP.items():
        for tool in tools:
            assert tool.id, f"{agent_id}: tool missing id"
            assert tool.domain, f"{agent_id}.{tool.id}: tool missing domain"
            assert tool.description, f"{agent_id}.{tool.id}: tool missing description"
            assert isinstance(tool.keywords, list), f"{agent_id}.{tool.id}: keywords not list"


def test_only_security_specialist_has_security_domain():
    assert "security" in {t.domain for t in tools_for_agent("sentinela")}
    assert {t.domain for t in tools_for_agent("farol")} == {"marketing"}


def test_alicerce_has_infra_domain():
    domains = {t.domain for t in tools_for_agent("alicerce")}
    assert "infrastructure" in domains


def test_acervo_has_knowledge_domain():
    domains = {t.domain for t in tools_for_agent("acervo")}
    assert "knowledge" in domains


def test_sonda_has_debugging_domain():
    domains = {t.domain for t in tools_for_agent("sonda")}
    assert "debugging" in domains


# ---------------------------------------------------------------------------
# route_by_capability
# ---------------------------------------------------------------------------


def test_route_by_capability_docker_routes_to_alicerce():
    all_ids = list(agent_tools.AGENT_TOOL_MAP.keys())
    ranked = route_by_capability("docker container está caindo", all_ids)
    assert "alicerce" in ranked[:3]


def test_route_by_capability_security_routes_to_security_agents():
    all_ids = list(agent_tools.AGENT_TOOL_MAP.keys())
    ranked = route_by_capability("segurança vulnerabilidade token", all_ids)
    security_agents = {"farol", "sentinela"}
    top = set(ranked[:4])
    assert top & security_agents, f"No security agent in top-4: {ranked}"


def test_route_by_capability_debug_routes_to_sonda():
    all_ids = list(agent_tools.AGENT_TOOL_MAP.keys())
    ranked = route_by_capability("debug exception traceback", all_ids)
    assert "sonda" in ranked[:3]


def test_route_by_capability_memory_routes_to_acervo():
    all_ids = list(agent_tools.AGENT_TOOL_MAP.keys())
    ranked = route_by_capability("memória conclave contexto", all_ids)
    assert "acervo" in ranked[:3]


def test_route_by_capability_no_match_returns_empty():
    ranked = route_by_capability("xyzzy frobnicator quux", ["alicerce", "sonda"])
    assert ranked == []


def test_route_by_capability_filters_to_given_agent_ids():
    ranked = route_by_capability("docker container deploy", ["alicerce", "pilar"])
    for agent_id in ranked:
        assert agent_id in ("alicerce", "pilar")


def test_route_by_capability_sorted_by_hits():
    all_ids = list(agent_tools.AGENT_TOOL_MAP.keys())
    # "docker container service deploy" — all infra keywords
    ranked = route_by_capability("docker container service deploy infra", all_ids)
    assert ranked[0] == "alicerce"


def test_capability_matching_uses_token_boundaries():
    assert agent_tools.capability_score("post social", "lume") == 0


def test_role_corrected_capability_routes():
    all_ids = list(agent_tools.AGENT_TOOL_MAP)
    assert route_by_capability("campanha de marketing", all_ids)[0] == "farol"
    assert route_by_capability("planejar redes sociais e instagram", all_ids)[0] == "eco"
    assert route_by_capability("critérios de testes e cobertura", all_ids)[0] == "crivo"


@pytest.mark.parametrize(
    "command",
    [
        "crie um carrossel para instagram",
        "faça cards para instagram",
        "quero uma sequência de publicações",
        "transforme em oito slides para instagram",
        "faça uma publicação com várias imagens",
        "conteúdo para passar para o lado no linkedin",
    ],
)
def test_social_carousel_variations_route_to_eco(command):
    ranked = route_by_capability(command, list(agent_tools.AGENT_TOOL_MAP))
    assert ranked[0] == "eco"


# ---------------------------------------------------------------------------
# build_tool_context
# ---------------------------------------------------------------------------


async def test_build_tool_context_returns_manifest_without_fetchers():
    """Agents with no fetchers still get the tool manifest."""
    # aurora has no fetchers
    session = AsyncMock()
    ctx = MagicMock()
    result = await build_tool_context("aurora", session, ctx)
    assert "aurora" in result
    assert "orchestration" in result.lower() or "Domain tools" in result


async def test_build_tool_context_injects_fetcher_output():
    async def fake_fetch(session, ctx) -> str:
        return "## Live Data\ncontainer web: Up 2 hours"

    with patch.object(
        agent_tools,
        "AGENT_TOOL_MAP",
        {
            "test-agent": [
                DomainTool(
                    id="test-tool",
                    domain="test",
                    description="Test tool",
                    keywords=["test"],
                    fetch=fake_fetch,
                )
            ]
        },
    ):
        session = AsyncMock()
        ctx = MagicMock()
        result = await build_tool_context("test-agent", session, ctx)
        assert "Live Data" in result
        assert "container web" in result


async def test_build_tool_context_tolerates_fetcher_failure():
    async def failing_fetch(session, ctx) -> str:
        raise RuntimeError("subprocess failed")

    with patch.object(
        agent_tools,
        "AGENT_TOOL_MAP",
        {
            "failing-agent": [
                DomainTool(
                    id="bad-tool",
                    domain="test",
                    description="Broken fetcher",
                    keywords=["fail"],
                    fetch=failing_fetch,
                )
            ]
        },
    ):
        session = AsyncMock()
        ctx = MagicMock()
        result = await build_tool_context("failing-agent", session, ctx)
        # manifest still returned even if fetcher fails
        assert "bad-tool" in result or "failing-agent" in result


async def test_build_tool_context_unknown_agent_returns_empty():
    session = AsyncMock()
    ctx = MagicMock()
    result = await build_tool_context("no-such-agent", session, ctx)
    assert result == ""


async def test_build_tool_context_timeout_skips_slow_fetcher():
    import asyncio

    async def slow_fetch(session, ctx) -> str:
        await asyncio.sleep(100)
        return "never"

    with patch.object(
        agent_tools,
        "AGENT_TOOL_MAP",
        {
            "slow-agent": [
                DomainTool(
                    id="slow-tool",
                    domain="test",
                    description="Slow fetcher",
                    keywords=["slow"],
                    fetch=slow_fetch,
                )
            ]
        },
    ):
        session = AsyncMock()
        ctx = MagicMock()
        result = await build_tool_context("slow-agent", session, ctx, timeout=0.01)
        # Should return manifest without live data
        assert "slow-tool" in result
        assert "never" not in result


# ---------------------------------------------------------------------------
# Integration: run_agent accepts tool_context
# ---------------------------------------------------------------------------


async def test_run_agent_injects_tool_context_into_system_prompt():
    """run_agent must pass combined system+tool_context to llm.complete."""
    from app.services import agent_registry

    captured = {}

    async def fake_complete(*, system, user, model, max_tokens, **_kwargs):
        captured["system"] = system
        return '{"status": "OK", "summary": "test", "suggested_actions": []}'

    with (
        patch("app.services.llm.llm_enabled", return_value=True),
        patch("app.services.llm.complete", side_effect=fake_complete),
    ):
        ctx = agent_registry.DayContext(today="2026-06-11", projects=[], open_tasks=[], goals=[], memories=[])
        await agent_registry.run_agent(
            agent_id="alicerce",
            name="Alicerce",
            role="Infraestrutura",
            system_prompt="Base prompt.",
            ctx=ctx,
            tool_context="## Docker containers\nweb: Up",
        )

    assert "Base prompt." in captured["system"]
    assert "## Docker containers" in captured["system"]


async def test_run_agent_without_tool_context_still_injects_manifest_contract():
    """O contrato do manifesto é obrigatório mesmo sem contexto ao vivo."""
    from app.services import agent_registry

    captured = {}

    async def fake_complete(*, system, user, model, max_tokens, **_kwargs):
        captured["system"] = system
        return '{"status": "OK", "summary": "test", "suggested_actions": []}'

    with (
        patch("app.services.llm.llm_enabled", return_value=True),
        patch("app.services.llm.complete", side_effect=fake_complete),
    ):
        ctx = agent_registry.DayContext(today="2026-06-11", projects=[], open_tasks=[], goals=[], memories=[])
        await agent_registry.run_agent(
            agent_id="alicerce",
            name="Alicerce",
            role="Infraestrutura",
            system_prompt="Base prompt.",
            ctx=ctx,
        )

    assert captured["system"].startswith("Base prompt.\n\n")
    assert "Grupo de capacidade: platform" in captured["system"]


# ---------------------------------------------------------------------------
# Integration: chief_agent routing
# ---------------------------------------------------------------------------


def test_select_agents_capability_match_routes_to_correct_agent():
    from app.services import chief_agent
    from app.services.agent_registry import DayContext

    agents = [
        MagicMock(id="alicerce", enabled=True, order=1),
        MagicMock(id="sonda", enabled=True, order=2),
        MagicMock(id="pilar", enabled=True, order=3),
    ]
    ctx = DayContext(today="2026-06-11", projects=[], open_tasks=[], goals=[], memories=[])

    selected, conflicts, scoped, _ = chief_agent.select_agents(
        agents=agents,
        ctx=ctx,
        objective="chat",
        mode="chat",
        target_agent_id=None,
        explicit_agent_ids=[],
        command="docker container caiu, verificar logs",
    )

    agent_ids = [a.agent.id for a in selected]
    assert "alicerce" in agent_ids
    assert scoped is True


def test_select_agents_no_capability_match_falls_back_to_broad():
    from app.services import chief_agent
    from app.services.agent_registry import DayContext

    agents = [
        MagicMock(id="alicerce", enabled=True, order=1),
        MagicMock(id="sonda", enabled=True, order=2),
    ]
    ctx = DayContext(today="2026-06-11", projects=[], open_tasks=[], goals=[], memories=[])

    selected, _, _, _ = chief_agent.select_agents(
        agents=agents,
        ctx=ctx,
        objective="daily_briefing",
        mode="full",
        target_agent_id=None,
        explicit_agent_ids=[],
        command=None,
    )

    # broad_briefing includes all
    ids = [a.agent.id for a in selected]
    assert "alicerce" in ids
    assert "sonda" in ids


# ---------------------------------------------------------------------------
# Fetcher unit tests
# ---------------------------------------------------------------------------


async def test_fetch_security_scan_reports_location_without_secret(monkeypatch, tmp_path):
    backend = tmp_path / "backend" / "app"
    backend.mkdir(parents=True)
    (backend / "config.py").write_text("password = 'supersecret123'\n", encoding="utf-8")
    monkeypatch.setattr(agent_tools, "PROJECT_ROOT", tmp_path)

    result = await _fetch_security_scan(AsyncMock(), MagicMock())

    assert "secret exposure" in result.lower() or "config.py" in result
    assert "supersecret123" not in result
    assert "config.py:1" in result


async def test_fetch_security_scan_without_source_tree_returns_nothing(monkeypatch, tmp_path):
    """Imagem sem código-fonte não pode afirmar 'nenhum segredo': não há o que varrer."""
    monkeypatch.setattr(agent_tools, "PROJECT_ROOT", tmp_path)

    assert await _fetch_security_scan(AsyncMock(), MagicMock()) == ""


async def test_fetch_security_scan_clean_returns_ok(monkeypatch, tmp_path):
    backend = tmp_path / "backend" / "app"
    backend.mkdir(parents=True)
    (backend / "config.py").write_text("password = os.environ.get('PASSWORD')\n", encoding="utf-8")
    monkeypatch.setattr(agent_tools, "PROJECT_ROOT", tmp_path)

    result = await _fetch_security_scan(AsyncMock(), MagicMock())

    assert "no hardcoded secrets" in result.lower()


async def test_fetch_failed_tasks_returns_blocked_tasks(session_factory):
    from app.models import Task

    async with session_factory() as s:
        task = Task(
            id="blocked-1",
            title="Deploy bloqueado",
            priority="high",
            status="blocked",
            start_date=None,
            end_date=None,
        )
        s.add(task)
        await s.commit()

        result = await _fetch_failed_tasks(s, MagicMock())

    assert "Deploy bloqueado" in result
    assert "Blocked tasks" in result


async def test_fetch_failed_tasks_empty_when_none(session_factory):
    async with session_factory() as s:
        result = await _fetch_failed_tasks(s, MagicMock())
    assert result == ""


async def test_fetch_error_memories_returns_error_type(session_factory):
    from app.models import AgentMemory

    async with session_factory() as s:
        mem = AgentMemory(
            id="err-mem-1",
            agent_id=None,
            memory_type="error",
            content="Traceback: NullPointerException in service.py",
            tags=[],
            importance=5,
            source_type="system",
        )
        s.add(mem)
        await s.commit()

        result = await _fetch_error_memories(s, MagicMock())

    assert "error" in result.lower()
    assert "NullPointerException" in result


async def test_fetch_error_memories_empty_when_none(session_factory):
    async with session_factory() as s:
        result = await _fetch_error_memories(s, MagicMock())
    assert result == ""


async def test_fetch_system_load_returns_load_info():
    with patch(
        "builtins.open",
        side_effect=[
            MagicMock(
                __enter__=lambda s: s,
                __exit__=MagicMock(return_value=False),
                read=MagicMock(return_value="0.42 0.38 0.30 2/512 12345"),
            ),
            MagicMock(
                __enter__=lambda s: s,
                __exit__=MagicMock(return_value=False),
                readlines=MagicMock(
                    return_value=[
                        "MemTotal:    8000000 kB\n",
                        "MemFree:     4000000 kB\n",
                        "MemAvailable:5000000 kB\n",
                        "Buffers:      200000 kB\n",
                        "Cached:       800000 kB\n",
                    ]
                ),
            ),
        ],
    ):
        result = await _fetch_system_load(AsyncMock(), MagicMock())
    assert "0.42" in result
    assert "Mem total" in result


async def test_fetch_system_load_silent_on_failure():
    with patch("builtins.open", side_effect=OSError("no /proc")):
        result = await _fetch_system_load(AsyncMock(), MagicMock())
    assert result == ""


async def test_fetch_obsidian_recent_returns_note_list(monkeypatch, tmp_path):
    from app.services import obsidian_kb

    monkeypatch.setattr(obsidian_kb.settings, "obsidian_vault_dir", str(tmp_path / "vault"))
    obsidian_kb.create_note(kind="Projects", title="Projeto Alpha", body="Descrição.")

    result = await _fetch_obsidian_recent(AsyncMock(), MagicMock())
    assert "Projeto Alpha" in result or "Projects" in result


async def test_fetch_obsidian_recent_silent_on_failure():
    with patch("app.services.obsidian_kb.vault_status", side_effect=RuntimeError("vault down")):
        result = await _fetch_obsidian_recent(AsyncMock(), MagicMock())
    assert result == ""


async def test_fetch_memory_conclave_returns_memories(session_factory):
    from app.services import memory_conclave

    async with session_factory() as s:
        await memory_conclave.upsert_memory(
            s,
            memory_type="agent",
            agent_id="acervo",
            content="Decisão de usar OpenRouter como provider padrão.",
            tags=["llm"],
            importance=7,
        )
        await s.commit()

        result = await _fetch_memory_conclave(s, MagicMock())

    assert "OpenRouter" in result


async def test_fetch_memory_conclave_empty_when_none(session_factory):
    async with session_factory() as s:
        result = await _fetch_memory_conclave(s, MagicMock())
    assert result == ""
