"""Motor Kokoro-82M (voz local, offline) via servidor Kokoro-FastAPI, API compatível com OpenAI.

O servidor roda no serviço ``kokoro`` do docker-compose (imagem CPU com tag fixa); o backend só faz
HTTP (``POST /v1/audio/speech``, ``GET /health``), sem torch nem espeak. O texto falado não sai da
máquina e os logs registram apenas tamanhos. O idioma vem do prefixo da voz (``p`` = pt-BR).
"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass

import httpx

from app.config import get_settings
from app.services import tts_edge
from app.services.tts_common import (
    MIME_MP3,
    AudioCache,
    VoiceSkipped,
    VoiceTimeout,
    VoiceUnavailable,
    cache_key,
    warm_cache,
)

logger = logging.getLogger(__name__)

_settings = get_settings()

PROVIDER = "kokoro"
MODEL = "kokoro"
AUDIO_FORMAT = "mp3"

# Vozes pt-BR do Kokoro-82M (lang_code "p"): uma feminina e duas masculinas.
VOICE_FEMALE = "pf_dora"
VOICE_MALE = "pm_alex"
VOICE_MALE_ALT = "pm_santa"
PT_BR_VOICES = frozenset({VOICE_FEMALE, VOICE_MALE, VOICE_MALE_ALT})
_EDGE_FEMALE_VOICES = frozenset({tts_edge.VOICE_FEMALE, tts_edge.VOICE_FEMALE_ALT})

MIN_SPEED = 0.7
MAX_SPEED = 1.3
HEALTH_TIMEOUT_SECONDS = 1.5
# Timeout por tamanho do texto: piso + tempo por caractere, limitado por AURORA_TTS_KOKORO_TIMEOUT_SECONDS
# e pelo orçamento restante do roteador (a soma de todos os motores fica abaixo dos 20 s do cliente web).
# Medido em CPU: 84 caracteres levam 13 a 21 s com 2 CPUs e 5 a 9 s com 8 CPUs (~0,1 a 0,25 s/caractere).
MIN_TIMEOUT_SECONDS = 2.0
TIMEOUT_SECONDS_PER_CHAR = 0.15
_RATE_PATTERN = re.compile(r"^([+-]\d{1,3})%$")

_audio_cache = AudioCache(lambda: _settings.aurora_tts_cache_max_entries)


@dataclass(frozen=True)
class KokoroProfile:
    voice: str
    speed: float = 1.0


def voice_name() -> str:
    """Voz da Aurora. Valor fora das vozes pt-BR do Kokoro volta ao padrão ``pf_dora``."""
    configured = _settings.aurora_tts_kokoro_voice.strip()
    return configured if configured in PT_BR_VOICES else VOICE_FEMALE


def _speed_from_edge_rate(rate: str) -> float:
    """``-6%`` do perfil edge vira ``speed`` 0.94; o ``pitch`` do edge não tem equivalente e é ignorado."""
    match = _RATE_PATTERN.match(rate)
    if match is None:
        return 1.0
    return min(MAX_SPEED, max(MIN_SPEED, 1.0 + int(match.group(1)) / 100))


def profile_for(agent_id: str) -> KokoroProfile:
    """Aurora usam ``AURORA_TTS_KOKORO_VOICE``; os demais herdam gênero e ritmo do perfil edge."""
    if agent_id in tts_edge.AURORA_AGENT_IDS:
        return KokoroProfile(voice_name())
    edge_profile = tts_edge.AGENT_PROFILES.get(agent_id, tts_edge.DEFAULT_PROFILE)
    voice = VOICE_FEMALE if edge_profile.voice in _EDGE_FEMALE_VOICES else VOICE_MALE
    return KokoroProfile(voice, _speed_from_edge_rate(edge_profile.rate))


def _client(timeout: float) -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=_settings.aurora_tts_kokoro_url.rstrip("/"), timeout=timeout)


def request_timeout(text_chars: int = 0, max_seconds: float | None = None) -> float:
    """Timeout da síntese: ``piso + 0,15 s/caractere``, nunca acima do teto configurado nem do orçamento restante."""
    ceiling = float(_settings.aurora_tts_kokoro_timeout_seconds)
    scaled = min(ceiling, MIN_TIMEOUT_SECONDS + TIMEOUT_SECONDS_PER_CHAR * max(0, text_chars))
    return scaled if max_seconds is None else max(0.0, min(scaled, max_seconds))


async def _request_mp3(text: str, profile: KokoroProfile, timeout: float) -> bytes:
    payload = {
        "model": MODEL,
        "input": text,
        "voice": profile.voice,
        "response_format": AUDIO_FORMAT,
        "speed": profile.speed,
        "stream": False,
    }
    async with _client(timeout) as client:
        response = await client.post("/v1/audio/speech", json=payload)
    response.raise_for_status()
    return response.content


async def synthesize(
    text: str, agent_id: str = "aurora", max_seconds: float | None = None
) -> tuple[bytes, str, KokoroProfile]:
    """Sintetiza com o Kokoro local. Devolve ``(audio_mp3, mime, perfil_usado)``.

    Qualquer falha (servidor fora, timeout, HTTP de erro, áudio vazio) vira ``VoiceUnavailable``
    para o roteador cair na reserva.
    """
    if not text.strip():
        raise VoiceSkipped("Texto vazio.")

    profile = profile_for(agent_id)
    key = cache_key(PROVIDER, profile.voice, f"{profile.speed:.2f}", text)
    cached = _audio_cache.get(key)
    if cached is not None:
        logger.info("tts kokoro cache_hit chars=%d bytes=%d", len(text), len(cached))
        return cached, MIME_MP3, profile
    timeout = request_timeout(len(text), max_seconds)
    if timeout <= 0:
        raise VoiceSkipped("Sem tempo restante para o Kokoro.")
    try:
        audio = await asyncio.wait_for(_request_mp3(text, profile, timeout), timeout=timeout)
    except asyncio.CancelledError:
        raise
    except (TimeoutError, httpx.TimeoutException) as exc:
        logger.warning("tts kokoro estourou %.1fs. chars=%d", timeout, len(text))
        raise VoiceTimeout("Voz local (Kokoro) excedeu o tempo.") from exc
    except Exception as exc:  # noqa: BLE001 - qualquer falha do servidor local vira VoiceUnavailable
        logger.warning("tts kokoro falhou (%s). chars=%d", type(exc).__name__, len(text))
        raise VoiceUnavailable("Voz local (Kokoro) indisponível.") from exc
    if not audio:
        raise VoiceUnavailable("Kokoro não devolveu áudio.")
    _audio_cache.put(key, audio)
    logger.info("tts kokoro chars=%d bytes=%d", len(text), len(audio))
    return audio, MIME_MP3, profile


async def is_healthy() -> bool:
    """Sonda ``GET /health`` do servidor Kokoro com timeout curto."""
    try:
        async with _client(HEALTH_TIMEOUT_SECONDS) as client:
            response = await client.get("/health")
    except Exception:  # noqa: BLE001 - qualquer falha de rede significa "não saudável"
        return False
    return response.status_code == 200


def cache_entries() -> int:
    return len(_audio_cache)


async def warmup() -> int:
    """Pré-cacheia as frases fixas com a voz da Aurora (e já carrega o modelo no servidor). Best-effort."""

    async def warm(text: str) -> object:
        return await synthesize(text, "aurora")

    return await warm_cache(PROVIDER, _settings, warm)
