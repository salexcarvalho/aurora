"""Roteador dos motores de voz: Kokoro local (padrão) e edge-tts, com fallback automático nos dois sentidos.

``AURORA_TTS_ENGINE`` escolhe o principal; o outro é a reserva. Se o principal falhar, a mesma fala é
tentada na reserva dentro de um orçamento total (menor que o timeout do cliente web). Um motor que
acabou de falhar fica em "cooldown": por alguns segundos as falas vão direto à reserva, sem pagar o
timeout de novo. Só quando os dois falham a rota devolve 503 e o frontend usa a voz do navegador.
"""

from __future__ import annotations

import asyncio
import importlib.util
import logging
import time
from dataclasses import dataclass
from types import ModuleType

from app.config import get_settings
from app.services import tts_edge, tts_kokoro
from app.services.tts_common import LANGUAGE, VoiceSkipped, VoiceTimeout, VoiceUnavailable

logger = logging.getLogger(__name__)

_settings = get_settings()

KOKORO = "kokoro"
EDGE = "edge"
PROVIDERS = (KOKORO, EDGE)
# Teto da soma das tentativas de todos os motores: abaixo do timeout do cliente web (20 s).
TOTAL_BUDGET_SECONDS = 19.0
# Sem tempo útil restante, nem tenta o próximo motor.
_MIN_REMAINING_SECONDS = 1.0
# Depois de uma falha, o motor é pulado por este tempo (a reserva atende direto).
COOLDOWN_SECONDS = 20.0
# Timeout de uma frase pesada não é servidor morto: cooldown curto para a próxima frase tentar o principal.
TIMEOUT_COOLDOWN_SECONDS = 5.0
# Quando há reserva, o 1º motor deixa este tempo para ela (senão um Kokoro lento consome o orçamento todo).
_RESERVE_HEADROOM_SECONDS = 4.0

_MODULES: dict[str, ModuleType] = {KOKORO: tts_kokoro, EDGE: tts_edge}
_down_until: dict[str, float] = {}


@dataclass(frozen=True)
class Speech:
    audio: bytes
    mime: str
    provider: str
    voice: str
    language: str = LANGUAGE


def engine_order() -> tuple[str, str]:
    """``(principal, reserva)`` conforme ``AURORA_TTS_ENGINE``."""
    primary = _settings.aurora_tts_engine
    return (primary, EDGE if primary == KOKORO else KOKORO)


def _cooling(name: str) -> bool:
    return _down_until.get(name, 0.0) > time.monotonic()


def _sequence() -> list[str]:
    """Principal e reserva; quem está em cooldown vai para o fim (sem perder a ordem entre os demais)."""
    return sorted(engine_order(), key=_cooling)


async def synthesize(text: str, agent_id: str = "aurora") -> Speech:
    """Sintetiza com o motor principal e cai na reserva se falhar; ``VoiceUnavailable`` se todos falharem."""
    started = time.monotonic()
    for index, name in enumerate(_sequence()):
        remaining = TOTAL_BUDGET_SECONDS - (time.monotonic() - started)
        if index and remaining < _MIN_REMAINING_SECONDS:
            break
        allowed = remaining if index else max(0.0, remaining - _RESERVE_HEADROOM_SECONDS)
        try:
            audio, mime, profile = await _MODULES[name].synthesize(text, agent_id, allowed)
        except VoiceSkipped:
            # Entrada inválida ou sem tempo: não é falha do motor, então sem cooldown.
            logger.info("tts motor %s não acionado (sem texto ou sem tempo). chars=%d", name, len(text))
            continue
        except VoiceUnavailable as exc:
            cooldown = TIMEOUT_COOLDOWN_SECONDS if isinstance(exc, VoiceTimeout) else COOLDOWN_SECONDS
            _down_until[name] = time.monotonic() + cooldown
            logger.warning("tts motor %s falhou; tentando o próximo. chars=%d", name, len(text))
            continue
        _down_until.pop(name, None)
        return Speech(audio, mime, name, profile.voice)
    raise VoiceUnavailable("Voz indisponível: Kokoro (local) e edge-tts falharam.")


def _profile_rows(name: str) -> list[dict[str, str]]:
    agent_ids = (*sorted(tts_edge.AURORA_AGENT_IDS), *tts_edge.AGENT_PROFILES)
    if name == EDGE:
        return [tts_edge.profile_row(agent_id) for agent_id in agent_ids]
    rows = []
    for agent_id in agent_ids:
        profile = tts_kokoro.profile_for(agent_id)
        rate = f"{round((profile.speed - 1) * 100):+d}%"
        rows.append({"agent_id": agent_id, "voice": profile.voice, "rate": rate, "pitch": "+0Hz"})
    return rows


def _default_voice(name: str) -> str:
    return tts_kokoro.voice_name() if name == KOKORO else tts_edge.voice_name()


async def _healthy(name: str) -> bool:
    if name == KOKORO:
        return await tts_kokoro.is_healthy()
    return importlib.util.find_spec("edge_tts") is not None and not _cooling(EDGE)


def _problems(primary: str, reserve: str, primary_ok: bool, reserve_ok: bool) -> list[str]:
    problems: list[str] = []
    if EDGE in (primary, reserve) and importlib.util.find_spec("edge_tts") is None:
        problems.append("Pacote edge-tts não instalado.")
    if primary_ok:
        return problems
    if reserve_ok:
        problems.append(f"Motor principal ({primary}) indisponível; usando {reserve}.")
    else:
        problems.append("Nenhum motor de voz disponível.")
    return problems


async def status() -> dict[str, object]:
    """Motor principal, saúde de cada motor e perfis de voz do principal (rota ``/api/tts/status``)."""
    primary, reserve = engine_order()
    primary_ok, reserve_ok = await asyncio.gather(_healthy(primary), _healthy(reserve))
    problems = _problems(primary, reserve, primary_ok, reserve_ok)
    return {
        "enabled": primary_ok or reserve_ok,
        "engine": primary,
        "default_voice": _default_voice(primary),
        "profiles": _profile_rows(primary),
        "cache_entries": tts_edge.cache_entries() + tts_kokoro.cache_entries(),
        "problems": problems,
        "primary": {"engine": primary, "healthy": primary_ok, "voice": _default_voice(primary)},
        "fallback": {"engine": reserve, "healthy": reserve_ok, "voice": _default_voice(reserve)},
    }


async def warmup() -> int:
    """Aquece os dois motores (frases fixas no cache), em paralelo. Nunca propaga erro."""
    results = await asyncio.gather(tts_kokoro.warmup(), tts_edge.warmup(), return_exceptions=True)
    return sum(item for item in results if isinstance(item, int))


def _ffmpeg_command() -> list[str]:
    return [
        _settings.aurora_tts_ffmpeg_bin,
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        "pipe:0",
        "-vn",
        "-c:a",
        "libopus",
        "-b:a",
        "32k",
        "-ar",
        "48000",
        "-ac",
        "1",
        "-f",
        "ogg",
        "pipe:1",
    ]


async def _to_ogg_opus(audio: bytes) -> bytes:
    proc: asyncio.subprocess.Process | None = None
    try:
        proc = await asyncio.create_subprocess_exec(
            *_ffmpeg_command(),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await asyncio.wait_for(
            proc.communicate(audio),
            timeout=_settings.aurora_tts_ffmpeg_timeout_seconds,
        )
    # TimeoutError é subclasse de OSError (py3.11+): tratar o timeout ANTES, senão o ffmpeg não é morto.
    except asyncio.TimeoutError as exc:
        if proc is not None and proc.returncode is None:
            proc.kill()
            await proc.wait()
        raise VoiceUnavailable("Timeout do ffmpeg ao gerar OGG/Opus.") from exc
    except OSError as exc:
        raise VoiceUnavailable("ffmpeg indisponível para gerar OGG/Opus.") from exc
    except asyncio.CancelledError:
        if proc is not None and proc.returncode is None:
            proc.kill()
            await proc.wait()
        raise
    if proc.returncode != 0 or not stdout:
        raise VoiceUnavailable("ffmpeg falhou ao gerar OGG/Opus.")
    return stdout


async def synthesize_ogg_opus(text: str, agent_id: str = "aurora") -> bytes:
    """Sintetiza (motor principal, com reserva) e devolve OGG/Opus para o sendVoice do Telegram.

    Usa ffmpeg (libopus). Levanta ``VoiceUnavailable`` se os motores ou o ffmpeg estiverem indisponíveis.
    """
    speech = await synthesize(text, agent_id)
    ogg = await _to_ogg_opus(speech.audio)
    logger.info("tts ogg/opus provider=%s chars=%d bytes=%d", speech.provider, len(text), len(ogg))
    return ogg
