"""Aurora · Cérebro por assinatura (ADR 0022): CLI `claude` substituído por scripts de teste.

Sem rede e sem a CLI real: cada teste grava um script bash que registra stdin/argv/env e devolve
o JSON que `claude --print --output-format json` devolveria.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import SecretStr
from sqlalchemy import select

from app.config import Settings
from app.models import LLMUsageRecord
from app.services import ai_provider_store, anthropic_messages, claude_cli, llm, llm_usage

TOKEN = "tok-secret-123"
AGORA = anthropic_messages.agora_tool()


def payload(text: str, *, error: bool = False, usage: dict | None = None) -> dict:
    return {
        "type": "result",
        "is_error": error,
        "result": text,
        "usage": usage
        or {
            "input_tokens": 10,
            "cache_creation_input_tokens": 100,
            "cache_read_input_tokens": 200,
            "output_tokens": 7,
        },
        "total_cost_usd": 0.02,
        "modelUsage": {"claude-haiku-5-5": {"costUSD": 0.02}},
    }


def tool_payload(name: str = "agora", arguments: dict | None = None) -> dict:
    return payload(
        json.dumps({"tool": name, "arguments": arguments or {}}), usage={"input_tokens": 5, "output_tokens": 3}
    )


def fake_cli(path: Path, responses: list[dict | str], *, code: int = 0, extra: str = "") -> Path:
    """Script que responde `responses[n-1]` na n-ésima chamada (a última se repete)."""
    for index, item in enumerate(responses, start=1):
        text = item if isinstance(item, str) else json.dumps(item)
        (path / f"resp-{index}.json").write_text(text, encoding="utf-8")
    script = path / "claude"
    script.write_text(
        "#!/usr/bin/env bash\n"
        'if [ "${1:-}" = "--version" ]; then echo "2.1.325 (Claude Code)"; exit 0; fi\n'
        f'D="{path}"\n'
        'n=$(cat "$D/n" 2>/dev/null || echo 0); n=$((n+1)); echo $n > "$D/n"\n'
        'cat > "$D/stdin-$n.txt"\n'
        'printf "%s\\n" "$@" > "$D/argv-$n.txt"\n'
        'env > "$D/env-$n.txt"\n'
        'pwd > "$D/cwd-$n.txt"; ls -A > "$D/ls-$n.txt"\n'
        f"{extra}\n"
        f'r="$D/resp-$n.json"; [ -f "$r" ] || r="$D/resp-{len(responses)}.json"\n'
        'cat "$r"\n'
        f"exit {code}\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    return script


@pytest.fixture(autouse=True)
def _cli_defaults(monkeypatch):
    settings = llm._settings
    monkeypatch.setattr(settings, "aurora_llm_provider", "claude_cli")
    monkeypatch.setattr(settings, "claude_code_oauth_token", SecretStr(TOKEN))
    monkeypatch.setattr(settings, "anthropic_api_key", "")
    monkeypatch.setattr(settings, "claude_model_chief", "")
    monkeypatch.setattr(settings, "claude_model_agent", "")
    monkeypatch.setattr(settings, "claude_model_fast", "")
    monkeypatch.setattr(ai_provider_store, "_cached_snapshot", None)
    claude_cli.reset_state()
    llm._last_route.update(active=None, fallback_reason=None)
    llm.clear_cache()
    yield
    claude_cli.reset_state()
    llm._last_route.update(active=None, fallback_reason=None)


@pytest.fixture
def cli(tmp_path, monkeypatch):
    def install(responses, **kwargs) -> Path:
        script = fake_cli(tmp_path, responses, **kwargs)
        monkeypatch.setattr(llm._settings, "claude_cli_path", str(script))
        return tmp_path

    return install


@pytest.fixture
def recording(session_factory, monkeypatch):
    monkeypatch.setattr(llm_usage, "_recording_enabled", True)
    return session_factory


def _stdin(path: Path, n: int = 1) -> str:
    return (path / f"stdin-{n}.txt").read_text(encoding="utf-8")


def _calls(path: Path) -> int:
    return int((path / "n").read_text()) if (path / "n").exists() else 0


# ---------------------------------------------------------------------------
# prompt
# ---------------------------------------------------------------------------


def test_flatten_rotula_papeis_tool_use_e_schema():
    messages = [
        {"role": "user", "content": "oi"},
        {"role": "assistant", "content": "olá"},
        {"role": "user", "content": [{"type": "text", "text": "que horas?"}]},
        {"role": "assistant", "content": [{"type": "tool_use", "id": "t1", "name": "agora", "input": {}}]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": '{"iso": "x"}'}]},
    ]
    schema = {"type": "object", "required": ["resumo"]}
    system, prompt = claude_cli.flatten("Você é a Aurora.", messages, [AGORA], schema, "saida")
    assert "Usuário: oi" in prompt and "Assistente: olá" in prompt and "Usuário: que horas?" in prompt
    assert 'Assistente chamou a ferramenta: {"tool": "agora", "arguments": {}}' in prompt
    assert 'Resultado da ferramenta: {"iso": "x"}' in prompt
    # catálogo de ferramentas no system (estável entre turnos), nunca depois do histórico
    assert system.startswith("Você é a Aurora.")
    assert "## Ferramentas disponíveis" in system and "- agora:" in system and '{"tool": "<nome>"' in system
    assert "Ferramentas" not in prompt
    assert "'saida'" in prompt and '"required": ["resumo"]' in prompt


def test_flatten_sem_system_usa_padrao_e_sem_tools_nao_anuncia_protocolo():
    system, prompt = claude_cli.flatten("  ", [{"role": "user", "content": "oi"}])
    assert system and "Ferramentas" not in prompt


def test_system_com_ferramentas_e_deterministico_entre_turnos():
    um = [{"role": "user", "content": "oi"}]
    dois = [*um, {"role": "assistant", "content": "olá"}, {"role": "user", "content": "e agora?"}]
    desordenada = anthropic_messages.ToolSpec(
        name="t", description="d", input_schema={"type": "object", "b": 1, "a": 2}, handler=AGORA.handler
    )
    ordenada = anthropic_messages.ToolSpec(
        name="t", description="d", input_schema={"a": 2, "b": 1, "type": "object"}, handler=AGORA.handler
    )
    assert claude_cli.flatten("S", um, [AGORA])[0] == claude_cli.flatten("S", dois, [AGORA])[0]
    assert claude_cli.flatten("S", um, [desordenada])[0] == claude_cli.flatten("S", um, [ordenada])[0]


def test_base_env_desliga_autoupdate_e_trafego_nao_essencial():
    env = claude_cli.base_env("/tmp/x")
    assert env["DISABLE_AUTOUPDATER"] == "1"
    assert env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] == "1"


async def test_warmup_roda_o_probe_sem_propagar_erro(monkeypatch):
    monkeypatch.setattr(claude_cli, "resolve_cli_path", lambda: None)
    assert await claude_cli.warmup() is False  # CLI ausente: não levanta

    async def boom():
        raise OSError("exec format error")

    monkeypatch.setattr(claude_cli, "cli_version", boom)
    assert await claude_cli.warmup() is False

    async def ok():
        return "2.1.325"

    monkeypatch.setattr(claude_cli, "cli_version", ok)
    assert await claude_cli.warmup() is True


def test_tool_call_so_vale_quando_a_resposta_inteira_e_o_json():
    assert claude_cli.parse_tool_call('{"tool": "agora", "arguments": {}}') == ("agora", {})
    assert claude_cli.parse_tool_call('```json\n{"tool": "x", "arguments": {"a": 1}}\n```') == ("x", {"a": 1})
    assert claude_cli.parse_tool_call('Claro: {"tool": "agora"} pronto') is None
    assert claude_cli.parse_tool_call("São 14h.") is None


# ---------------------------------------------------------------------------
# laço de ferramentas
# ---------------------------------------------------------------------------


async def test_run_executa_tool_call_agora_e_devolve_texto_final(cli):
    path = cli([tool_payload(), payload("São 14h.")])
    result = await claude_cli.run(system="Aurora", user="Que horas são?", model="haiku", tools=[AGORA])
    assert result.text == "São 14h."
    assert result.tool_calls == ("agora",) and result.iterations == 2 and result.stop_reason == "end_turn"
    assert result.model == "claude-haiku-5-5"
    assert "Resultado da ferramenta" in _stdin(path, 2) and '"timezone"' in _stdin(path, 2)
    # tokens somados das duas rodadas (cache conta como entrada); assinatura: custo 0
    assert (result.usage.input_tokens, result.usage.output_tokens) == (5 + 310, 3 + 7)
    assert result.usage.cost_usd == 0.0


async def test_ferramenta_desconhecida_volta_como_erro_e_laco_continua(cli):
    path = cli([tool_payload("nao_existe"), payload("Não consegui.")])
    result = await claude_cli.run(system="A", user="x", model="haiku", tools=[AGORA])
    assert result.text == "Não consegui." and result.tool_calls == ("nao_existe",)
    assert "Ferramenta desconhecida" in _stdin(path, 2) and "(erro)" in _stdin(path, 2)


async def test_limite_de_rodadas_tira_as_ferramentas_na_ultima(cli):
    path = cli([tool_payload(), tool_payload(), payload("Resposta final.")])
    result = await claude_cli.run(system="A", user="x", model="haiku", tools=[AGORA], max_iterations=3)
    assert result.text == "Resposta final." and result.iterations == 3
    # catálogo agora vive no system (argv `--system-prompt`), não no stdin
    assert "Ferramentas disponíveis" in (path / "argv-2.txt").read_text()
    assert "Ferramentas disponíveis" not in (path / "argv-3.txt").read_text()
    assert "Ferramentas disponíveis" not in _stdin(path, 2)


async def test_saida_estruturada_e_revalidada(cli):
    schema = {"type": "object", "required": ["resumo"], "properties": {"resumo": {"type": "string"}}}
    path = cli([payload('{"outra": 1}'), payload('```json\n{"resumo": "ok"}\n```')])
    result = await claude_cli.run(system="A", user="x", model="haiku", schema=schema, max_iterations=3)
    assert json.loads(result.text) == {"resumo": "ok"} and result.iterations == 2
    assert "inválida" in _stdin(path, 2)

    cli([payload("sem json")], code=0)
    with pytest.raises(claude_cli.ClaudeCliError) as exc:
        await claude_cli.run(system="A", user="x", model="haiku", schema=schema, max_iterations=1)
    assert exc.value.kind == "invalid_output"


# ---------------------------------------------------------------------------
# erros tipados
# ---------------------------------------------------------------------------


async def test_not_logged_in_vira_mensagem_clara_sem_vazar_detalhe(cli):
    cli([payload("Not logged in · Please run /login", error=True)], code=1)
    with pytest.raises(claude_cli.ClaudeCliError) as exc:
        await claude_cli.run(system="A", user="x", model="haiku")
    assert exc.value.kind == "auth" and not exc.value.fallback_eligible
    assert "claude setup-token" in exc.value.message and "CLAUDE_CODE_OAUTH_TOKEN" in exc.value.message


async def test_sem_token_nao_chama_a_cli(cli, monkeypatch):
    path = cli([payload("ok")])
    monkeypatch.setattr(llm._settings, "claude_code_oauth_token", SecretStr(""))
    with pytest.raises(claude_cli.ClaudeCliError) as exc:
        await claude_cli.run(system="A", user="x", model="haiku")
    assert exc.value.kind == "not_configured" and exc.value.fallback_eligible
    assert "claude setup-token" in exc.value.message
    assert _calls(path) == 0


async def test_cota_rate_limit_e_indisponibilidade(cli, monkeypatch):
    cli([payload("Claude AI usage limit reached|1768000000", error=True)], code=1)
    with pytest.raises(claude_cli.ClaudeCliError) as exc:
        await claude_cli.run(system="A", user="x", model="haiku")
    assert exc.value.kind == "quota" and exc.value.fallback_eligible

    monkeypatch.setattr(llm._settings, "claude_cli_path", "/nao/existe/claude")
    with pytest.raises(claude_cli.ClaudeCliError) as exc:
        await claude_cli.run(system="A", user="x", model="haiku")
    assert exc.value.kind == "unavailable" and "AI_CLIS=claude" in exc.value.message


async def test_timeout_mata_o_processo_e_nao_e_elegivel_a_fallback(cli):
    cli([payload("ok")], extra="sleep 5")
    with pytest.raises(claude_cli.ClaudeCliError) as exc:
        await claude_cli.run(system="A", user="x", model="haiku", timeout=1)
    assert exc.value.kind == "timeout" and not exc.value.fallback_eligible


async def test_token_nunca_aparece_na_mensagem_de_erro(cli):
    cli([payload(f"falhou com {TOKEN} no meio", error=True)], code=1)
    with pytest.raises(claude_cli.ClaudeCliError) as exc:
        await claude_cli.run(system="A", user="x", model="haiku")
    assert TOKEN not in exc.value.message and "***" in exc.value.message


# ---------------------------------------------------------------------------
# isolamento do processo
# ---------------------------------------------------------------------------


async def test_env_minimo_nao_vaza_segredos_do_app(cli, monkeypatch):
    for name, value in {
        "ANTHROPIC_API_KEY": "sk-ant-api-xyz",
        "AUTH_JWT_SECRET": "jwt-secret",
        "DATABASE_URL": "pg://x",
    }.items():
        monkeypatch.setenv(name, value)
    path = cli([payload("ok")])
    await claude_cli.run(system="A", user="x", model="haiku")
    env = dict(line.split("=", 1) for line in (path / "env-1.txt").read_text().splitlines() if "=" in line)
    for forbidden in ("ANTHROPIC_API_KEY", "AUTH_JWT_SECRET", "DATABASE_URL"):
        assert forbidden not in env
    assert env["CLAUDE_CODE_OAUTH_TOKEN"] == TOKEN
    assert env["TERM"] == "dumb" and env["NO_COLOR"] == "1"
    assert "aurora-claude-" in env["HOME"] and env["HOME"] != str(Path.home())
    assert "sk-ant-api-xyz" not in (path / "env-1.txt").read_text()
    # cwd temporário e vazio
    assert (path / "cwd-1.txt").read_text().strip() != str(Path.cwd())
    assert (path / "ls-1.txt").read_text().strip() == ""


async def test_argv_sem_ferramentas_mcp_nem_settings(cli):
    path = cli([payload("ok")])
    await claude_cli.run(system="Sistema da Aurora.", user="x", model="haiku")
    argv = (path / "argv-1.txt").read_text().splitlines()
    for flag in (
        "--print",
        "--strict-mcp-config",
        "--exclude-dynamic-system-prompt-sections",
        "--no-session-persistence",
    ):
        assert flag in argv
    assert argv[argv.index("--output-format") + 1] == "json"
    assert argv[argv.index("--model") + 1] == "haiku"
    assert argv[argv.index("--tools") + 1] == ""
    assert argv[argv.index("--setting-sources") + 1] == ""
    assert argv[argv.index("--system-prompt") + 1] == "Sistema da Aurora."
    assert "x" not in argv[argv.index("--system-prompt") + 2 :]  # prompt vai por stdin, não por argv
    assert _stdin(path).strip() == "Usuário: x"


# ---------------------------------------------------------------------------
# modelos
# ---------------------------------------------------------------------------


def test_modelos_por_papel_aliases_e_ids_completos(monkeypatch):
    settings = Settings(_env_file=None)
    assert settings.aurora_llm_provider == "claude_cli"
    assert [settings.claude_model_for(r) for r in ("chief", "agent", "consolidation", "fast")] == [
        "sonnet",
        "sonnet",
        "sonnet",
        "haiku",
    ]
    monkeypatch.setenv("CLAUDE_MODEL_CHIEF", "opus")
    monkeypatch.setenv("CLAUDE_MODEL_AGENT", "claude-sonnet-5-5")
    monkeypatch.setenv("CLAUDE_MODEL_FAST", "claude-haiku-5-5")
    custom = Settings(_env_file=None)
    assert custom.claude_model_for("chief") == "opus"
    assert custom.claude_model_for("consolidation") == "opus"  # consolidation segue o chief
    assert custom.claude_model_for("agent") == "claude-sonnet-5-5"
    assert custom.claude_model_for("fast") == "claude-haiku-5-5"
    with pytest.raises(ValueError):
        custom.claude_model_for("inexistente")


async def test_converse_usa_o_modelo_do_papel_no_argv(cli):
    path = cli([payload("ok"), payload("ok")])
    await llm.converse(system="A", user="x", role="fast")
    await llm.converse(system="A", user="x", role="consolidation")
    assert "haiku" in (path / "argv-1.txt").read_text().splitlines()
    assert "sonnet" in (path / "argv-2.txt").read_text().splitlines()


# ---------------------------------------------------------------------------
# converse: contabilidade e fallback
# ---------------------------------------------------------------------------


async def test_converse_registra_uso_claude_cli_com_custo_zero(cli, recording):
    cli([tool_payload(), payload("São 14h.")])
    result = await llm.converse(system="A", user="x", role="fast", tools=[AGORA], max_iterations=3)
    assert result.provider == "claude_cli" and result.source == "claude_cli" and result.fallback_reason is None
    assert result.tool_calls == ("agora",) and result.text == "São 14h."
    async with recording() as session:
        rows = (await session.scalars(select(LLMUsageRecord))).all()
        by_provider = await llm_usage.month_by_provider(session)
    assert len(rows) == 1
    row = rows[0]
    assert (row.provider, row.source, row.ok, row.role) == ("claude_cli", "cli", True, "fast")
    assert row.cost_usd == 0.0 and (row.input_tokens, row.output_tokens) == (315, 10)
    assert by_provider["claude_cli"] == {"calls": 1, "input_tokens": 315, "output_tokens": 10, "cost_usd": 0.0}
    # assinatura não conta no teto da API
    assert (await llm_usage.budget_state()).spent_usd == 0.0
    assert llm.last_brain_route() == {"active": "claude_cli", "fallback_reason": None}


async def test_modo_claude_cli_nunca_chama_a_api_e_levanta_erro_tipado(cli, monkeypatch):
    cli([payload("Not logged in", error=True)], code=1)
    monkeypatch.setattr(llm._settings, "anthropic_api_key", "k")
    called = []
    monkeypatch.setattr(anthropic_messages, "make_client", lambda *_a, **_k: called.append(1))
    with pytest.raises(llm.SubscriptionError) as exc:
        await llm.converse(system="A", user="x", role="fast")
    assert exc.value.kind == "auth" and "claude setup-token" in str(exc.value)
    assert called == []


class _ApiClient:
    def __init__(self):
        self.calls = 0
        self.messages = self

    async def create(self, **_kwargs):
        self.calls += 1
        return SimpleNamespace(
            id="m1",
            model="claude-haiku-5-5",
            stop_reason="end_turn",
            content=[SimpleNamespace(type="text", text="via api")],
            usage=SimpleNamespace(
                input_tokens=10, output_tokens=5, cache_read_input_tokens=0, cache_creation_input_tokens=0
            ),
        )


@pytest.fixture
def auto_mode(monkeypatch):
    monkeypatch.setattr(llm._settings, "aurora_llm_provider", "auto")
    monkeypatch.setattr(llm._settings, "anthropic_api_key", "k")
    client = _ApiClient()
    monkeypatch.setattr(anthropic_messages, "make_client", lambda *_a, **_k: client)
    return client


@pytest.mark.parametrize(
    ("body", "code", "kind"),
    [
        (payload("Claude AI usage limit reached", error=True), 1, "quota"),
        (payload("rate limit exceeded (429)", error=True), 1, "quota"),
    ],
)
async def test_auto_cai_para_a_api_em_cota(cli, auto_mode, body, code, kind):
    cli([body], code=code)
    result = await llm.converse(system="A", user="x", role="fast")
    assert result.provider == "anthropic" and result.source == "api" and result.text == "via api"
    assert result.fallback_reason and f"claude_cli ({kind})" in result.fallback_reason
    assert auto_mode.calls == 1
    assert llm.last_brain_route() == {"active": "anthropic_api", "fallback_reason": result.fallback_reason}
    assert claude_cli.connection_state()["ok"] is False


async def test_auto_cai_para_a_api_quando_o_cli_esta_indisponivel_ou_sem_token(cli, auto_mode, monkeypatch):
    monkeypatch.setattr(llm._settings, "claude_cli_path", "/nao/existe/claude")
    result = await llm.converse(system="A", user="x", role="fast")
    assert result.source == "api" and "claude_cli (unavailable)" in (result.fallback_reason or "")

    cli([payload("ok")])
    monkeypatch.setattr(llm._settings, "claude_code_oauth_token", SecretStr(""))
    result = await llm.converse(system="A", user="x", role="fast")
    assert result.source == "api" and "claude_cli (not_configured)" in (result.fallback_reason or "")
    assert auto_mode.calls == 2


@pytest.mark.parametrize(
    ("body", "code", "extra", "kind"),
    [
        (payload("Not logged in", error=True), 1, "", "auth"),
        (payload("ok"), 0, "sleep 5", "timeout"),
        (payload("erro estranho qualquer", error=True), 1, "", "error"),
    ],
)
async def test_auto_nao_cai_para_a_api_em_outros_erros(cli, auto_mode, monkeypatch, body, code, extra, kind):
    cli([body], code=code, extra=extra)
    if kind == "timeout":
        monkeypatch.setattr(llm._settings, "llm_request_timeout_seconds", 1.0)
    with pytest.raises(llm.SubscriptionError) as exc:
        await llm.converse(system="A", user="x", role="fast", timeout=1 if kind == "timeout" else None)
    assert exc.value.kind == kind
    assert auto_mode.calls == 0


async def test_auto_sem_chave_da_api_devolve_o_erro_da_assinatura(cli, monkeypatch):
    monkeypatch.setattr(llm._settings, "aurora_llm_provider", "auto")
    cli([payload("usage limit reached", error=True)], code=1)
    with pytest.raises(llm.SubscriptionError) as exc:
        await llm.converse(system="A", user="x", role="fast")
    assert exc.value.kind == "quota" and "ANTHROPIC_API_KEY" in str(exc.value)


async def test_cota_no_modo_claude_cli_usa_o_cli_do_host_como_terceira_opcao(cli, monkeypatch):
    cli([payload("usage limit reached", error=True)], code=1)
    seen = {}

    async def fake_host(*, system, user, model, max_tokens, timeout):
        seen["user"] = user
        return llm.LLMResult(text="via host", provider="cli-claude", model="claude-x")

    monkeypatch.setattr(llm, "_complete_claude_cli", fake_host)
    result = await llm.converse(system="A", user="oi", role="fast", history=[{"role": "user", "content": "antes"}])
    assert (
        result.text == "via host" and result.source == "cli" and "claude_cli (quota)" in (result.fallback_reason or "")
    )
    assert llm.last_brain_route()["active"] == "host_cli"
    assert "antes" in seen["user"]


# ---------------------------------------------------------------------------
# endpoints
# ---------------------------------------------------------------------------


async def test_status_contrato_novo_sem_expor_o_token(client, cli):
    cli([payload("ok")])
    body = (await client.get("/api/aurora/brain/status")).json()
    # campos antigos continuam
    for key in ("provider_active", "anthropic_key_configured", "models", "budget", "usage_month", "cli"):
        assert key in body
    assert body["brain_provider"] == {"configured": "claude_cli", "active": None, "fallback_reason": None}
    sub = body["subscription"]
    assert sub["token_configured"] is True and sub["cli_installed"] is True
    assert sub["cli_version"] == "2.1.325" and sub["connected"] is False and sub["checked_at"] is None
    assert "não testada" in sub["message"]
    assert body["usage_by_provider"] == {}
    assert TOKEN not in json.dumps(body)


async def test_status_sem_token_e_sem_cli(client, monkeypatch):
    monkeypatch.setattr(llm._settings, "claude_code_oauth_token", SecretStr(""))
    monkeypatch.setattr(llm._settings, "claude_cli_path", "/nao/existe/claude")
    sub = (await client.get("/api/aurora/brain/status")).json()["subscription"]
    assert sub["token_configured"] is False and sub["cli_installed"] is False
    assert sub["cli_version"] is None and sub["connected"] is False
    assert "claude setup-token" in sub["message"]


async def test_post_test_exercita_a_cli_e_atualiza_connected(client, cli, recording):
    path = cli([tool_payload(), payload("São 14h.")])
    body = (await client.post("/api/aurora/brain/test")).json()
    assert body["ok"] is True and body["source"] == "claude_cli" and body["provider"] == "claude_cli"
    assert body["model"] == "claude-haiku-5-5" and body["tool_calls"] == ["agora"] and body["iterations"] == 2
    assert body["cost_usd"] == 0.0 and body["fallback_reason"] is None
    assert (body["input_tokens"], body["output_tokens"]) == (315, 10)
    assert "haiku" in (path / "argv-1.txt").read_text().splitlines()

    status = (await client.get("/api/aurora/brain/status")).json()
    assert status["subscription"]["connected"] is True and status["subscription"]["checked_at"]
    assert status["brain_provider"] == {"configured": "claude_cli", "active": "claude_cli", "fallback_reason": None}
    assert status["usage_by_provider"]["claude_cli"]["calls"] == 1
    assert status["usage_by_provider"]["claude_cli"]["cost_usd"] == 0.0
    assert _calls(path) == 2  # o GET de status não faz chamada de modelo


async def test_post_test_com_cli_deslogado_explica_e_marca_desconectado(client, cli):
    cli([payload("Not logged in · Please run /login", error=True)], code=1)
    body = (await client.post("/api/aurora/brain/test")).json()
    assert body["ok"] is False and body["error_kind"] == "auth" and body["provider"] == "claude_cli"
    assert "claude setup-token" in body["message"] and body["fallback_reason"] is None
    sub = (await client.get("/api/aurora/brain/status")).json()["subscription"]
    assert sub["connected"] is False and "falhou" in sub["message"] and TOKEN not in json.dumps(sub)


async def test_post_test_em_auto_informa_o_fallback_reason(client, cli, auto_mode):
    cli([payload("usage limit reached", error=True)], code=1)
    body = (await client.post("/api/aurora/brain/test")).json()
    assert body["ok"] is True and body["source"] == "api" and body["provider"] == "anthropic"
    assert "claude_cli (quota)" in body["fallback_reason"]
    status = (await client.get("/api/aurora/brain/status")).json()
    assert status["brain_provider"]["configured"] == "auto" and status["brain_provider"]["active"] == "anthropic_api"
    assert status["brain_provider"]["fallback_reason"] == body["fallback_reason"]


def test_conexao_expira_apos_o_ttl(monkeypatch):
    claude_cli.record_check(True, "ok")
    assert claude_cli.connection_state()["fresh"] is True
    now = claude_cli.time.monotonic()
    monkeypatch.setattr(claude_cli.time, "monotonic", lambda: now + claude_cli.CONNECTION_TTL_SECONDS + 1)
    assert claude_cli.connection_state()["fresh"] is False


async def test_spawn_sobrevive_a_processo_que_sai_antes_de_ler_o_stdin():
    """CLI quebrado (binário nativo ausente) morre na hora: vira erro tipado, não RuntimeError."""
    argv = ["sh", "-c", "echo 'Error: claude native binary not installed.' >&2; exit 1"]
    stdout, stderr, code = await claude_cli._spawn(argv, "x" * 2_000_000, {"PATH": "/usr/bin:/bin"}, "/tmp", 10)
    assert code == 1 and "native binary not installed" in stderr
    with pytest.raises(claude_cli.ClaudeCliError) as caught:
        claude_cli._parse_reply(stdout, stderr, code, "sonnet", "")
    assert caught.value.kind == "unavailable" and caught.value.fallback_eligible
    assert "código 1" in caught.value.message


async def test_communicate_trata_runtime_error_do_transporte_fechado():
    import asyncio

    class FakeProcess:
        def __init__(self):
            self.stdout = asyncio.StreamReader()
            self.stderr = asyncio.StreamReader()
            self.stdout.feed_eof()
            self.stderr.feed_data(b"falhou cedo")
            self.stderr.feed_eof()
            self.waited = False

        async def communicate(self, _data):
            raise RuntimeError("unable to perform operation on <WriteUnixTransport closed=True>; the handler is closed")

        async def wait(self):
            self.waited = True

    process = FakeProcess()
    stdout, stderr = await claude_cli._communicate(process, "oi")
    assert stdout == b"" and stderr == b"falhou cedo" and process.waited


def test_codigo_de_saida_sem_detalhe_aparece_na_mensagem():
    with pytest.raises(claude_cli.ClaudeCliError) as caught:
        claude_cli._parse_reply("", "", 3, "sonnet", "")
    assert "código 3" in caught.value.message
