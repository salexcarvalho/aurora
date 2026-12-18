import pytest

from app.services import agent_registry
from app.services.agent_registry import DayContext


@pytest.fixture
def ctx():
    return DayContext(
        today="2026-06-10",
        projects=[
            {"name": "InfraVision", "priority": "high", "status": "active", "next_action": "x"},
            {"name": "Planivus", "priority": "medium", "status": "idea", "next_action": None},
        ],
        open_tasks=[{"title": "Tarefa A", "priority": "high", "project_name": "InfraVision"}],
        goals=[],
    )


async def test_degraded_run_is_deterministic(ctx, monkeypatch):
    # Força modo degradado independentemente do .env do ambiente.
    monkeypatch.setattr(agent_registry.llm, "llm_enabled", lambda: False)
    r1 = await agent_registry.run_agent(
        agent_id="pilar",
        name="Pilar",
        role="Arquitetura",
        system_prompt="",
        ctx=ctx,
    )
    r2 = await agent_registry.run_agent(
        agent_id="pilar",
        name="Pilar",
        role="Arquitetura",
        system_prompt="",
        ctx=ctx,
    )
    assert r1 == r2
    assert r1.status == "OK"
    assert "InfraVision" in r1.summary  # foco = maior prioridade
    assert len(r1.suggested_actions) == 3


def test_extract_json_from_fence():
    raw = 'bla\n```json\n{"status":"OK","summary":"oi","suggested_actions":["a"]}\n```'
    parsed = agent_registry._extract_json(raw)
    assert parsed["status"] == "OK"


def test_extract_json_plain():
    raw = 'prefixo {"status":"Crítico","summary":"x","suggested_actions":[]} sufixo'
    parsed = agent_registry._extract_json(raw)
    assert parsed["status"] == "Crítico"


def test_normalize_invalid_status_rejects_structured_contract():
    res = agent_registry._normalize("acervo", {"status": "BANANA", "summary": "s", "suggested_actions": []})
    assert res.status == "Pendente"
    assert "contrato estruturado" in res.summary


def test_normalize_none_is_pendente():
    res = agent_registry._normalize("acervo", None)
    assert res.status == "Pendente"


def test_normalize_rejects_more_than_contract_action_limit():
    res = agent_registry._normalize(
        "acervo",
        {"status": "OK", "summary": "s", "suggested_actions": [f"a{i}" for i in range(10)]},
    )
    assert res.status == "Pendente"
    assert res.suggested_actions == []


# ---- Modo chat (conversa direcionada) ----
async def test_chat_degraded_does_not_report_tasks(ctx, monkeypatch):
    """Sem LLM, conversa recebe limitação honesta — nunca status de tarefas."""
    monkeypatch.setattr(agent_registry.llm, "llm_enabled", lambda: False)
    result = await agent_registry.run_agent(
        agent_id="atlas",
        name="Atlas",
        role="Projetos",
        system_prompt="",
        ctx=ctx,
        command="abra o navegador",
        chat=True,
    )
    assert "tarefa" not in result.summary.lower()
    assert "modo limitado" in result.summary.lower()
    assert result.suggested_actions == []


def test_chat_prompt_prioritizes_current_message_and_history(ctx):
    history = [
        {"role": "agent", "text": "Não tenho tarefa específica agora."},
        {"role": "user", "text": "ok"},
    ]
    msg = agent_registry._build_user_message(
        ctx, command="abra o navegador e acesse o google", chat=True, history=history
    )
    # mensagem atual em destaque
    assert "Pedido do usuário: abra o navegador e acesse o google" in msg
    # memória de curto prazo para evitar repetição
    assert "Conversa recente" in msg
    assert "Não tenho tarefa específica agora." in msg
    # regra proíbe relatório de tarefas não solicitado e repetição
    assert "Não fale de tarefas" in msg
    assert "não repita o que já foi dito" in msg
    # regra de status direcionado (lista de tarefas) NÃO entra no chat
    assert "liste as tarefas" not in msg


async def test_chat_sends_history_to_llm(ctx, monkeypatch):
    captured = {}

    async def fake_complete(**kwargs):
        captured.update(kwargs)
        return '{"status": "OK", "summary": "Claro, abrindo.", "suggested_actions": []}'

    monkeypatch.setattr(agent_registry.llm, "llm_enabled", lambda: True)
    monkeypatch.setattr(agent_registry.llm, "complete", fake_complete)

    result = await agent_registry.run_agent(
        agent_id="acervo",
        name="Acervo",
        role="Dados",
        system_prompt="persona",
        ctx=ctx,
        command="e o youtube?",
        chat=True,
        history=[{"role": "user", "text": "abra o google"}],
    )
    assert result.summary == "Claro, abrindo."
    assert "abra o google" in captured["user"]
    assert captured["system"].startswith("persona\n\n")
    assert "Grupo de capacidade: knowledge" in captured["system"]


def test_status_prompt_keeps_task_rules(ctx):
    """Regressão: modo status direcionado continua orientado a tarefas."""
    msg = agent_registry._build_user_message(ctx, command="minhas tarefas", targeted=True)
    assert "liste as tarefas" in msg


def test_chat_prompt_declares_real_capabilities_and_forbids_denial(ctx):
    msg = agent_registry._build_user_message(ctx, command="abra o navegador", chat=True)
    assert "NUNCA confirme como se tivesse feito" in msg
    assert "não conseguiu executar daqui" in msg
    assert "Abrindo o navegador" not in agent_registry.CHAT_RULE
    assert "sem perguntar antes" in msg
    assert "1 a 2 frases" in msg
    assert '"suggested_actions": []' in msg
    for action in ("abrir o navegador", "ler e descrever a tela", "abrir o VS Code"):
        assert action in agent_registry.CHAT_CAPABILITIES


async def test_chat_system_replaces_scope_and_tools_with_capabilities(ctx, monkeypatch):
    captured = {}

    async def fake_complete(**kwargs):
        captured.update(kwargs)
        return '{"status": "OK", "summary": "Abrindo o navegador.", "suggested_actions": []}'

    monkeypatch.setattr(agent_registry.llm, "llm_enabled", lambda: True)
    monkeypatch.setattr(agent_registry.llm, "complete", fake_complete)
    result = await agent_registry.run_agent(
        agent_id="aurora",
        name="Aurora",
        role="Orquestrador",
        system_prompt="persona",
        ctx=ctx,
        command="abra o navegador",
        targeted=True,
        chat=True,
    )
    assert result.summary == "Abrindo o navegador."
    assert "Fora de escopo" not in captured["system"]
    assert "Ferramentas permitidas" not in captured["system"]
    assert "CAPACIDADES DO COCKPIT" in captured["system"]
    assert captured["max_tokens"] <= agent_registry.CHAT_MAX_TOKENS


async def test_non_chat_keeps_full_contract_and_token_budget(ctx, monkeypatch):
    captured = {}

    async def fake_complete(**kwargs):
        captured.update(kwargs)
        return '{"status": "OK", "summary": "ok", "suggested_actions": []}'

    monkeypatch.setattr(agent_registry.llm, "llm_enabled", lambda: True)
    monkeypatch.setattr(agent_registry.llm, "complete", fake_complete)
    await agent_registry.run_agent(agent_id="acervo", name="V", role="Dados", system_prompt="p", ctx=ctx, targeted=True)
    assert "Fora de escopo" in captured["system"]
    assert captured["max_tokens"] > agent_registry.CHAT_MAX_TOKENS


def test_compact_context_is_smaller_than_full():
    big = DayContext(
        today="2026-06-10",
        projects=[{"name": f"P{i}", "priority": "high", "status": "active", "next_action": "x" * 80} for i in range(8)],
        open_tasks=[{"title": f"T{i}", "priority": "high", "project_name": "P"} for i in range(12)],
        goals=[{"name": f"G{i}", "description": "d" * 80} for i in range(6)],
    )
    assert len(big.as_text(compact=True)) < len(big.as_text())
    assert "P7" not in big.as_text(compact=True) and "P7" in big.as_text()


def test_chat_history_is_capped():
    history = [{"role": "user", "text": f"msg{i} " + "x" * 400} for i in range(10)]
    text = agent_registry._format_history(history, compact=True)
    assert "msg9" in text and "msg3" not in text
    assert all(len(line) < 320 for line in text.splitlines())
