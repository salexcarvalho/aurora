"""Estúdio de Prompt (ADR 0027), v3: streaming parcial do texto do Opus (consolidador).

Nenhum teste chama o modelo: o CLI é um script bash que imprime linhas `stream-json`, e `llm.studio_complete` é o
fake da fase 1 (com `on_partial`). O que se prova: extração do campo `prompt` do JSON parcial, throttle, fallback para o
comportamento sem stream, cota/timeout sem repetir a chamada, cancelamento que mata o processo, SSE sem `id` e nada
persistido além do texto final.
"""

from __future__ import annotations

import asyncio
import json
import os
import stat
from pathlib import Path

import pytest
from pydantic import SecretStr
from sqlalchemy import select

from app.config import get_settings
from app.models import AuditLog, AuroraSessionEvent, AuroraStudioRound
from app.services import claude_cli, llm, studio_squad, studio_stream
from tests.test_aurora_studio import (
    BASE,
    PROMPT,
    FakeStudio,
    _finish,
    _rubric,  # noqa: F401 - fixture autouse
    _sse,
    _start,
)

TOKEN = "tok-secret-123"
USAGE = {"input_tokens": 10, "cache_creation_input_tokens": 100, "cache_read_input_tokens": 200, "output_tokens": 7}
CHIEF = {"prompt": 'Linha 1\nLinha "2" com acento: ação 😀', "findings": {"gaps": []}, "assumptions": []}
SCHEMA = {
    "required": ["prompt", "findings"],
    "properties": {"prompt": {"type": "string"}, "findings": {"type": "object"}},
}
SENTINEL = "PARCIAL-SENTINELA"


# --------------------------------------------------------------------------- extração do campo `prompt`


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ('{"prompt": "ol', "ol"),
        ('{"prompt":"a\\nb\\"c\\\\d"', 'a\nb"c\\d'),
        ('  {\n "prompt" :\n "x', "x"),
        ('```json\n{"prompt": "dentro da cerca', "dentro da cerca"),
        ('{"prompt": "fim", "findings": {"gaps": []}}', "fim"),
        ('{"prompt": "acento \\u00e7ao', "acento çao"),
        ('{"prompt": ""', ""),
    ],
)
def test_extrai_o_valor_de_prompt_do_json_parcial(raw, expected):
    assert studio_stream.extract_prompt_text(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "{",
        '{"pro',
        '{"prompt"',
        '{"prompt":',
        '{"findings": {}, "prompt": "x"}',
        "texto qualquer",
        '```json\n{"prompt',
    ],
)
def test_sem_o_campo_prompt_como_primeira_chave_nao_ha_texto(raw):
    assert studio_stream.extract_prompt_text(raw) is None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ('{"prompt": "abc\\', "abc"),  # barra no fim: escape incompleto fica de fora
        ('{"prompt": "abc\\u00', "abc"),  # \u cortado
        ('{"prompt": "abc\\\\', "abc\\"),  # barra escapada completa
        ('{"prompt": "x\\ud83d', "x"),  # metade de um par substituto nunca vira lixo
        ('{"prompt": "x\\ud83d\\ude00', "x😀"),
    ],
)
def test_escape_cortado_no_fim_nunca_quebra_o_texto(raw, expected):
    assert studio_stream.extract_prompt_text(raw) == expected


def test_texto_parcial_cresce_monotonicamente_para_todo_prefixo_do_json():
    raw = json.dumps(CHIEF, ensure_ascii=False)
    previous = ""
    for size in range(1, len(raw) + 1):
        text = studio_stream.extract_prompt_text(raw[:size])
        if text is None:
            continue
        assert CHIEF["prompt"].startswith(text) and text.startswith(previous)
        previous = text
    assert previous == CHIEF["prompt"]


# --------------------------------------------------------------------------- publicador (throttle)


class Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def _publisher(session_id="s1", **kwargs) -> tuple[studio_stream.PartialPublisher, Clock]:
    clock = Clock()
    return studio_stream.PartialPublisher(session_id, "r1", clock=clock, **kwargs), clock


@pytest.fixture(autouse=True)
def _clean_live():
    studio_stream._live.clear()
    yield
    studio_stream._live.clear()


def test_primeiro_texto_sai_na_hora_e_os_seguintes_respeitam_o_intervalo():
    publisher, clock = _publisher()
    publisher.feed('{"prompt": "a')
    first = studio_stream.snapshot("s1")
    assert first is not None and first.text == "a" and first.seq == 1 and first.round_id == "r1"
    publisher.feed('{"prompt": "ab')  # mesmo instante: segurado
    assert studio_stream.snapshot("s1").text == "a"
    clock.now += 0.24
    publisher.feed('{"prompt": "abc')
    assert studio_stream.snapshot("s1").text == "a"
    clock.now += 0.02  # passou de 250 ms desde o último envio
    publisher.feed('{"prompt": "abcd')
    assert studio_stream.snapshot("s1").text == "abcd" and studio_stream.snapshot("s1").seq == 2


def test_rajada_grande_passa_mesmo_dentro_do_intervalo():
    publisher, _ = _publisher(burst_chars=50)
    publisher.feed('{"prompt": "a')
    publisher.feed('{"prompt": "' + "b" * 60)
    assert studio_stream.snapshot("s1").text == "b" * 60 and studio_stream.snapshot("s1").seq == 2


def test_texto_igual_nao_republica_e_close_apaga_so_da_propria_rodada():
    publisher, clock = _publisher()
    publisher.feed('{"prompt": "abc')
    clock.now += 1
    publisher.feed('{"prompt": "abc')  # nada novo
    assert studio_stream.snapshot("s1").seq == 1
    studio_stream.clear("s1", "outra-rodada")
    assert studio_stream.snapshot("s1") is not None
    publisher.close()
    assert studio_stream.snapshot("s1") is None


def test_parcial_mascara_segredo_e_respeita_o_limite_de_tamanho():
    publisher, _ = _publisher()
    publisher.feed('{"prompt": "use a chave sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789 agora')
    live = studio_stream.snapshot("s1")
    assert live is not None and "abcdefghijklmnopqrstuvwxyz0123456789" not in live.text
    big, _ = _publisher("s2")
    big.feed('{"prompt": "' + "x" * 9000)
    assert len(studio_stream.snapshot("s2").text) == 7000


def test_streaming_desligado_nao_abre_publicador(monkeypatch):
    monkeypatch.setattr(get_settings(), "studio_stream_partial_enabled", False)
    assert studio_stream.open_publisher("s1", "r1") is None
    monkeypatch.setattr(get_settings(), "studio_stream_partial_enabled", True)
    assert studio_stream.open_publisher("s1", "r1") is not None


# --------------------------------------------------------------------------- claude_cli em stream


def _delta(text: str) -> str:
    event = {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text}}
    return json.dumps({"type": "stream_event", "event": event})


def _result(data: dict | str, *, error: bool = False) -> str:
    text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
    return json.dumps(
        {"type": "result", "is_error": error, "result": text, "usage": USAGE, "modelUsage": {"claude-opus-5-5": {}}}
    )


def _stream_lines(data: dict, pieces: int = 6) -> list[str]:
    raw = json.dumps(data, ensure_ascii=False)
    size = max(1, len(raw) // pieces)
    chunks = [raw[i : i + size] for i in range(0, len(raw), size)]
    noise = [json.dumps({"type": "system", "subtype": "init"}), json.dumps({"type": "rate_limit_event"})]
    return [*noise, *(_delta(chunk) for chunk in chunks), json.dumps({"type": "assistant"}), _result(data)]


def _fake_cli(path: Path, *, stream: list[str], plain: str, extra: str = "", code: int = 0) -> str:
    """CLI falso: com `stream-json` imprime `stream` (e sai com `code`); sem ele imprime `plain` (formato json)."""
    script = path / "claude"
    (path / "stream.out").write_text("\n".join(stream) + ("\n" if stream else ""), encoding="utf-8")
    (path / "plain.json").write_text(plain, encoding="utf-8")
    script.write_text(
        "#!/usr/bin/env bash\n"
        f'D="{path}"\n'
        'cat > "$D/stdin.txt"\n'
        'printf "%s\\n" "$@" > "$D/argv_last.txt"\n'
        'env > "$D/env.txt"\n'
        'echo $$ > "$D/pid"\n'
        'echo x >> "$D/calls.txt"\n'
        f"{extra}\n"
        'if printf "%s\\n" "$@" | grep -qx "stream-json"; then\n'
        '  cat "$D/stream.out"\n'
        f"  exit {code}\n"
        "fi\n"
        'cat "$D/plain.json"\n',
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return str(script)


def _calls(path: Path) -> int:
    file = path / "calls.txt"
    return len(file.read_text().splitlines()) if file.exists() else 0


@pytest.fixture(autouse=True)
def _studio_settings(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "claude_code_oauth_token", SecretStr(TOKEN))
    monkeypatch.setattr(settings, "studio_stream_partial_enabled", True)
    claude_cli.reset_state()
    yield
    claude_cli.reset_state()


@pytest.fixture
def cli(tmp_path, monkeypatch):
    def install(*, stream: list[str] | None = None, plain: str | None = None, **kwargs) -> Path:
        lines = _stream_lines(CHIEF) if stream is None else stream
        body = _result(CHIEF) if plain is None else plain
        monkeypatch.setattr(get_settings(), "claude_cli_path", _fake_cli(tmp_path, stream=lines, plain=body, **kwargs))
        return tmp_path

    return install


@pytest.mark.asyncio
async def test_stream_usa_as_flags_do_perfil_studio_mais_as_de_stream_e_entrega_texto_crescente(cli, monkeypatch):
    for name in claude_cli.STUDIO_FORBIDDEN_ENV:
        monkeypatch.setenv(name, "must-not-leak")
    path = cli()
    seen: list[str] = []
    reply = await llm.studio_complete(
        role="studio_chief", system="SISTEMA", user="ENTRADA", timeout=20, schema=SCHEMA, on_partial=seen.append
    )
    argv = (path / "argv_last.txt").read_text().splitlines()
    assert argv[argv.index("--output-format") + 1] == "stream-json"
    assert "--verbose" in argv and "--include-partial-messages" in argv
    for flag in ("--print", "--strict-mcp-config", "--no-session-persistence"):
        assert flag in argv
    assert argv[argv.index("--tools") + 1] == "" and argv[argv.index("--setting-sources") + 1] == ""
    assert argv[argv.index("--model") + 1] == "claude-opus-5-5" and "--bare" not in argv
    assert (path / "stdin.txt").read_text() == "ENTRADA"
    env = (path / "env.txt").read_text()
    assert not any(name in env for name in claude_cli.STUDIO_FORBIDDEN_ENV) and "must-not-leak" not in env
    assert reply.data == CHIEF and (reply.usage.input_tokens, reply.usage.output_tokens) == (310, 7)
    assert len(seen) >= 3 and all(b.startswith(a) for a, b in zip(seen, seen[1:], strict=False))
    assert json.loads(seen[-1]) == CHIEF  # o último acumulado é o JSON completo


@pytest.mark.asyncio
async def test_callback_que_falha_e_desligado_e_a_chamada_termina_normalmente(cli):
    cli()
    calls: list[str] = []

    def broken(text: str) -> None:
        calls.append(text)
        raise RuntimeError("boom")

    reply = await llm.studio_complete(
        role="studio_chief", system="s", user="u", timeout=20, schema=SCHEMA, on_partial=broken
    )
    assert reply.data == CHIEF and len(calls) == 1  # desligado no primeiro erro


@pytest.mark.asyncio
async def test_sem_callback_ou_com_stream_desligado_o_comportamento_e_o_de_antes(cli, monkeypatch):
    path = cli()
    await llm.studio_complete(role="studio_chief", system="s", user="u", timeout=20, schema=SCHEMA)
    assert "stream-json" not in (path / "argv_last.txt").read_text().splitlines()
    monkeypatch.setattr(get_settings(), "studio_stream_partial_enabled", False)
    seen: list[str] = []
    reply = await llm.studio_complete(
        role="studio_chief", system="s", user="u", timeout=20, schema=SCHEMA, on_partial=seen.append
    )
    assert reply.data == CHIEF and seen == [] and _calls(path) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "stream",
    [[], [json.dumps({"type": "system"})], ["lixo que nao e json"]],
    ids=["vazio", "sem-result", "nao-json"],
)
async def test_stream_sem_linha_de_resultado_cai_para_a_chamada_sem_stream(cli, stream):
    path = cli(stream=stream)
    seen: list[str] = []
    reply = await llm.studio_complete(
        role="studio_chief", system="s", user="u", timeout=20, schema=SCHEMA, on_partial=seen.append
    )
    assert reply.data == CHIEF and _calls(path) == 2  # 1 tentativa em stream + 1 fallback sem stream
    assert "stream-json" not in (path / "argv_last.txt").read_text().splitlines()


@pytest.mark.asyncio
async def test_cli_sem_as_flags_de_stream_tambem_cai_para_o_fallback(cli):
    path = cli(
        stream=[],
        extra='if printf "%s\\n" "$@" | grep -qx "stream-json"; then echo "error: unknown option" >&2; exit 1; fi',
    )
    reply = await llm.studio_complete(
        role="studio_chief", system="s", user="u", timeout=20, schema=SCHEMA, on_partial=lambda _text: None
    )
    assert reply.data == CHIEF and _calls(path) == 2


@pytest.mark.asyncio
async def test_linha_enorme_no_stream_e_falha_do_stream_e_cai_para_o_fallback(cli, monkeypatch):
    monkeypatch.setattr(claude_cli, "STREAM_LINE_LIMIT", 64)
    path = cli(stream=_stream_lines(CHIEF))
    reply = await llm.studio_complete(
        role="studio_chief", system="s", user="u", timeout=20, schema=SCHEMA, on_partial=lambda _text: None
    )
    assert reply.data == CHIEF and _calls(path) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("stream", [[_delta("{")], [_delta("{"), "x" * 200]], ids=["sem-result", "linha-enorme"])
async def test_falha_do_stream_depois_de_texto_parcial_nao_repete_a_chamada(cli, monkeypatch, stream):
    monkeypatch.setattr(claude_cli, "STREAM_LINE_LIMIT", 150)
    path = cli(stream=stream)
    seen: list[str] = []
    with pytest.raises(llm.SubscriptionError) as err:
        await llm.studio_complete(
            role="studio_chief", system="s", user="u", timeout=20, schema=SCHEMA, on_partial=seen.append
        )
    assert err.value.kind == "error" and seen and _calls(path) == 1  # sem fallback: não cobra duas vezes


@pytest.mark.asyncio
async def test_fallback_sem_stream_apaga_o_parcial_anterior(cli):
    cli(stream=[])
    seen: list[str] = []
    reply = await llm.studio_complete(
        role="studio_chief", system="s", user="u", timeout=20, schema=SCHEMA, on_partial=seen.append
    )
    assert reply.data == CHIEF and seen == [""]  # o aviso de recomeço, no fallback


def test_texto_vazio_no_publicador_apaga_o_parcial_e_recomeca():
    publisher, clock = _publisher()
    publisher.feed('{"prompt": "abc')
    assert studio_stream.snapshot("s1") is not None
    publisher.feed("")
    assert studio_stream.snapshot("s1") is None
    publisher.feed('{"prompt": "abc')  # mesmo texto volta a publicar (estado do throttle zerado)
    assert studio_stream.snapshot("s1").text == "abc"


def test_texto_acumulado_do_stream_tem_teto():
    seen: list[str] = []
    sink = claude_cli._PartialSink(seen.append)
    sink.add("x" * claude_cli.PARTIAL_MAX_CHARS)
    sink.add("y" * 50)
    assert len(sink.text) == claude_cli.PARTIAL_MAX_CHARS and "y" not in sink.text and len(seen) == 1


@pytest.mark.asyncio
async def test_cota_no_stream_nao_repete_a_chamada(cli):
    path = cli(stream=[_result("usage limit reached", error=True)], code=1)
    with pytest.raises(llm.SubscriptionError) as err:
        await llm.studio_complete(
            role="studio_chief", system="s", user="u", timeout=20, schema=SCHEMA, on_partial=lambda _text: None
        )
    assert err.value.kind == "quota" and _calls(path) == 1


@pytest.mark.asyncio
async def test_saida_invalida_no_stream_nao_repete_a_chamada(cli):
    path = cli(stream=[_delta("{}"), _result("texto sem json")])
    with pytest.raises(llm.SubscriptionError) as err:
        await llm.studio_complete(
            role="studio_chief", system="s", user="u", timeout=20, schema=SCHEMA, on_partial=lambda _text: None
        )
    assert err.value.kind == "invalid_output" and _calls(path) == 1


@pytest.mark.asyncio
async def test_timeout_no_stream_mata_o_processo_e_nao_repete(cli):
    path = cli(extra="sleep 30")
    with pytest.raises(llm.SubscriptionError) as err:
        await llm.studio_complete(
            role="studio_chief", system="s", user="u", timeout=0.5, schema=SCHEMA, on_partial=lambda _text: None
        )
    assert err.value.kind == "timeout" and _calls(path) == 1
    await asyncio.sleep(0.1)
    with pytest.raises(ProcessLookupError):
        os.kill(int((path / "pid").read_text()), 0)


@pytest.mark.asyncio
async def test_cancelamento_no_stream_mata_o_subprocesso(cli):
    path = cli(extra="sleep 30")
    task = asyncio.create_task(
        claude_cli.call_studio_stream(
            system="s", user="u", model="claude-opus-5-5", timeout=60, on_text=lambda _text: None, schema=SCHEMA
        )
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


@pytest.mark.asyncio
async def test_sem_token_o_stream_tambem_nao_herda_home_nem_chama_o_cli(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "claude_code_oauth_token", SecretStr(""))
    monkeypatch.setattr(
        get_settings(), "claude_cli_path", _fake_cli(tmp_path, stream=_stream_lines(CHIEF), plain=_result(CHIEF))
    )
    with pytest.raises(llm.SubscriptionError) as err:
        await llm.studio_complete(
            role="studio_chief", system="s", user="u", timeout=5, schema=SCHEMA, on_partial=lambda _text: None
        )
    assert err.value.kind == "not_configured" and _calls(tmp_path) == 0


# --------------------------------------------------------------------------- squad + SSE


class StreamingStudio(FakeStudio):
    """O consolidador entrega o JSON do Opus aos poucos e segura a rodada até `release`."""

    def __init__(self) -> None:
        super().__init__()
        self.release = asyncio.Event()
        self.feeds: list[str] = []
        self.partials_enabled: list[bool] = []

    async def __call__(self, *, role, system, user, timeout, schema=None, on_partial=None):
        if role == "studio_chief":
            self.partials_enabled.append(on_partial is not None)
            raw = json.dumps({"prompt": f"{SENTINEL} texto que cresce", "findings": {}}, ensure_ascii=False)
            for end in (len('{"prompt": "PARC'), len(raw) - 12):
                self.feeds.append(raw[:end])
                if on_partial is not None:
                    on_partial(raw[:end])
                await asyncio.sleep(0.7)
            await self.release.wait()
        return await super().__call__(
            role=role, system=system, user=user, timeout=timeout, schema=schema, on_partial=on_partial
        )


@pytest.fixture
def streaming(monkeypatch):
    studio = StreamingStudio()
    monkeypatch.setattr(llm, "studio_complete", studio)
    return studio


@pytest.mark.asyncio
async def test_sse_envia_o_texto_parcial_sem_id_e_nada_do_parcial_fica_no_banco(client, streaming, session_factory):
    session_id, round_id = await _start(client)
    stream = asyncio.create_task(client.get(f"{BASE}/sessions/{session_id}/events"))
    for _ in range(100):  # espera o consolidador começar a publicar
        if studio_stream.snapshot(session_id) is not None:
            break
        await asyncio.sleep(0.05)
    live = studio_stream.snapshot(session_id)
    assert live is not None and live.round_id == round_id
    async with session_factory() as db:  # durante a rodada: nada do parcial no banco
        rows = (await db.scalars(select(AuroraStudioRound))).all()
        events = (await db.scalars(select(AuroraSessionEvent))).all()
        audits = (await db.scalars(select(AuditLog))).all()
    blob = json.dumps([r.prompt_text for r in rows]) + str([e.payload for e in events]) + str(audits)
    assert SENTINEL not in blob and not any("partial" in e.type for e in events)
    await asyncio.sleep(1.6)
    streaming.release.set()
    response = await asyncio.wait_for(stream, timeout=15)
    await _finish(client, session_id, round_id)
    parsed = _sse(response.text)
    partials = [item for item in parsed if item["event"] == "studio.partial_text"]
    assert len(partials) >= 2 and all("id" not in item for item in partials)
    texts = [json.loads(item["data"])["text"] for item in partials]
    assert all(b.startswith(a) for a, b in zip(texts, texts[1:], strict=False)) and texts[-1].startswith("PARC")
    assert {json.loads(item["data"])["round_id"] for item in partials} == {round_id}
    assert all(item.get("id", "").isdigit() for item in parsed if item["event"] != "studio.partial_text")
    assert parsed[-1]["event"] == "studio.round_completed"
    assert studio_stream.snapshot(session_id) is None  # sumiu ao fim da chamada
    async with session_factory() as db:
        final = (await db.scalars(select(AuroraStudioRound))).one()
        events = (await db.scalars(select(AuroraSessionEvent))).all()
    assert final.prompt_text == PROMPT  # o texto oficial é o final, não o parcial
    assert not any(SENTINEL in str(e.payload) for e in events)


@pytest.mark.asyncio
async def test_replay_por_last_event_id_nao_reenvia_parcial(client, streaming):
    streaming.release.set()
    session_id, round_id = await _start(client)
    await _finish(client, session_id, round_id)
    replay = await client.get(f"{BASE}/sessions/{session_id}/events", headers={"Last-Event-ID": "1"})
    assert "studio.partial_text" not in replay.text and "round_completed" in replay.text


@pytest.mark.asyncio
async def test_cancelar_a_rodada_apaga_o_parcial_e_mata_a_chamada(client, streaming):
    session_id, round_id = await _start(client)
    for _ in range(100):
        if studio_stream.snapshot(session_id) is not None:
            break
        await asyncio.sleep(0.05)
    assert studio_stream.snapshot(session_id) is not None
    response = await client.post(f"{BASE}/sessions/{session_id}/rounds/{round_id}/cancel")
    assert response.status_code == 200 and response.json()["status"] == "cancelled"
    await studio_squad.wait_for_round(round_id)
    assert studio_stream.snapshot(session_id) is None


@pytest.mark.asyncio
async def test_falha_do_opus_apaga_o_parcial_e_a_rodada_falha_como_antes(client, streaming):
    streaming.release.set()
    streaming.fail["studio_chief"] = llm.SubscriptionError("quota", "limite")
    session_id, round_id = await _start(client)
    rnd = await _finish(client, session_id, round_id)
    assert rnd["status"] == "failed" and rnd["failure_kind"] == "quota"
    assert studio_stream.snapshot(session_id) is None


@pytest.mark.asyncio
async def test_com_streaming_desligado_o_opus_nao_recebe_callback(client, streaming, monkeypatch):
    streaming.release.set()
    monkeypatch.setattr(get_settings(), "studio_stream_partial_enabled", False)
    session_id, round_id = await _start(client)
    await _finish(client, session_id, round_id)
    assert streaming.partials_enabled == [False]
    assert studio_stream.snapshot(session_id) is None
