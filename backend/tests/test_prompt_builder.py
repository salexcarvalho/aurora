from app.schemas import PromptRequest
from app.services.prompt_builder import SECURITY_RULES, build_prompt


def test_includes_required_sections():
    req = PromptRequest(contexto="InfraVision", objetivo="Revisar dashboard")
    out = build_prompt("claude-code", req)
    assert "# Contexto" in out
    assert "InfraVision" in out
    assert "# Objetivo" in out
    assert "# Regras" in out


def test_security_rules_always_present():
    req = PromptRequest(contexto="x", objetivo="y")
    out = build_prompt("codex", req)
    for rule in SECURITY_RULES:
        assert rule in out


def test_optional_fields_omitted_when_empty():
    req = PromptRequest(contexto="x", objetivo="y")
    out = build_prompt("codex", req)
    assert "# Plano de implementação" not in out
    assert "# Testes" not in out


def test_optional_fields_present_when_filled():
    req = PromptRequest(
        contexto="x",
        objetivo="y",
        arquivos=["src/a.py"],
        plano="passo 1",
        testes="pytest",
    )
    out = build_prompt("codex", req)
    assert "# Arquivos a analisar" in out
    assert "- src/a.py" in out
    assert "# Plano de implementação" in out
    assert "# Testes" in out
