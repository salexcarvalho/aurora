from app.services import agent_manifests, agent_tools


def test_all_registered_agents_have_consistent_manifests():
    manifests = agent_manifests.load_manifests()
    assert set(manifests) == set(agent_tools.AGENT_TOOL_MAP)
    assert agent_manifests.validate_agent_set(list(agent_tools.AGENT_TOOL_MAP)) == []
    for agent_id, manifest in manifests.items():
        assert tuple(tool.id for tool in agent_tools.tools_for_agent(agent_id)) == manifest.tool_ids


def test_exactly_one_quality_gate_is_declared():
    assert agent_manifests.quality_gate_agent_id() == "crivo"
