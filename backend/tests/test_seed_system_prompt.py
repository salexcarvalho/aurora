"""O system_prompt gravado no seed só pode ter limites de segurança; exclusões de escopo vivem no manifesto."""

from __future__ import annotations

import pytest

from app.seed import seed
from app.services import agent_manifests

AGENT_IDS = sorted(agent_manifests.load_manifests())


@pytest.mark.parametrize("agent_id", AGENT_IDS)
def test_system_prompt_has_no_scope_exclusions_from_manifest(agent_id):
    prompt = seed._build_system_prompt("Nome", "Papel", "", agent_id)
    manifest = agent_manifests.manifest_for(agent_id)

    for exclusion in manifest.exclusions:
        assert exclusion not in prompt
    for responsibility in manifest.responsibilities:
        assert responsibility in prompt


def test_system_prompt_keeps_real_security_limits_only():
    prompt = seed._build_system_prompt("Alicerce", "Infraestrutura", "", "alicerce")

    assert "Limites de segurança (obrigatórios)" in prompt
    assert "push, merge, deploy ou envio externo sem aprovação" in prompt
    assert "Não expor segredos" in prompt
    assert "Navegar" not in prompt
    assert "agenda de hoje e amanhã" in prompt
