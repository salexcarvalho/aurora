from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from app.services import tts_common, tts_kokoro

MP3 = b"ID3-kokoro-mp3"
TEXT = "Bom dia, Usuário."
BASE_URL = "http://kokoro.test:8880"


class FakeKokoro:
    """Servidor Kokoro falso via httpx.MockTransport: registra requisições e devolve respostas programadas."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.responses: list[httpx.Response | Exception] = []
        self.health_status = 200

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path == "/health":
            return httpx.Response(self.health_status, json={"status": "healthy"})
        if self.responses:
            item = self.responses.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        return httpx.Response(200, content=MP3, headers={"content-type": "audio/mpeg"})

    def payloads(self) -> list[dict]:
        return [json.loads(r.content) for r in self.requests if r.url.path == "/v1/audio/speech"]


@pytest.fixture
def fake_kokoro(monkeypatch):
    fake = FakeKokoro()
    tts_kokoro._audio_cache.clear()
    monkeypatch.setattr(
        tts_kokoro,
        "_client",
        lambda timeout: httpx.AsyncClient(
            base_url=BASE_URL, timeout=timeout, transport=httpx.MockTransport(fake.handler)
        ),
    )
    monkeypatch.setattr(tts_kokoro._settings, "aurora_tts_kokoro_voice", "pf_dora")
    monkeypatch.setattr(tts_kokoro._settings, "aurora_tts_kokoro_timeout_seconds", 20)
    monkeypatch.setattr(tts_kokoro._settings, "aurora_tts_cache_max_entries", 4)
    return fake


async def test_synthesize_posts_openai_compatible_request(fake_kokoro):
    audio, mime, profile = await tts_kokoro.synthesize(TEXT)

    assert (audio, mime) == (MP3, "audio/mpeg")
    assert profile.voice == "pf_dora"
    request = fake_kokoro.requests[0]
    assert request.method == "POST" and request.url.path == "/v1/audio/speech"
    assert fake_kokoro.payloads()[0] == {
        "model": "kokoro",
        "input": TEXT,
        "voice": "pf_dora",
        "response_format": "mp3",
        "speed": 1.0,
        "stream": False,
    }


def test_voice_mapping_for_aurora_and_agents(monkeypatch):
    assert tts_kokoro.profile_for("aurora") == tts_kokoro.KokoroProfile("pf_dora", 1.0)
    assert tts_kokoro.profile_for("aurora").voice == "pf_dora"
    assert tts_kokoro.profile_for("farol") == tts_kokoro.KokoroProfile("pf_dora", 0.98)  # Francisca -2%
    assert tts_kokoro.profile_for("lume") == tts_kokoro.KokoroProfile("pf_dora", 1.06)
    assert tts_kokoro.profile_for("alicerce") == tts_kokoro.KokoroProfile("pm_alex", 0.96)  # Antonio -4%
    assert tts_kokoro.profile_for("sonda") == tts_kokoro.KokoroProfile("pm_alex", 1.1)
    assert tts_kokoro.profile_for("agente-desconhecido") == tts_kokoro.KokoroProfile("pm_alex", 1.0)

    monkeypatch.setattr(tts_kokoro._settings, "aurora_tts_kokoro_voice", "pm_santa")
    assert tts_kokoro.profile_for("aurora").voice == "pm_santa"


def test_every_agent_profile_uses_a_pt_br_kokoro_voice():
    from app.services import tts_edge

    voices = {tts_kokoro.profile_for(agent_id).voice for agent_id in tts_edge.AGENT_PROFILES}

    assert voices <= tts_kokoro.PT_BR_VOICES
    assert all(0.7 <= tts_kokoro.profile_for(a).speed <= 1.3 for a in tts_edge.AGENT_PROFILES)


def test_voice_outside_pt_br_list_falls_back_to_default(monkeypatch):
    monkeypatch.setattr(tts_kokoro._settings, "aurora_tts_kokoro_voice", "af_heart")

    assert tts_kokoro.voice_name() == "pf_dora"


async def test_agent_speed_and_voice_are_sent(fake_kokoro):
    await tts_kokoro.synthesize(TEXT, "alicerce")

    payload = fake_kokoro.payloads()[0]
    assert (payload["voice"], payload["speed"]) == ("pm_alex", 0.96)


@pytest.mark.parametrize(
    "failure",
    [
        httpx.Response(500, text="erro interno"),
        httpx.Response(200, content=b""),
        httpx.ConnectError("sem servidor"),
        httpx.ReadTimeout("lento"),
    ],
)
async def test_server_failures_become_voice_unavailable(fake_kokoro, failure):
    fake_kokoro.responses = [failure]

    with pytest.raises(tts_common.VoiceUnavailable):
        await tts_kokoro.synthesize(TEXT)


async def test_blank_text_and_exhausted_budget_do_not_call_server(fake_kokoro):
    with pytest.raises(tts_common.VoiceUnavailable):
        await tts_kokoro.synthesize("   ")
    with pytest.raises(tts_common.VoiceUnavailable):
        await tts_kokoro.synthesize(TEXT, max_seconds=0)

    assert fake_kokoro.requests == []


def test_request_timeout_scales_with_text_between_floor_and_ceiling():
    assert tts_kokoro.request_timeout(0) == tts_kokoro.MIN_TIMEOUT_SECONDS
    assert tts_kokoro.request_timeout(16) == pytest.approx(4.4)
    assert tts_kokoro.request_timeout(84) == pytest.approx(14.6)  # medido: 13 a 21 s com 2 CPUs
    assert tts_kokoro.request_timeout(100) < tts_kokoro.request_timeout(120)
    assert tts_kokoro.request_timeout(1200) == 20.0  # teto da env


def test_request_timeout_uses_env_as_ceiling(monkeypatch):
    monkeypatch.setattr(tts_kokoro._settings, "aurora_tts_kokoro_timeout_seconds", 10)
    assert tts_kokoro.request_timeout(1200) == pytest.approx(10.0)
    assert tts_kokoro.request_timeout(20) == pytest.approx(5.0)
    monkeypatch.setattr(tts_kokoro._settings, "aurora_tts_kokoro_timeout_seconds", 2)
    assert tts_kokoro.request_timeout(0) == 2.0  # teto abaixo do piso: o teto vence


def test_request_timeout_is_capped_by_router_budget():
    assert tts_kokoro.request_timeout(1200, 3.5) == 3.5
    assert tts_kokoro.request_timeout(1200, 30) == 20.0
    assert tts_kokoro.request_timeout(10, -1) == 0.0


def test_worst_case_kokoro_timeout_leaves_room_for_the_reserve(monkeypatch):
    from app.services import tts_engine

    monkeypatch.setattr(tts_kokoro._settings, "aurora_tts_kokoro_timeout_seconds", 60)
    first_engine = tts_kokoro.request_timeout(1200, tts_engine.TOTAL_BUDGET_SECONDS)
    assert first_engine <= tts_engine.TOTAL_BUDGET_SECONDS < 20


async def test_synthesize_passes_text_scaled_timeout_to_client(fake_kokoro, monkeypatch):
    seen: list[float] = []
    original = tts_kokoro._client

    def spy(timeout):
        seen.append(timeout)
        return original(timeout)

    monkeypatch.setattr(tts_kokoro, "_client", spy)
    await tts_kokoro.synthesize("a" * 100)

    assert seen == [pytest.approx(17.0)]


async def test_skipped_errors_are_distinct_from_engine_failures(fake_kokoro):
    with pytest.raises(tts_common.VoiceSkipped):
        await tts_kokoro.synthesize("   ")
    with pytest.raises(tts_common.VoiceSkipped):
        await tts_kokoro.synthesize(TEXT, max_seconds=0)


async def test_repeated_phrase_is_served_from_cache(fake_kokoro):
    first = await tts_kokoro.synthesize(TEXT)
    second = await tts_kokoro.synthesize(TEXT)

    assert first[0] == second[0] == MP3
    assert len(fake_kokoro.requests) == 1
    assert tts_kokoro.cache_entries() == 1


async def test_cache_is_per_voice_and_disabled_with_zero(fake_kokoro, monkeypatch):
    await tts_kokoro.synthesize(TEXT, "alicerce")
    await tts_kokoro.synthesize(TEXT, "lume")
    assert len(fake_kokoro.requests) == 2

    monkeypatch.setattr(tts_kokoro._settings, "aurora_tts_cache_max_entries", 0)
    await tts_kokoro.synthesize(TEXT)
    await tts_kokoro.synthesize(TEXT)
    assert len(fake_kokoro.requests) == 4


async def test_logs_do_not_contain_spoken_text(fake_kokoro, caplog):
    secret = "segredo-que-nao-deve-aparecer"
    fake_kokoro.responses = [httpx.ConnectError(secret)]

    with caplog.at_level("INFO", logger=tts_kokoro.logger.name), pytest.raises(tts_common.VoiceUnavailable):
        await tts_kokoro.synthesize(secret)
    await tts_kokoro.synthesize(secret)

    assert secret not in caplog.text
    assert "chars=" in caplog.text


async def test_health_probe(fake_kokoro):
    assert await tts_kokoro.is_healthy() is True

    fake_kokoro.health_status = 503
    assert await tts_kokoro.is_healthy() is False


async def test_health_probe_false_when_server_is_unreachable(monkeypatch):
    def broken(timeout):
        def handler(_request):
            raise httpx.ConnectError("sem servidor")

        return httpx.AsyncClient(base_url=BASE_URL, timeout=timeout, transport=httpx.MockTransport(handler))

    monkeypatch.setattr(tts_kokoro, "_client", broken)

    assert await tts_kokoro.is_healthy() is False


async def test_warmup_precaches_fixed_phrases(fake_kokoro, monkeypatch):
    monkeypatch.setattr(tts_kokoro._settings, "aurora_tts_warmup", True)
    monkeypatch.setattr(tts_kokoro._settings, "aurora_tts_cache_max_entries", 32)

    warmed = await tts_kokoro.warmup()

    assert warmed == len(tts_common.WARMUP_PHRASES)
    sent = len(fake_kokoro.requests)
    await tts_kokoro.synthesize(tts_common.WARMUP_PHRASES[0], "aurora")
    assert len(fake_kokoro.requests) == sent  # veio do cache


async def test_warmup_is_best_effort_and_respects_flags(fake_kokoro, monkeypatch):
    monkeypatch.setattr(tts_kokoro._settings, "aurora_tts_cache_max_entries", 32)
    monkeypatch.setattr(tts_kokoro._settings, "aurora_tts_warmup", False)
    assert await tts_kokoro.warmup() == 0 and fake_kokoro.requests == []

    monkeypatch.setattr(tts_kokoro._settings, "aurora_tts_warmup", True)
    fake_kokoro.responses = [httpx.ConnectError("fora")] * 20
    assert await tts_kokoro.warmup() == 0  # nunca propaga


async def test_http_timeout_raises_voice_timeout_not_generic_failure(fake_kokoro):
    fake_kokoro.responses = [httpx.ReadTimeout("lento")]

    with pytest.raises(tts_common.VoiceTimeout):
        await tts_kokoro.synthesize(TEXT)


async def test_asyncio_timeout_raises_voice_timeout(fake_kokoro, monkeypatch):
    async def slow(*_args):
        await asyncio.sleep(1)

    monkeypatch.setattr(tts_kokoro, "_request_mp3", slow)
    monkeypatch.setattr(tts_kokoro, "request_timeout", lambda *_a: 0.01)

    with pytest.raises(tts_common.VoiceTimeout):
        await tts_kokoro.synthesize(TEXT)


def test_timeout_constants_match_measured_cpu_speed():
    assert tts_kokoro.MIN_TIMEOUT_SECONDS == 2.0
    assert tts_kokoro.TIMEOUT_SECONDS_PER_CHAR == 0.15
