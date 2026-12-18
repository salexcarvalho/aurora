from __future__ import annotations

import asyncio

import pytest

from app.services import tts_common, tts_edge

MP3 = b"ID3-fake-mp3"
TEXT = "Bom dia, Usuário."
FEMALE = "pt-BR-ThalitaMultilingualNeural"


class _FakeCommunicate:
    """Substitui edge_tts.Communicate: devolve chunks sem rede."""

    instances: list[_FakeCommunicate] = []
    errors: list[Exception] = []

    def __init__(self, text, voice, **kwargs):
        self.text = text
        self.voice = voice
        self.kwargs = kwargs
        type(self).instances.append(self)

    async def stream(self):
        if type(self).errors:
            raise type(self).errors.pop(0)
        yield {"type": "WordBoundary", "offset": 0, "duration": 1, "text": "x"}
        yield {"type": "audio", "data": MP3[:4]}
        yield {"type": "audio", "data": MP3[4:]}


@pytest.fixture
def fake_edge(monkeypatch):
    import edge_tts

    _FakeCommunicate.instances = []
    _FakeCommunicate.errors = []
    tts_edge._audio_cache.clear()
    monkeypatch.setattr(edge_tts, "Communicate", _FakeCommunicate)
    monkeypatch.setattr(tts_edge._settings, "aurora_tts_voice", FEMALE)
    monkeypatch.setattr(tts_edge._settings, "aurora_tts_timeout_seconds", 15)
    monkeypatch.setattr(tts_edge._settings, "aurora_tts_cache_max_entries", 4)
    return _FakeCommunicate


def _fail(fake, *errors: Exception) -> None:
    fake.errors = list(errors)


async def test_edge_ok_returns_mp3_with_configured_voice(fake_edge):
    audio, mime, profile = await tts_edge.synthesize(TEXT)

    assert (audio, mime) == (MP3, "audio/mpeg")
    assert profile.voice == FEMALE
    assert fake_edge.instances[0].voice == FEMALE


async def test_every_agent_profile_is_neural_pt_br():
    voices = {profile.voice for profile in tts_edge.AGENT_PROFILES.values()}

    assert voices <= {tts_edge.VOICE_MALE, tts_edge.VOICE_FEMALE_ALT, tts_edge.VOICE_FEMALE}
    assert all(voice.startswith("pt-BR-") and voice.endswith("Neural") for voice in voices)
    assert len(tts_edge.AGENT_PROFILES) == 15  # os 15 especialistas; Aurora usam AURORA_TTS_VOICE


async def test_agent_voice_mapping(fake_edge):
    assert tts_edge.profile_for("aurora").voice == FEMALE
    assert tts_edge.profile_for("aurora").voice == FEMALE
    assert tts_edge.profile_for("farol").voice == tts_edge.VOICE_FEMALE_ALT
    assert tts_edge.profile_for("lume").voice == tts_edge.VOICE_FEMALE_ALT
    assert tts_edge.profile_for("alicerce").voice == tts_edge.VOICE_MALE
    assert tts_edge.profile_for("agente-desconhecido").voice == tts_edge.VOICE_MALE

    await tts_edge.synthesize(TEXT, "crivo")
    sent = fake_edge.instances[0]
    assert sent.voice == tts_edge.VOICE_MALE
    assert sent.kwargs["rate"] == tts_edge.AGENT_PROFILES["crivo"].rate
    assert sent.kwargs["pitch"] == tts_edge.AGENT_PROFILES["crivo"].pitch


async def test_non_neural_configured_voice_is_ignored(fake_edge, monkeypatch):
    monkeypatch.setattr(tts_edge._settings, "aurora_tts_voice", "pt-BR-Robotica")

    assert tts_edge.voice_name() == tts_edge.VOICE_FEMALE


@pytest.fixture(autouse=True)
def _no_retry_delay(monkeypatch):
    monkeypatch.setattr(tts_edge, "_RETRY_DELAY_SECONDS", 0.0)


async def test_three_connection_failures_then_success(fake_edge):
    _fail(fake_edge, ConnectionError("sem rede"), asyncio.TimeoutError(), ConnectionError("sem rede"))

    audio, _mime, _profile = await tts_edge.synthesize(TEXT)

    assert audio == MP3
    assert len(fake_edge.instances) == 4


async def test_all_connection_failures_raise_unavailable(fake_edge):
    _fail(fake_edge, *(ConnectionError("sem rede") for _ in range(4)))

    with pytest.raises(tts_edge.VoiceUnavailable):
        await tts_edge.synthesize(TEXT)

    assert len(fake_edge.instances) == tts_edge.MAX_ATTEMPTS == 4


async def test_connection_retry_logs_attempt_number_without_text(fake_edge, caplog):
    secret = "segredo do usuario"
    _fail(fake_edge, ConnectionError("sem rede"))

    with caplog.at_level("WARNING", logger="app.services.tts_edge"):
        await tts_edge.synthesize(secret)

    assert any("tentativa 1/4" in record.getMessage() for record in caplog.records)
    assert secret not in caplog.text


async def test_connect_timeout_is_short_and_fixed(fake_edge):
    await tts_edge.synthesize("palavra " * 20)

    assert fake_edge.instances[0].kwargs["connect_timeout"] == tts_edge.CONNECT_TIMEOUT_SECONDS == 3


async def test_failure_after_first_data_is_not_retried(fake_edge, monkeypatch):
    class _MidStream(fake_edge):
        async def stream(self):
            yield {"type": "audio", "data": MP3}
            raise ConnectionError("caiu no meio")

    import edge_tts

    monkeypatch.setattr(edge_tts, "Communicate", _MidStream)

    with pytest.raises(tts_edge.VoiceUnavailable):
        await tts_edge.synthesize(TEXT)

    assert len(fake_edge.instances) == 1


def test_attempt_timeout_scales_with_length_and_respects_cap(monkeypatch):
    monkeypatch.setattr(tts_edge._settings, "aurora_tts_timeout_seconds", 15)

    short, medium, huge = (tts_edge.attempt_timeout("a" * n) for n in (10, 150, 5000))

    assert short == 4.0  # piso
    assert short < medium < huge
    assert huge == 15.0  # teto configurado
    assert tts_edge.attempt_timeout("a" * 5000, max_seconds=6.0) == 6.0  # o roteador pode limitar o orçamento


async def test_retry_skipped_when_time_budget_is_spent(fake_edge, monkeypatch):
    monkeypatch.setattr(tts_edge, "_MIN_RETRY_SECONDS", 1_000.0)
    _fail(fake_edge, ConnectionError("sem rede"))

    with pytest.raises(tts_edge.VoiceUnavailable):
        await tts_edge.synthesize(TEXT)

    assert len(fake_edge.instances) == 1


async def test_timeout_setting_is_the_cap_passed_to_edge(fake_edge, monkeypatch):
    monkeypatch.setattr(tts_edge._settings, "aurora_tts_timeout_seconds", 12)

    await tts_edge.synthesize("palavra " * 60)

    assert fake_edge.instances[0].kwargs["receive_timeout"] == 12
    await tts_edge.synthesize(TEXT)
    assert fake_edge.instances[1].kwargs["receive_timeout"] == 4  # trecho curto: orçamento menor


async def test_blank_text_is_rejected(fake_edge):
    with pytest.raises(tts_edge.VoiceUnavailable):
        await tts_edge.synthesize("   ")


async def test_repeated_phrase_is_served_from_cache(fake_edge):
    first = await tts_edge.synthesize(TEXT, "alicerce")
    second = await tts_edge.synthesize(TEXT, "alicerce")

    assert first[0] == second[0] == MP3
    assert len(fake_edge.instances) == 1
    assert tts_edge.status()["cache_entries"] == 1


async def test_cache_is_per_voice_and_bounded(fake_edge):
    await tts_edge.synthesize(TEXT, "alicerce")
    await tts_edge.synthesize(TEXT, "lume")
    assert len(fake_edge.instances) == 2

    for index in range(6):
        await tts_edge.synthesize(f"frase {index}", "alicerce")

    assert len(tts_edge._audio_cache) == 4


async def test_cache_disabled_with_zero_entries(fake_edge, monkeypatch):
    monkeypatch.setattr(tts_edge._settings, "aurora_tts_cache_max_entries", 0)

    await tts_edge.synthesize(TEXT)
    await tts_edge.synthesize(TEXT)

    assert len(fake_edge.instances) == 2


async def test_logs_do_not_contain_spoken_text(fake_edge, caplog):
    secret = "segredo-que-nao-deve-aparecer"
    _fail(fake_edge, *(ConnectionError(secret) for _ in range(4)))

    with caplog.at_level("INFO", logger=tts_edge.logger.name), pytest.raises(tts_edge.VoiceUnavailable):
        await tts_edge.synthesize(secret)

    assert secret not in caplog.text
    assert "chars=" in caplog.text


def test_status_lists_all_profiles():
    out = tts_edge.status()

    assert out["enabled"] is True
    assert out["engine"] == "edge"
    agent_ids = {row["agent_id"] for row in out["profiles"]}
    assert {"aurora", "alicerce", "lume"} <= agent_ids
    assert len(agent_ids) == 16


async def test_communicate_receives_int_timeouts_even_with_float_budget(fake_edge):
    await tts_edge._edge_mp3(TEXT, tts_edge.profile_for("aurora"), 12.7)

    kwargs = fake_edge.instances[0].kwargs
    assert isinstance(kwargs["connect_timeout"], int) and isinstance(kwargs["receive_timeout"], int)
    assert (kwargs["connect_timeout"], kwargs["receive_timeout"]) == (3, 12)


async def test_warmup_precaches_fixed_phrases_with_aurora_voice(fake_edge, monkeypatch):
    monkeypatch.setattr(tts_edge._settings, "aurora_tts_warmup", True)
    monkeypatch.setattr(tts_edge._settings, "aurora_tts_cache_max_entries", 32)

    warmed = await tts_edge.warmup()

    assert warmed == len(tts_common.WARMUP_PHRASES)
    assert {i.voice for i in fake_edge.instances} == {FEMALE}
    sent = len(fake_edge.instances)
    audio, _mime, _profile = await tts_edge.synthesize(tts_common.WARMUP_PHRASES[0], "aurora")
    assert audio == MP3 and len(fake_edge.instances) == sent  # veio do cache, sem nova chamada


async def test_warmup_is_best_effort_and_respects_flags(fake_edge, monkeypatch):
    monkeypatch.setattr(tts_edge._settings, "aurora_tts_cache_max_entries", 32)
    monkeypatch.setattr(tts_edge._settings, "aurora_tts_warmup", False)
    assert await tts_edge.warmup() == 0 and fake_edge.instances == []

    monkeypatch.setattr(tts_edge._settings, "aurora_tts_warmup", True)
    monkeypatch.setattr(tts_edge._settings, "aurora_tts_cache_max_entries", 0)
    assert await tts_edge.warmup() == 0 and fake_edge.instances == []

    monkeypatch.setattr(tts_edge._settings, "aurora_tts_cache_max_entries", 32)
    fake_edge.errors = [RuntimeError("sem rede")] * (6 * tts_edge.MAX_ATTEMPTS)
    assert await tts_edge.warmup() == 0  # nunca propaga
