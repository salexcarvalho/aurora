"""Perfil `studio` do CLI e `llm.studio_complete` (ADR 0027): só assinatura, sem fallback, sem credencial de API.

O CLI real nunca roda: um script bash registra argv/env/stdin e devolve o JSON de `claude --print`.
"""

from __future__ import annotations

import asyncio
import json
import os
import stat
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select

from app.config import get_settings
from app.models import LLMUsageRecord
from app.services import claude_cli, llm, llm_usage

TOKEN = "tok-secret-123"
API_KEYS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "OPENROUTER_API_KEY")
USAGE = {"input_tokens": 10, "cache_creation_input_tokens": 100, "cache_read_input_tokens": 200, "output_tokens": 7}
REVIEW = {"gaps": [{"text": "g"}], "risks": [], "open_questions": []}
SCHEMA = {"required": ["gaps"], "properties": {"gaps": {"type": "array"}}}


def _result(data: dict | str, *, error: bool = False) -> str:
    text = data if isinstance(data, str) else json.dumps(data)
    return json.dumps(
        {"type": "result", "is_error": error, "result": text, "usage": USAGE, "modelUsage": {"claude-sonnet-5-5": {}}}
    )


def _fake_cli(path: Path, reply: str, *, extra: str = "", code: int = 0) -> str:
    script = path / "claude"
    (path / "reply.json").write_text(reply, encoding="utf-8")
    script.write_text(
        "#!/usr/bin/env bash\n"
        f'D="{path}"\n'
        'cat > "$D/stdin.txt"\n'
        'printf "%s\\n" "$@" > "$D/argv.txt"\n'
        'env > "$D/env.txt"\n'
        'echo $$ > "$D/pid"\n'
        f"{extra}\n"
        'cat "$D/reply.json"\n'
        f"exit {code}\n",
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return str(script)


@pytest.fixture(autouse=True)
def _studio_settings(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "claude_code_oauth_token", SecretStr(TOKEN))
    monkeypatch.setattr(settings, "aurora_llm_provider", "claude_cli")
    claude_cli.reset_state()
    yield
    claude_cli.reset_state()


@pytest.fixture
def cli(tmp_path, monkeypatch):
    def install(reply: str, **kwargs) -> Path:
        monkeypatch.setattr(get_settings(), "claude_cli_path", _fake_cli(tmp_path, reply, **kwargs))
        return tmp_path

    return install


@pytest.mark.asyncio
async def test_call_studio_usa_flags_medidas_e_nunca_credencial_de_api(cli, monkeypatch):
    for name in API_KEYS:
        monkeypatch.setenv(name, "must-not-leak")
    path = cli(_result(REVIEW))
    reply = await claude_cli.call_studio(
        system="SISTEMA-RUBRICA", user="ENTRADA", model="claude-sonnet-5-5", timeout=20, schema=SCHEMA
    )
    argv = (path / "argv.txt").read_text().splitlines()
    assert reply.data == REVIEW and reply.model == "claude-sonnet-5-5"
    for flag in ("--print", "--strict-mcp-config", "--no-session-persistence"):
        assert flag in argv
    assert argv[argv.index("--setting-sources") + 1] == "" and argv[argv.index("--tools") + 1] == ""
    assert argv[argv.index("--max-turns") + 1] == "1"
    assert argv[argv.index("--system-prompt") + 1] == "SISTEMA-RUBRICA" and "--bare" not in argv
    assert (path / "stdin.txt").read_text() == "ENTRADA"
    env = (path / "env.txt").read_text()
    assert not any(name in env for name in API_KEYS) and "must-not-leak" not in env
    assert f"CLAUDE_CODE_OAUTH_TOKEN={TOKEN}" in env
    # tokens: entrada = input + cache criado + cache lido; custo 0 (assinatura)
    assert (reply.usage.input_tokens, reply.usage.output_tokens, reply.usage.cost_usd) == (310, 7, 0.0)


@pytest.mark.asyncio
async def test_call_studio_sem_token_nao_herda_home_nem_cai_para_api(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "claude_code_oauth_token", SecretStr(""))
    monkeypatch.setattr(get_settings(), "claude_cli_path", _fake_cli(tmp_path, _result(REVIEW)))
    with pytest.raises(claude_cli.ClaudeCliError) as err:
        await claude_cli.call_studio(system="s", user="u", model="claude-sonnet-5-5", timeout=5)
    assert err.value.kind == "not_configured" and not (tmp_path / "argv.txt").exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("reply", [_result("texto sem json"), _result({"outro": 1})])
async def test_call_studio_saida_invalida_e_tipada(cli, reply):
    cli(reply)
    with pytest.raises(claude_cli.ClaudeCliError) as err:
        await claude_cli.call_studio(system="s", user="u", model="claude-sonnet-5-5", timeout=5, schema=SCHEMA)
    assert err.value.kind == "invalid_output"


@pytest.mark.asyncio
async def test_cancelamento_mata_o_subprocesso(cli):
    path = cli(_result(REVIEW), extra="sleep 30")
    task = asyncio.create_task(
        claude_cli.call_studio(system="s", user="u", model="claude-sonnet-5-5", timeout=60, schema=SCHEMA)
    )
    for _ in range(100):
        if (path / "pid").exists() and (path / "pid").read_text().strip():
            break
        await asyncio.sleep(0.05)
    pid = int((path / "pid").read_text())
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(0.1)
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


@pytest.fixture
def recording(session_factory, monkeypatch):
    monkeypatch.setattr(llm_usage, "_recording_enabled", True)
    return session_factory


@pytest.mark.asyncio
async def test_studio_complete_registra_llm_usage_por_papel_com_custo_zero(cli, recording):
    cli(_result(REVIEW))
    result = await llm.studio_complete(role="studio_reviewer", system="s", user="u", timeout=20, schema=SCHEMA)
    assert result.data == REVIEW and result.model == "claude-sonnet-5-5"
    async with recording() as session:
        rows = (await session.scalars(select(LLMUsageRecord))).all()
    assert len(rows) == 1
    row = rows[0]
    assert (row.provider, row.source, row.role, row.ok, row.cost_usd) == (
        "claude_cli",
        "cli",
        "studio_reviewer",
        True,
        0.0,
    )
    assert (row.input_tokens, row.output_tokens) == (310, 7)


@pytest.mark.asyncio
async def test_studio_complete_modelo_vem_do_papel_e_papel_invalido_e_recusado(cli):
    path = cli(_result(REVIEW))
    await llm.studio_complete(role="studio_chief", system="s", user="u", timeout=20, schema=SCHEMA)
    argv = (path / "argv.txt").read_text().splitlines()
    assert argv[argv.index("--model") + 1] == "claude-opus-5-5"
    with pytest.raises(ValueError):
        await llm.studio_complete(role="chief", system="s", user="u", timeout=5)


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", ["auto", "anthropic_api"])
async def test_cota_nao_troca_de_provedor_nem_chama_http(cli, recording, monkeypatch, provider):
    """AC11: com chave de API configurada e fallback possível no chat, o Estúdio falha em vez de trocar."""
    monkeypatch.setattr(get_settings(), "aurora_llm_provider", provider)
    monkeypatch.setattr(get_settings(), "anthropic_api_key", "sk-ant-should-never-be-used-123456")
    cli(_result("usage limit reached", error=True), code=1)

    async def _no_http(*_args, **_kwargs):
        raise AssertionError("chamada HTTP proibida no Estúdio")

    monkeypatch.setattr(httpx.AsyncClient, "post", _no_http)
    monkeypatch.setattr(httpx.AsyncClient, "send", _no_http)
    monkeypatch.setattr(llm, "_converse_api", _no_http)
    monkeypatch.setattr(llm, "_converse_host_cli", _no_http)
    monkeypatch.setattr(llm, "_complete_claude_cli", _no_http)
    with pytest.raises(llm.SubscriptionError) as err:
        await llm.studio_complete(role="studio_chief", system="s", user="u", timeout=20, schema=SCHEMA)
    assert err.value.kind == "quota"
    async with recording() as session:
        rows = (await session.scalars(select(LLMUsageRecord))).all()
    assert [(row.provider, row.role, row.ok) for row in rows] == [("claude_cli", "studio_chief", False)]
