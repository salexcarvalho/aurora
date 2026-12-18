"""Roteador de voz: Kokoro local como principal, edge-tts como reserva (e o inverso), headers, status e OGG."""

from __future__ import annotations

import asyncio
import time

import httpx
import pytest

from app.services import tts_common, tts_edge, tts_engine, tts_kokoro
from tests.test_tts_kokoro import BASE_URL, FakeKokoro

KOKORO_MP3 = b"ID3-kokoro-mp3"
EDGE_MP3 = b"ID3-edge-mp3"
TEXT = "Bom dia, Usuário."
EDGE_FEMALE = "pt-BR-ThalitaMultilingualNeural"


class FakeCommunicate:
    """Substitui edge_tts.Communicate: sem rede."""

    instances: list[FakeCommunicate] = []
    errors: list[Exception] = []

    def __init__(self, text, voice, **kwargs):
        self.text = text
        self.voice = voice
        self.kwargs = kwargs
        type(self).instances.append(self)

    async def stream(self):
        if type(self).errors:
            raise type(self).errors.pop(0)
        yield {"type": "audio", "data": EDGE_MP3}


@pytest.fixture
def kokoro(monkeypatch):
    fake = FakeKokoro()
    # a resposta padrão do FakeKokoro é a do teste do motor; aqui usamos bytes próprios
    original = fake.handler

    def handler(request):
        if request.url.path == "/v1/audio/speech" and not fake.responses:
            fake.requests.append(request)
            return httpx.Response(200, content=KOKORO_MP3)
        return original(request)

    monkeypatch.setattr(
        tts_kokoro,
        "_client",
        lambda timeout: httpx.AsyncClient(base_url=BASE_URL, timeout=timeout, transport=httpx.MockTransport(handler)),
    )
    return fake


@pytest.fixture
def edge(monkeypatch):
    import edge_tts

    FakeCommunicate.instances = []
    FakeCommunicate.errors = []
    monkeypatch.setattr(edge_tts, "Communicate", FakeCommunicate)
    monkeypatch.setattr(tts_edge, "_RETRY_DELAY_SECONDS", 0.0)
    return FakeCommunicate


@pytest.fixture(autouse=True)
def _engine_settings(monkeypatch):
    tts_edge._audio_cache.clear()
    tts_kokoro._audio_cache.clear()
    tts_engine._down_until.clear()
    for settings in (tts_engine._settings, tts_edge._settings, tts_kokoro._settings):
        monkeypatch.setattr(settings, "aurora_tts_engine", "kokoro")
        monkeypatch.setattr(settings, "aurora_tts_voice", EDGE_FEMALE)
        monkeypatch.setattr(settings, "aurora_tts_kokoro_voice", "pf_dora")
        monkeypatch.setattr(settings, "aurora_tts_timeout_seconds", 15)
        monkeypatch.setattr(settings, "aurora_tts_cache_max_entries", 8)
    yield
    tts_engine._down_until.clear()


def _kokoro_down(kokoro, count: int = 50) -> None:
    kokoro.responses = [httpx.ConnectError("kokoro fora")] * count


def _edge_down(edge, count: int = 8) -> None:
    edge.errors = [ConnectionError("sem rede")] * count


def _speech_requests(kokoro) -> int:
    return len(kokoro.payloads())


def test_default_engine_is_kokoro_with_edge_as_reserve():
    from app.config import Settings

    assert Settings.model_fields["aurora_tts_engine"].default == "kokoro"
    assert tts_engine.engine_order() == ("kokoro", "edge")


def test_edge_primary_inverts_the_order(monkeypatch):
    monkeypatch.setattr(tts_engine._settings, "aurora_tts_engine", "edge")

    assert tts_engine.engine_order() == ("edge", "kokoro")


async def test_kokoro_is_used_first_and_edge_is_not_touched(kokoro, edge):
    speech = await tts_engine.synthesize(TEXT)

    assert (speech.audio, speech.mime) == (KOKORO_MP3, "audio/mpeg")
    assert (speech.provider, speech.voice, speech.language) == ("kokoro", "pf_dora", "pt-BR")
    assert edge.instances == []


async def test_kokoro_failure_falls_back_to_edge(kokoro, edge):
    _kokoro_down(kokoro)

    speech = await tts_engine.synthesize(TEXT)

    assert (speech.audio, speech.provider, speech.voice) == (EDGE_MP3, "edge", EDGE_FEMALE)


@pytest.mark.parametrize(
    "failure",
    [httpx.Response(500, text="erro"), httpx.Response(200, content=b""), httpx.ReadTimeout("lento")],
)
async def test_http_error_empty_audio_and_timeout_fall_back(kokoro, edge, failure):
    kokoro.responses = [failure]

    speech = await tts_engine.synthesize(TEXT)

    assert speech.provider == "edge"


async def test_edge_primary_falls_back_to_kokoro(kokoro, edge, monkeypatch):
    monkeypatch.setattr(tts_engine._settings, "aurora_tts_engine", "edge")
    _edge_down(edge)

    speech = await tts_engine.synthesize(TEXT)

    assert (speech.audio, speech.provider, speech.voice) == (KOKORO_MP3, "kokoro", "pf_dora")
    assert len(edge.instances) == tts_edge.MAX_ATTEMPTS


async def test_edge_primary_is_used_when_healthy(kokoro, edge, monkeypatch):
    monkeypatch.setattr(tts_engine._settings, "aurora_tts_engine", "edge")

    speech = await tts_engine.synthesize(TEXT)

    assert (speech.provider, speech.voice) == ("edge", EDGE_FEMALE)
    assert _speech_requests(kokoro) == 0


async def test_both_engines_down_raises_unavailable(kokoro, edge):
    _kokoro_down(kokoro)
    _edge_down(edge)

    with pytest.raises(tts_common.VoiceUnavailable, match="Kokoro"):
        await tts_engine.synthesize(TEXT)


async def test_failed_engine_enters_cooldown_and_is_retried_after_it(kokoro, edge):
    _kokoro_down(kokoro, 1)

    await tts_engine.synthesize("primeira frase")
    assert _speech_requests(kokoro) == 1 and tts_engine._cooling("kokoro")
    second = await tts_engine.synthesize("segunda frase")  # vai direto ao edge, sem pagar o Kokoro
    assert second.provider == "edge" and _speech_requests(kokoro) == 1

    tts_engine._down_until["kokoro"] = 0.0  # cooldown acabou
    third = await tts_engine.synthesize("terceira frase")
    assert third.provider == "kokoro" and not tts_engine._cooling("kokoro")
    assert _speech_requests(kokoro) == 2


async def test_cooling_primary_is_still_tried_when_reserve_also_fails(kokoro, edge):
    _kokoro_down(kokoro, 1)
    await tts_engine.synthesize("primeira frase")  # derruba o Kokoro (cooldown) e usa o edge
    _edge_down(edge)  # agora o edge também cai; o Kokoro já voltou

    speech = await tts_engine.synthesize("outra frase")

    assert speech.provider == "kokoro"


async def test_blank_text_does_not_put_engines_in_cooldown(kokoro, edge):
    with pytest.raises(tts_common.VoiceUnavailable):
        await tts_engine.synthesize("   \n ")

    assert not tts_engine._cooling("kokoro") and not tts_engine._cooling("edge")
    assert _speech_requests(kokoro) == 0 and edge.instances == []
    speech = await tts_engine.synthesize(TEXT)  # a frase seguinte ainda vai ao principal
    assert speech.provider == "kokoro"


async def test_no_time_left_does_not_put_kokoro_in_cooldown(kokoro, edge, monkeypatch):
    monkeypatch.setattr(tts_engine, "TOTAL_BUDGET_SECONDS", 0.0)

    with pytest.raises(tts_common.VoiceUnavailable):
        await tts_engine.synthesize(TEXT)

    assert not tts_engine._cooling("kokoro")
    assert _speech_requests(kokoro) == 0


async def test_real_failure_still_enters_cooldown(kokoro, edge):
    _kokoro_down(kokoro, 1)

    await tts_engine.synthesize(TEXT)

    assert tts_engine._cooling("kokoro")


async def test_router_rejects_blank_text_with_422(client, kokoro, edge):
    for text in ("   ", "\n\t "):
        res = await client.post("/api/tts/synthesize", json={"text": text, "agent_id": "aurora"})
        assert res.status_code == 422

    assert _speech_requests(kokoro) == 0 and edge.instances == []
    assert not tts_engine._cooling("kokoro") and not tts_engine._cooling("edge")


async def test_no_time_left_skips_the_reserve(kokoro, edge, monkeypatch):
    monkeypatch.setattr(tts_engine, "_MIN_REMAINING_SECONDS", 1_000.0)
    _kokoro_down(kokoro)

    with pytest.raises(tts_common.VoiceUnavailable):
        await tts_engine.synthesize(TEXT)

    assert edge.instances == []


async def test_reserve_receives_only_the_remaining_budget(kokoro, edge, monkeypatch):
    seen: list[float | None] = []
    original = tts_edge.synthesize

    async def spy(text, agent_id="aurora", max_seconds=None):
        seen.append(max_seconds)
        return await original(text, agent_id, max_seconds)

    monkeypatch.setattr(tts_edge, "synthesize", spy)
    _kokoro_down(kokoro)

    await tts_engine.synthesize(TEXT)

    assert seen and 0 < seen[0] <= tts_engine.TOTAL_BUDGET_SECONDS


async def test_other_agents_use_the_mapped_kokoro_voice(kokoro, edge):
    speech = await tts_engine.synthesize(TEXT, "alicerce")

    assert (speech.provider, speech.voice) == ("kokoro", "pm_alex")
    assert kokoro.payloads()[0]["speed"] == 0.96


# --- rota HTTP ---------------------------------------------------------------------------------


async def test_router_headers_show_kokoro(client, kokoro, edge):
    res = await client.post("/api/tts/synthesize", json={"text": TEXT, "agent_id": "aurora"})

    assert res.status_code == 200
    assert res.headers["content-type"] == "audio/mpeg"
    assert res.headers["X-Jarvis-TTS-Provider"] == "kokoro"
    assert res.headers["X-Jarvis-TTS-Voice"] == "pf_dora"
    assert res.headers["X-Jarvis-TTS-Language"] == "pt-BR"
    assert res.content == KOKORO_MP3


async def test_router_headers_show_the_engine_actually_used_on_fallback(client, kokoro, edge):
    _kokoro_down(kokoro)

    res = await client.post("/api/tts/synthesize", json={"text": TEXT, "agent_id": "aurora"})

    assert res.status_code == 200
    assert res.headers["X-Jarvis-TTS-Provider"] == "edge"
    assert res.headers["X-Jarvis-TTS-Voice"] == EDGE_FEMALE
    assert res.content == EDGE_MP3


async def test_router_503_only_when_every_engine_fails(client, kokoro, edge):
    _kokoro_down(kokoro)
    _edge_down(edge)

    res = await client.post("/api/tts/synthesize", json={"text": TEXT, "agent_id": "alicerce"})

    assert res.status_code == 503
    assert "Kokoro" in res.json()["detail"]


async def test_router_status_reports_primary_and_reserve(client, kokoro):
    res = await client.get("/api/tts/status")

    assert res.status_code == 200
    body = res.json()
    assert body["enabled"] is True
    assert body["engine"] == "kokoro" and body["default_voice"] == "pf_dora"
    assert body["primary"] == {"engine": "kokoro", "healthy": True, "voice": "pf_dora"}
    assert body["fallback"] == {"engine": "edge", "healthy": True, "voice": EDGE_FEMALE}
    assert {row["agent_id"] for row in body["profiles"]} >= {"aurora", "alicerce", "lume"}
    assert len(body["profiles"]) == 16
    assert body["problems"] == []


# --- status -------------------------------------------------------------------------------------


async def test_status_flags_unhealthy_primary_but_stays_enabled_through_edge(kokoro):
    kokoro.health_status = 503

    out = await tts_engine.status()

    assert out["enabled"] is True
    assert out["primary"]["healthy"] is False and out["fallback"]["healthy"] is True
    assert any("Kokoro".lower() in item.lower() and "edge" in item for item in out["problems"])


async def test_status_with_edge_as_primary(kokoro, monkeypatch):
    monkeypatch.setattr(tts_engine._settings, "aurora_tts_engine", "edge")

    out = await tts_engine.status()

    assert out["engine"] == "edge" and out["default_voice"] == EDGE_FEMALE
    assert out["primary"]["engine"] == "edge" and out["fallback"]["engine"] == "kokoro"
    assert out["fallback"]["healthy"] is True


async def test_status_when_nothing_is_available(kokoro, monkeypatch):
    kokoro.health_status = 503
    tts_engine._down_until["edge"] = tts_engine.time.monotonic() + 60

    out = await tts_engine.status()

    assert out["enabled"] is False
    assert "Nenhum motor de voz disponível." in out["problems"]


async def test_status_profiles_follow_the_primary_engine(kokoro, monkeypatch):
    kokoro_rows = {row["agent_id"]: row for row in (await tts_engine.status())["profiles"]}
    assert kokoro_rows["alicerce"]["voice"] == "pm_alex" and kokoro_rows["alicerce"]["rate"] == "-4%"

    monkeypatch.setattr(tts_engine._settings, "aurora_tts_engine", "edge")
    edge_rows = {row["agent_id"]: row for row in (await tts_engine.status())["profiles"]}
    assert edge_rows["alicerce"]["voice"] == tts_edge.VOICE_MALE


# --- warmup -------------------------------------------------------------------------------------


async def test_warmup_precaches_both_engines(kokoro, edge, monkeypatch):
    monkeypatch.setattr(tts_engine._settings, "aurora_tts_warmup", True)
    monkeypatch.setattr(tts_engine._settings, "aurora_tts_cache_max_entries", 32)

    warmed = await tts_engine.warmup()

    assert warmed == 2 * len(tts_common.WARMUP_PHRASES)
    assert tts_kokoro.cache_entries() == tts_edge.cache_entries() == len(tts_common.WARMUP_PHRASES)


async def test_warmup_never_raises_when_everything_is_down(kokoro, edge, monkeypatch):
    monkeypatch.setattr(tts_engine._settings, "aurora_tts_warmup", True)
    _kokoro_down(kokoro)
    _edge_down(edge, 200)

    assert await tts_engine.warmup() == 0


# --- OGG/Opus (Telegram) -----------------------------------------------------------------------


class FakeFfmpeg:
    def __init__(self, returncode: int = 0, output: bytes = b"OggS-opus"):
        self.returncode: int | None = None
        self._final = returncode
        self._output = output
        self.received: bytes | None = None

    async def communicate(self, payload: bytes):
        self.received = payload
        self.returncode = self._final
        return self._output, b""


async def test_synthesize_ogg_opus_runs_ffmpeg_on_kokoro_audio(kokoro, edge, monkeypatch):
    proc = FakeFfmpeg()
    seen: dict[str, tuple] = {}

    async def fake_exec(*command, **_kwargs):
        seen["command"] = command
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    ogg = await tts_engine.synthesize_ogg_opus(TEXT)

    assert ogg == b"OggS-opus"
    assert proc.received == KOKORO_MP3
    assert "libopus" in seen["command"] and seen["command"][-1] == "pipe:1"


async def test_synthesize_ogg_opus_uses_edge_when_kokoro_is_down(kokoro, edge, monkeypatch):
    proc = FakeFfmpeg()

    async def fake_exec(*_command, **_kwargs):
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    _kokoro_down(kokoro)

    await tts_engine.synthesize_ogg_opus(TEXT)

    assert proc.received == EDGE_MP3


async def test_synthesize_ogg_opus_without_ffmpeg(kokoro, monkeypatch):
    async def missing(*_command, **_kwargs):
        raise FileNotFoundError("ffmpeg")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", missing)

    with pytest.raises(tts_common.VoiceUnavailable, match="ffmpeg"):
        await tts_engine.synthesize_ogg_opus(TEXT)


async def test_synthesize_ogg_opus_ffmpeg_failure(kokoro, monkeypatch):
    async def failing(*_command, **_kwargs):
        return FakeFfmpeg(returncode=1, output=b"")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", failing)

    with pytest.raises(tts_common.VoiceUnavailable):
        await tts_engine.synthesize_ogg_opus(TEXT)


async def test_synthesize_ogg_opus_all_engines_down_raises_for_text_only_fallback(kokoro, edge):
    _kokoro_down(kokoro)
    _edge_down(edge)

    with pytest.raises(tts_common.VoiceUnavailable):
        await tts_engine.synthesize_ogg_opus(TEXT)


async def test_synthesize_ogg_opus_ffmpeg_timeout_kills_process(kokoro, monkeypatch):
    class HangingFfmpeg:
        returncode: int | None = None
        killed = False

        async def communicate(self, _payload: bytes):
            await asyncio.sleep(60)

        def kill(self):
            self.killed = True
            self.returncode = -9

        async def wait(self):
            return self.returncode

    proc = HangingFfmpeg()

    async def fake_exec(*_command, **_kwargs):
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    monkeypatch.setattr(tts_engine._settings, "aurora_tts_ffmpeg_timeout_seconds", 0.05)

    with pytest.raises(tts_common.VoiceUnavailable, match="Timeout"):
        await tts_engine.synthesize_ogg_opus(TEXT)

    assert proc.killed


async def test_timeout_puts_kokoro_in_short_cooldown(kokoro, edge):
    kokoro.responses = [httpx.ReadTimeout("lento")]
    before = time.monotonic()

    speech = await tts_engine.synthesize(TEXT)

    assert speech.provider == "edge"
    remaining = tts_engine._down_until["kokoro"] - before
    assert remaining == pytest.approx(tts_engine.TIMEOUT_COOLDOWN_SECONDS, abs=1.0)
    assert tts_engine.TIMEOUT_COOLDOWN_SECONDS < tts_engine.COOLDOWN_SECONDS


async def test_primary_leaves_headroom_for_the_reserve(kokoro, edge, monkeypatch):
    seen: list[float | None] = []
    original = tts_kokoro.synthesize

    async def spy(text, agent_id="aurora", max_seconds=None):
        seen.append(max_seconds)
        return await original(text, agent_id, max_seconds)

    monkeypatch.setattr(tts_kokoro, "synthesize", spy)

    await tts_engine.synthesize(TEXT)

    assert seen[0] <= tts_engine.TOTAL_BUDGET_SECONDS - tts_engine._RESERVE_HEADROOM_SECONDS
