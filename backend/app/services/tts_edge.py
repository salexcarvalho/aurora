"""Motor edge-tts (vozes neurais da Microsoft): reserva do Kokoro local (ou principal, se configurado).

Quem decide entre os motores e faz o fallback é ``tts_engine``. Este módulo só sintetiza com o
serviço online da Microsoft (o texto falado sai da máquina); os logs registram apenas tamanhos,
nunca o conteúdo falado.
"""

from __future__ import annotations

import asyncio
import importlib.util
import logging
from dataclasses import dataclass

from app.config import get_settings
from app.services.tts_common import (
    LANGUAGE,
    MIME_MP3,
    AudioCache,
    VoiceSkipped,
    VoiceUnavailable,
    cache_key,
    warm_cache,
)

logger = logging.getLogger(__name__)

_settings = get_settings()

PROVIDER = "edge"

# Vozes neurais pt-BR do edge-tts (`python -m edge_tts --list-voices`). Não existe
# voz masculina Multilingual em pt-BR; a mais natural feminina é a Thalita.
VOICE_FEMALE = "pt-BR-ThalitaMultilingualNeural"
VOICE_FEMALE_ALT = "pt-BR-FranciscaNeural"
VOICE_MALE = "pt-BR-AntonioNeural"
NEURAL_SUFFIX = "Neural"

# Agentes que falam com a voz configurada da Aurora (AURORA_TTS_VOICE).
AURORA_AGENT_IDS = frozenset({"aurora"})
# Uma nova tentativa só se sobrar tempo útil no orçamento total (AURORA_TTS_TIMEOUT_SECONDS).
_MIN_RETRY_SECONDS = 1.0
# Timeout por trecho proporcional ao tamanho: o teto é AURORA_TTS_TIMEOUT_SECONDS. A conexão nova com
# a Microsoft trava em ~40% das vezes (connect/TLS) e a seguinte conecta em milissegundos: falha ANTES
# do primeiro dado é retentada rápido (conexão curta, pausa mínima), dentro do orçamento total.
_ATTEMPT_BASE_SECONDS = 3.0
_ATTEMPT_SECONDS_PER_CHAR = 0.04
_MIN_ATTEMPT_SECONDS = 4.0
CONNECT_TIMEOUT_SECONDS = 3
MAX_ATTEMPTS = 4
_RETRY_DELAY_SECONDS = 0.2

_audio_cache = AudioCache(lambda: _settings.aurora_tts_cache_max_entries)


@dataclass(frozen=True)
class VoiceProfile:
    voice: str
    rate: str = "+0%"
    pitch: str = "+0Hz"


# Variação leve de ritmo/tom por agente sobre a mesma voz neural, sem perder naturalidade.
AGENT_PROFILES: dict[str, VoiceProfile] = {
    "bussola": VoiceProfile(VOICE_MALE, "-6%", "-8Hz"),
    "atlas": VoiceProfile(VOICE_MALE, "-2%", "-2Hz"),
    "pilar": VoiceProfile(VOICE_MALE, "+4%", "+2Hz"),
    "crivo": VoiceProfile(VOICE_MALE, "-8%", "-14Hz"),
    "farol": VoiceProfile(VOICE_FEMALE_ALT, "-2%", "-2Hz"),
    "eco": VoiceProfile(VOICE_MALE, "+8%", "+6Hz"),
    "cume": VoiceProfile(VOICE_MALE, "+2%", "-2Hz"),
    "alicerce": VoiceProfile(VOICE_MALE, "-4%", "-8Hz"),
    "sentinela": VoiceProfile(VOICE_MALE, "-4%", "-6Hz"),
    "vigia": VoiceProfile(VOICE_MALE, "-6%", "-4Hz"),
    "acervo": VoiceProfile(VOICE_MALE, "-4%", "+0Hz"),
    "lume": VoiceProfile(VOICE_FEMALE_ALT, "+6%", "+4Hz"),
    "sonda": VoiceProfile(VOICE_MALE, "+10%", "+8Hz"),
    "orbita": VoiceProfile(VOICE_MALE, "+4%", "+0Hz"),
    "engrenagem": VoiceProfile(VOICE_MALE, "+6%", "+4Hz"),
}
DEFAULT_PROFILE = VoiceProfile(VOICE_MALE)


def voice_name() -> str:
    """Voz da Aurora. Valor que não for neural volta ao padrão (nada de voz robótica)."""
    configured = _settings.aurora_tts_voice.strip()
    return configured if configured.endswith(NEURAL_SUFFIX) else VOICE_FEMALE


def profile_for(agent_id: str) -> VoiceProfile:
    if agent_id in AURORA_AGENT_IDS:
        return VoiceProfile(voice_name())
    return AGENT_PROFILES.get(agent_id, DEFAULT_PROFILE)


def profile_metadata(agent_id: str) -> dict[str, str]:
    return {"provider": PROVIDER, "voice": profile_for(agent_id).voice, "language": LANGUAGE}


def profile_row(agent_id: str) -> dict[str, str]:
    profile = profile_for(agent_id)
    return {"agent_id": agent_id, "voice": profile.voice, "rate": profile.rate, "pitch": profile.pitch}


def cache_entries() -> int:
    return len(_audio_cache)


def status() -> dict[str, object]:
    available = importlib.util.find_spec("edge_tts") is not None
    return {
        "enabled": available,
        "engine": PROVIDER,
        "default_voice": voice_name(),
        "profiles": [profile_row(agent_id) for agent_id in (*sorted(AURORA_AGENT_IDS), *AGENT_PROFILES)],
        "cache_entries": len(_audio_cache),
        "problems": [] if available else ["Pacote edge-tts não instalado."],
    }


def _cache_key(text: str, profile: VoiceProfile) -> str:
    return cache_key(PROVIDER, profile.voice, profile.rate, profile.pitch, text)


class _BeforeFirstData(Exception):  # noqa: N818 - sinal interno; a causa original vem em __cause__
    """Falha antes de qualquer dado do serviço (conexão/TLS/handshake): segura para repetir."""


async def _edge_mp3(text: str, profile: VoiceProfile, timeout: float) -> bytes:
    import edge_tts

    # edge-tts valida `int` nos timeouts (float levanta TypeError); `timeout` pode ser float (retry).
    communicate = edge_tts.Communicate(
        text,
        profile.voice,
        rate=profile.rate,
        pitch=profile.pitch,
        connect_timeout=max(1, min(int(timeout), CONNECT_TIMEOUT_SECONDS)),
        receive_timeout=max(1, int(timeout)),
    )
    received = False

    async def collect() -> bytes:
        nonlocal received
        parts: list[bytes] = []
        async for chunk in communicate.stream():
            received = True
            if chunk["type"] == "audio":
                parts.append(chunk["data"])
        return b"".join(parts)

    try:
        data = await asyncio.wait_for(collect(), timeout=timeout)
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 - classificado abaixo
        if received:
            raise
        raise _BeforeFirstData from exc
    if not data:
        raise VoiceUnavailable("edge-tts não devolveu áudio.")
    return data


def total_budget(max_seconds: float | None = None) -> float:
    """Orçamento total por frase: ``AURORA_TTS_TIMEOUT_SECONDS``, limitado pelo que o roteador ainda tem."""
    configured = float(_settings.aurora_tts_timeout_seconds)
    return configured if max_seconds is None else max(0.0, min(configured, max_seconds))


def attempt_timeout(text: str, max_seconds: float | None = None) -> float:
    """Tempo máximo de uma tentativa: cresce com o texto e nunca passa do teto do orçamento."""
    scaled = _ATTEMPT_BASE_SECONDS + len(text) * _ATTEMPT_SECONDS_PER_CHAR
    return min(total_budget(max_seconds), max(_MIN_ATTEMPT_SECONDS, scaled))


async def _edge_with_retry(text: str, profile: VoiceProfile, max_seconds: float | None = None) -> bytes:
    """Até ``MAX_ATTEMPTS`` tentativas para falha de conexão, sem backoff longo, dentro do orçamento."""
    attempt_budget = attempt_timeout(text, max_seconds)
    loop = asyncio.get_running_loop()
    deadline = loop.time() + total_budget(max_seconds)
    attempt = 0
    while True:
        attempt += 1
        try:
            budget = attempt_budget if attempt == 1 else min(attempt_budget, deadline - loop.time())
            return await _edge_mp3(text, profile, budget)
        except _BeforeFirstData as failure:
            cause = failure.__cause__ or failure
            if attempt >= MAX_ATTEMPTS or deadline - loop.time() - _RETRY_DELAY_SECONDS < _MIN_RETRY_SECONDS:
                raise cause from None
            logger.warning(
                "tts edge conexão falhou (%s); tentativa %d/%d. chars=%d",
                type(cause).__name__,
                attempt,
                MAX_ATTEMPTS,
                len(text),
            )
            await asyncio.sleep(_RETRY_DELAY_SECONDS)


async def synthesize(
    text: str, agent_id: str = "aurora", max_seconds: float | None = None
) -> tuple[bytes, str, VoiceProfile]:
    """Sintetiza com o edge-tts. Devolve ``(audio_mp3, mime, perfil_usado)``.

    Frases repetidas saem do cache em memória. Falha (rede, timeout) levanta
    ``VoiceUnavailable``: o roteador decide entre o outro motor, a voz do navegador ou só texto.
    ``max_seconds`` limita o orçamento quando outro motor já gastou parte do tempo.
    """
    if not text.strip():
        raise VoiceSkipped("Texto vazio.")

    profile = profile_for(agent_id)
    key = _cache_key(text, profile)
    cached = _audio_cache.get(key)
    if cached is not None:
        logger.info("tts edge cache_hit chars=%d bytes=%d", len(text), len(cached))
        return cached, MIME_MP3, profile
    try:
        audio = await _edge_with_retry(text, profile, max_seconds)
    except asyncio.CancelledError:
        raise
    except VoiceUnavailable:
        raise
    except Exception as exc:  # noqa: BLE001 - qualquer falha online vira VoiceUnavailable para o roteador
        logger.warning("tts edge falhou (%s). chars=%d", type(exc).__name__, len(text))
        raise VoiceUnavailable("Voz neural (edge-tts) indisponível.") from exc
    _audio_cache.put(key, audio)
    logger.info("tts edge chars=%d bytes=%d", len(text), len(audio))
    return audio, MIME_MP3, profile


async def warmup() -> int:
    """Aquece o edge-tts com a voz da Aurora e pré-cacheia as frases fixas. Best-effort."""
    if importlib.util.find_spec("edge_tts") is None:
        return 0

    async def warm(text: str) -> object:
        return await synthesize(text, "aurora")

    return await warm_cache(PROVIDER, _settings, warm)
