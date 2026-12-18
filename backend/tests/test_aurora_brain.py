"""Aurora · Cérebro Claude: custo, teto mensal, tool use, retry e status.

Sem rede: o cliente da Anthropic é sempre um dublê.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from app.config import Settings
from app.models import LLMBudgetAlert, LLMUsageRecord
from app.services import (
    ai_provider_store,
    anthropic_messages,
    aurora_alerts,
    desktop_host,
    llm,
    llm_pricing,
    llm_usage,
)
from app.services.llm_contracts import LLMResult, LLMUsage

# ---------------------------------------------------------------------------
# dublês
# ---------------------------------------------------------------------------


def _usage(inp=0, out=0, read=0, write=0):
    return SimpleNamespace(
        input_tokens=inp,
        output_tokens=out,
        cache_read_input_tokens=read,
        cache_creation_input_tokens=write,
    )


def _text_response(text, *, model="claude-haiku-5-5", usage=None, stop="end_turn"):
    return SimpleNamespace(
        id="msg_1",
        model=model,
        stop_reason=stop,
        content=[SimpleNamespace(type="text", text=text)],
        usage=usage or _usage(10, 5),
    )


def _tool_response(*, model="claude-haiku-5-5", usage=None, name="agora"):
    return SimpleNamespace(
        id="msg_tool",
        model=model,
        stop_reason="tool_use",
        content=[
            SimpleNamespace(type="text", text="Vou consultar o relógio."),
            SimpleNamespace(type="tool_use", id="toolu_1", name=name, input={}),
        ],
        usage=usage or _usage(20, 8),
    )


class FakeClient:
    def __init__(self, responses):
        self.calls: list[dict] = []
        self._responses = list(responses)
        self.messages = self

    async def create(self, **kwargs):
        # cópia profunda o bastante para congelar o histórico desta chamada
        self.calls.append(json.loads(json.dumps(kwargs, default=str)))
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class FakeStatusError(Exception):
    def __init__(self, status_code, retry_after=None):
        super().__init__(f"HTTP {status_code}")
        self.status_code = status_code
        headers = {"retry-after": str(retry_after)} if retry_after is not None else {}
        self.response = SimpleNamespace(status_code=status_code, headers=headers)


async def _no_sleep(_delay):
    return None


@pytest.fixture
def recording(session_factory, monkeypatch):
    monkeypatch.setattr(llm_usage, "_recording_enabled", True)
    return session_factory


@pytest.fixture(autouse=True)
def _api_provider(monkeypatch):
    """O padrão é a assinatura via CLI (ADR 0022); os testes deste arquivo cobrem a API."""
    monkeypatch.setattr(llm._settings, "aurora_llm_provider", "anthropic_api")
    llm._last_route.update(active=None, fallback_reason=None)


@pytest.fixture
def anthropic_env(monkeypatch):
    monkeypatch.setattr(llm._settings, "llm_provider", "anthropic")
    monkeypatch.setattr(llm._settings, "llm_fallback_providers", "")
    monkeypatch.setattr(llm._settings, "anthropic_api_key", "test-key")
    monkeypatch.setattr(llm._settings, "llm_cli_roles", "")
    monkeypatch.setattr(llm._settings, "llm_cli_fallback", "")
    monkeypatch.setattr(ai_provider_store, "_cached_snapshot", None)
    llm.clear_cache()
    llm.llm_runtime.reset_circuits()
    yield
    llm.clear_cache()
    llm.llm_runtime.reset_circuits()


async def _seed_spend(factory, amount):
    async with factory() as session:
        session.add(
            LLMUsageRecord(provider="anthropic", model="claude-sonnet-5-5", role="agent", cost_usd=amount, source="api")
        )
        await session.commit()


def _alert_lines():
    path = aurora_alerts.alerts_file()
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


# ---------------------------------------------------------------------------
# config e preços
# ---------------------------------------------------------------------------


def test_default_models_por_papel_e_override_por_env(monkeypatch):
    settings = Settings(_env_file=None)
    assert settings.aurora_model_for("chief") == "claude-sonnet-5-5"
    assert settings.aurora_model_for("agent") == "claude-sonnet-5-5"
    assert settings.aurora_model_for("fast") == "claude-haiku-5-5"
    monkeypatch.setenv("AURORA_MODEL_CHIEF", "claude-opus-5-5")
    monkeypatch.setenv("AURORA_MODEL_FAST", "claude-haiku-4-5")
    overridden = Settings(_env_file=None)
    assert overridden.aurora_model_for("chief") == "claude-opus-5-5"
    assert overridden.model_for_provider("anthropic", "consolidation") == "claude-opus-5-5"
    assert overridden.aurora_model_for("fast") == "claude-haiku-4-5"
    assert overridden.anthropic_monthly_budget_usd == 200.0


def test_tabela_de_precos_tem_os_modelos_da_aurora():
    for model in ("claude-sonnet-5-5", "claude-haiku-5-5", "claude-opus-5-5"):
        assert llm_pricing.price_for("anthropic", model) is not None


def test_custo_com_cache_bate_com_exemplo_da_documentacao():
    # Exemplo oficial (Opus 5.5): 10k input sem cache + 40k leitura de cache +
    # 15k saída = 0,04 + 0,008 + 0,30.
    cost = llm_pricing.compute_cost(
        "anthropic", "claude-opus-5-5", input_tokens=10_000, output_tokens=15_000, cache_read_tokens=40_000
    )
    assert cost == pytest.approx(0.348)


def test_custo_escrita_de_cache_sonnet_e_snapshot_datado():
    cost = llm_pricing.compute_cost(
        "anthropic",
        "claude-sonnet-5-5-20261001",
        input_tokens=1_000_000,
        output_tokens=0,
        cache_write_tokens=1_000_000,
    )
    assert cost == pytest.approx(2.0 + 2.5)


def test_custo_haiku_muda_de_faixa_acima_de_100k_tokens():
    small = llm_pricing.compute_cost("anthropic", "claude-haiku-5-5", input_tokens=100_000, output_tokens=0)
    large = llm_pricing.compute_cost("anthropic", "claude-haiku-5-5", input_tokens=100_001, output_tokens=0)
    assert small == pytest.approx(0.01)
    assert large == pytest.approx(100_001 * 0.50 / 1_000_000)


def test_modelo_sem_preco_devolve_none():
    assert llm_pricing.compute_cost("anthropic", "modelo-inexistente", input_tokens=10, output_tokens=10) is None


# ---------------------------------------------------------------------------
# política do teto
# ---------------------------------------------------------------------------


def test_evaluate_limiares_degradacao_e_bloqueio():
    assert llm_usage.evaluate(40, 200).next_threshold == 50
    state = llm_usage.evaluate(170, 200)
    assert (state.pct, state.degraded, state.blocked, state.next_threshold) == (85.0, False, False, 100)
    assert llm_usage.evaluate(180, 200).degraded is True
    blocked = llm_usage.evaluate(200, 200)
    assert blocked.blocked and blocked.next_threshold is None


async def test_limiares_50_80_100_disparam_uma_unica_vez(recording, monkeypatch):
    monkeypatch.setattr(llm._settings, "anthropic_monthly_budget_usd", 10.0)

    async def spend(amount):
        return await llm_usage.record(
            provider="anthropic",
            model="claude-sonnet-5-5",
            role="agent",
            usage=LLMUsage(input_tokens=1, output_tokens=1, cost_usd=amount),
        )

    assert await spend(5.0) == [50]
    assert await spend(0.01) == []
    assert await spend(3.0) == [80]
    assert await spend(0.5) == []
    assert await spend(2.0) == [100]
    assert await spend(1.0) == []

    # Uso via CLI e outros provedores não contam para o teto.
    assert (
        await llm_usage.record(
            provider="cli-claude", model="claude", role="chief", usage=LLMUsage(cost_usd=50.0), source="cli"
        )
        == []
    )

    async with recording() as session:
        count = await session.scalar(select(func.count(LLMBudgetAlert.id)))
    assert count == 3
    lines = _alert_lines()
    assert [line["level"] for line in lines] == ["info", "importante", "urgente"]
    assert all({"at", "level", "title", "body"} <= set(line) for line in lines)
    assert "100%" in lines[-1]["title"]


async def test_degrada_para_fast_acima_de_90_porcento(recording, anthropic_env, monkeypatch):
    monkeypatch.setattr(llm._settings, "anthropic_monthly_budget_usd", 10.0)
    await _seed_spend(recording, 9.2)
    seen: list[str] = []

    async def fake_complete(*, system, user, model, max_tokens, timeout, api_key=None):
        seen.append(model)
        return LLMResult(
            text="ok", provider="anthropic", model=model, usage=LLMUsage(input_tokens=3, output_tokens=1, cost_usd=0.0)
        )

    monkeypatch.setattr(llm, "_complete_anthropic", fake_complete)
    await llm.complete(system="s", user="u", model="claude-sonnet-5-5", model_role="chief")
    assert seen == ["claude-haiku-5-5"]


async def test_abaixo_de_90_porcento_mantem_modelo_do_papel(recording, anthropic_env, monkeypatch):
    monkeypatch.setattr(llm._settings, "anthropic_monthly_budget_usd", 10.0)
    await _seed_spend(recording, 8.0)
    seen: list[str] = []

    async def fake_complete(*, system, user, model, max_tokens, timeout, api_key=None):
        seen.append(model)
        return LLMResult(text="ok", provider="anthropic", model=model, usage=LLMUsage(cost_usd=0.001))

    monkeypatch.setattr(llm, "_complete_anthropic", fake_complete)
    await llm.complete(system="s", user="u2", model="claude-sonnet-5-5", model_role="agent")
    assert seen == ["claude-sonnet-5-5"]
    async with recording() as session:
        rows = (await session.scalars(select(LLMUsageRecord).where(LLMUsageRecord.cost_usd == 0.001))).all()
    assert len(rows) == 1 and rows[0].role == "agent" and rows[0].source == "api"


async def test_bloqueio_100_porcento_cai_para_cli_da_assinatura(recording, anthropic_env, monkeypatch):
    monkeypatch.setattr(llm._settings, "anthropic_monthly_budget_usd", 10.0)
    await _seed_spend(recording, 10.0)

    async def must_not_call(**_kwargs):
        raise AssertionError("API bloqueada não pode ser chamada")

    async def fake_cli(*, system, user, model, max_tokens, timeout):
        return LLMResult(
            text="resposta da assinatura",
            provider="cli-claude",
            model="claude-sonnet-5-5",
            usage=LLMUsage(input_tokens=5, output_tokens=2, cost_usd=0.02),
        )

    monkeypatch.setattr(llm, "_complete_anthropic", must_not_call)
    monkeypatch.setattr(llm, "_complete_claude_cli", fake_cli)
    for _ in range(4):  # acima do limiar do circuit breaker: o bloqueio não abre circuito
        llm.clear_cache()
        assert await llm.complete(system="s", user="u", model="x", model_role="agent") == "resposta da assinatura"

    async with recording() as session:
        cli_rows = (await session.scalars(select(LLMUsageRecord).where(LLMUsageRecord.source == "cli"))).all()
    assert len(cli_rows) == 4 and all(row.cost_usd == 0.02 for row in cli_rows)
    # o gasto do CLI não entra no teto da API
    assert (await llm_usage.budget_state()).spent_usd == pytest.approx(10.0)


async def test_bloqueio_sem_cli_da_erro_claro(recording, anthropic_env, monkeypatch):
    monkeypatch.setattr(llm._settings, "anthropic_monthly_budget_usd", 10.0)
    await _seed_spend(recording, 12.0)

    async def cli_down(**_kwargs):
        raise llm.LLMUnavailable("CLI 'claude' indisponível")

    monkeypatch.setattr(llm, "_complete_claude_cli", cli_down)
    with pytest.raises(llm.BudgetExhausted, match="Orçamento mensal atingido"):
        await llm.complete(system="s", user="u", model="x", model_role="agent")
    with pytest.raises(llm.BudgetExhausted, match="Orçamento mensal atingido"):
        await llm.converse(system="s", user="u", role="fast")


# ---------------------------------------------------------------------------
# Messages API: tool use, cache e retry
# ---------------------------------------------------------------------------


async def test_loop_de_tool_use_com_agora_e_prompt_caching():
    client = FakeClient(
        [
            _tool_response(usage=_usage(100, 20, read=0, write=1000)),
            _text_response("Agora são 14h.", usage=_usage(130, 12, read=1000, write=0)),
        ]
    )
    result = await anthropic_messages.run(
        api_key="k",
        model="claude-haiku-5-5",
        system="Você é a Aurora.",
        user="Que horas são?",
        tools=[anthropic_messages.agora_tool()],
        client=client,
        sleep=_no_sleep,
    )
    assert result.text == "Agora são 14h."
    assert result.iterations == 2
    assert result.tool_calls == ("agora",)
    assert result.stop_reason == "end_turn"

    first, second = client.calls
    assert first["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert first["tools"][0]["name"] == "agora"
    assert len(first["messages"]) == 1
    assistant, tool_turn = second["messages"][1], second["messages"][2]
    assert assistant["role"] == "assistant" and assistant["content"][1]["type"] == "tool_use"
    tool_result = tool_turn["content"][0]
    assert tool_result["type"] == "tool_result" and tool_result["tool_use_id"] == "toolu_1"
    assert "timezone" in json.loads(tool_result["content"])

    usage = result.usage
    assert (usage.input_tokens, usage.output_tokens) == (230, 32)
    assert (usage.cache_read_tokens, usage.cache_write_tokens) == (1000, 1000)
    expected = llm_pricing.compute_cost(
        "anthropic", "claude-haiku-5-5", input_tokens=100, output_tokens=20, cache_write_tokens=1000
    ) + llm_pricing.compute_cost(
        "anthropic", "claude-haiku-5-5", input_tokens=130, output_tokens=12, cache_read_tokens=1000
    )
    assert usage.cost_usd == pytest.approx(expected)


async def test_loop_de_tool_use_respeita_limite_de_iteracoes():
    client = FakeClient([_tool_response() for _ in range(3)])
    result = await anthropic_messages.run(
        api_key="k",
        model="claude-haiku-5-5",
        system="s",
        user="u",
        tools=[anthropic_messages.agora_tool()],
        max_iterations=3,
        client=client,
        sleep=_no_sleep,
    )
    assert len(client.calls) == 3
    assert result.stop_reason == "max_iterations"
    assert result.tool_calls == ("agora", "agora")


async def test_ferramenta_desconhecida_volta_como_erro_para_o_modelo():
    client = FakeClient([_tool_response(name="apagar_tudo"), _text_response("Não posso.")])
    result = await anthropic_messages.run(
        api_key="k",
        model="claude-haiku-5-5",
        system="s",
        user="u",
        tools=[anthropic_messages.agora_tool()],
        client=client,
        sleep=_no_sleep,
    )
    tool_result = client.calls[1]["messages"][2]["content"][0]
    assert tool_result["is_error"] is True
    assert result.text == "Não posso."


async def test_sem_cache_quando_desligado():
    client = FakeClient([_text_response("oi")])
    await anthropic_messages.run(
        api_key="k", model="claude-haiku-5-5", system="s", user="u", cache_system=False, client=client
    )
    assert client.calls[0]["system"] == "s"
    assert "tools" not in client.calls[0]


async def test_retry_em_429_e_529_com_backoff_e_retry_after():
    delays: list[float] = []

    async def record_sleep(delay):
        delays.append(delay)

    client = FakeClient([FakeStatusError(429, retry_after=2), FakeStatusError(529), _text_response("ok")])
    result = await anthropic_messages.run(
        api_key="k",
        model="claude-haiku-5-5",
        system="s",
        user="u",
        max_retries=3,
        retry_base_seconds=1.0,
        client=client,
        sleep=record_sleep,
    )
    assert result.text == "ok"
    assert len(client.calls) == 3
    assert delays[0] == 2.0  # retry-after do 429
    assert 2.0 <= delays[1] <= 2.5  # base * 2**1 + jitter


async def test_retry_desiste_apos_limite_e_nao_repete_400():
    client = FakeClient([FakeStatusError(503), FakeStatusError(503)])
    with pytest.raises(FakeStatusError):
        await anthropic_messages.run(
            api_key="k", model="m", system="s", user="u", max_retries=1, client=client, sleep=_no_sleep
        )
    assert len(client.calls) == 2

    bad = FakeClient([FakeStatusError(400), _text_response("nunca")])
    with pytest.raises(FakeStatusError):
        await anthropic_messages.run(api_key="k", model="m", system="s", user="u", client=bad, sleep=_no_sleep)
    assert len(bad.calls) == 1


async def test_complete_anthropic_ponta_a_ponta_com_cliente_dublê(anthropic_env, monkeypatch):
    client = FakeClient([_text_response("resposta", model="claude-sonnet-5-5", usage=_usage(1000, 100))])
    monkeypatch.setattr(anthropic_messages, "make_client", lambda api_key, timeout: client)
    text = await llm.complete(system="sistema", user="pergunta", model="claude-sonnet-5-5", model_role="agent")
    assert text == "resposta"
    assert client.calls[0]["model"] == "claude-sonnet-5-5"
    assert client.calls[0]["system"][0]["cache_control"] == {"type": "ephemeral"}


# ---------------------------------------------------------------------------
# CLI da assinatura
# ---------------------------------------------------------------------------


def test_metadados_de_custo_do_claude_cli():
    stdout = json.dumps(
        {
            "result": "oi",
            "total_cost_usd": 0.0123,
            "usage": {"input_tokens": 10, "output_tokens": 4, "cache_read_input_tokens": 900},
            "modelUsage": {"claude-sonnet-5-5": {}},
        }
    )
    meta = desktop_host._claude_usage_meta(stdout)
    assert meta["cost_usd"] == pytest.approx(0.0123)
    assert meta["usage"] == {"input_tokens": 10, "output_tokens": 4, "cache_read_tokens": 900}
    assert meta["model"] == "claude-sonnet-5-5"
    assert desktop_host._claude_usage_meta("texto solto") == {}


async def test_complete_cli_repassa_custo_estimado(monkeypatch):
    async def fake_cli_chat(**_kwargs):
        return {"text": "oi", "agent": "claude", "cost_usd": 0.5, "usage": {"input_tokens": 7}}

    monkeypatch.setattr(desktop_host, "cli_chat", fake_cli_chat)
    result = await llm._complete_claude_cli(system="s", user="u", model="", max_tokens=10, timeout=5)
    assert result.usage.cost_usd == 0.5 and result.usage.input_tokens == 7


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------


async def test_status_exige_autenticacao(session_factory):
    from httpx import ASGITransport, AsyncClient

    from app.main import app

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as anonymous:
        assert (await anonymous.get("/api/aurora/brain/status")).status_code == 401
        assert (await anonymous.post("/api/aurora/brain/test")).status_code == 401


async def test_status_nao_vaza_chave(client, recording, monkeypatch):
    secret = "sk-ant-api03-SEGREDO-NAO-PODE-VAZAR"
    monkeypatch.setattr(llm._settings, "anthropic_api_key", secret)
    monkeypatch.setattr(llm._settings, "anthropic_monthly_budget_usd", 200.0)
    monkeypatch.setattr(ai_provider_store, "_cached_snapshot", None)
    monkeypatch.setenv("DESKTOP_HOST_CONTROL_ENABLED", "false")
    await _seed_spend(recording, 50.0)

    response = await client.get("/api/aurora/brain/status")
    assert response.status_code == 200
    assert secret not in response.text and "SEGREDO" not in response.text
    body = response.json()
    assert body["anthropic_key_configured"] is True
    assert body["models"]["fast"] == "claude-haiku-5-5"
    assert body["budget"]["spent_usd"] == pytest.approx(50.0)
    assert body["budget"]["pct"] == pytest.approx(25.0)
    assert body["budget"]["next_threshold"] == 50
    assert body["cli"] == {"agent": "claude", "enabled": False, "available": False, "via": "local"}


async def test_brain_test_sem_chave_explica_configuracao(client, monkeypatch):
    monkeypatch.setattr(llm._settings, "anthropic_api_key", "")
    monkeypatch.setattr(ai_provider_store, "_cached_snapshot", None)
    body = (await client.post("/api/aurora/brain/test")).json()
    assert body["ok"] is False
    assert body["error_kind"] == "configuration"
    assert "ANTHROPIC_API_KEY" in body["message"]


async def test_brain_test_com_tool_agora_registra_uso(client, recording, monkeypatch):
    monkeypatch.setattr(llm._settings, "anthropic_api_key", "test-key")
    monkeypatch.setattr(ai_provider_store, "_cached_snapshot", None)
    fake = FakeClient([_tool_response(usage=_usage(50, 10)), _text_response("São 14h.", usage=_usage(60, 6))])
    monkeypatch.setattr(anthropic_messages, "make_client", lambda api_key, timeout: fake)

    body = (await client.post("/api/aurora/brain/test")).json()
    assert body["ok"] is True
    assert body["model"] == "claude-haiku-5-5" and body["source"] == "api"
    assert body["tool_calls"] == ["agora"] and body["iterations"] == 2
    assert (body["input_tokens"], body["output_tokens"]) == (110, 16)
    assert body["cost_usd"] == pytest.approx((110 * 0.10 + 16 * 0.50) / 1_000_000)
    async with recording() as session:
        row = await session.scalar(select(LLMUsageRecord).where(LLMUsageRecord.role == "fast"))
    assert row is not None and row.provider == "anthropic" and row.input_tokens == 110
