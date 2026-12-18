from __future__ import annotations

from app.services import squad_registry


def test_catalog_has_bounded_versioned_workflows():
    squad_registry.load_squads.cache_clear()
    definitions = squad_registry.list_squads()

    assert {item.id for item in definitions} == {
        "marketing-council",
        "content-studio",
        "web-ux-council",
    }
    for definition in definitions:
        assert definition.version >= 1
        assert 1 <= len(definition.steps) <= definition.max_steps <= 8
        assert 512 <= definition.max_output_tokens <= 8192
        assert len({step.id for step in definition.steps}) == len(definition.steps)
        assert all(step.max_attempts in {1, 2} for step in definition.steps)


def test_every_workflow_has_human_checkpoint():
    assert all(any(step.checkpoint_after for step in definition.steps) for definition in squad_registry.list_squads())
