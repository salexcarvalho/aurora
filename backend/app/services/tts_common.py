"""Peças compartilhadas pelos motores de voz (edge-tts e Kokoro): erro, cache e warmup."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable

from app.config import Settings

logger = logging.getLogger(__name__)

MIME_MP3 = "audio/mpeg"
LANGUAGE = "pt-BR"

# Frases fixas e frequentes da Aurora (texto idêntico ao que o frontend manda falar): pré-cacheadas
# no boot para a 1ª fala não pagar a conexão fria / o carregamento do modelo.
WARMUP_PHRASES: tuple[str, ...] = (
    "Demorei demais, tente de novo.",
    "Olá, Usuário. Como posso ajudar hoje?",
    "Abri o navegador.",
    "Abri uma nova aba.",
    "Abri uma nova janela.",
    "Fechei a aba.",
)


class VoiceUnavailable(RuntimeError):
    """Um motor de voz (ou o ffmpeg) está indisponível."""


class VoiceTimeout(VoiceUnavailable):
    """O motor estourou o tempo da síntese: provável frase pesada, não servidor morto (cooldown curto)."""


class VoiceSkipped(VoiceUnavailable):
    """O motor nem foi acionado (texto vazio, sem tempo restante): não é falha dele, não gera cooldown."""


def cache_key(*parts: str) -> str:
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


class AudioCache:
    """Cache LRU em memória de áudio; o limite vem de ``AURORA_TTS_CACHE_MAX_ENTRIES`` (0 desliga)."""

    def __init__(self, max_entries: Callable[[], int]) -> None:
        self._max_entries = max_entries
        self._items: OrderedDict[str, bytes] = OrderedDict()

    def __len__(self) -> int:
        return len(self._items)

    def clear(self) -> None:
        self._items.clear()

    def get(self, key: str) -> bytes | None:
        data = self._items.get(key)
        if data is not None:
            self._items.move_to_end(key)
        return data

    def put(self, key: str, data: bytes) -> None:
        max_entries = max(0, self._max_entries())
        if max_entries == 0:
            self._items.clear()
            return
        self._items[key] = data
        self._items.move_to_end(key)
        while len(self._items) > max_entries:
            self._items.popitem(last=False)


async def warm_cache(engine: str, settings: Settings, synthesize_aurora: Callable[[str], Awaitable[object]]) -> int:
    """Pré-cacheia as frases fixas com ``synthesize_aurora``. Best-effort: nunca propaga erro.

    A 1ª frase abre a conexão (ou carrega o modelo) sozinha; as demais vão em paralelo.
    Devolve quantas frases ficaram no cache.
    """
    limit = min(len(WARMUP_PHRASES), max(0, settings.aurora_tts_cache_max_entries))
    if not settings.aurora_tts_warmup or limit == 0:
        return 0
    started = time.perf_counter()
    phrases = WARMUP_PHRASES[:limit]

    async def warm(text: str) -> bool:
        try:
            await synthesize_aurora(text)
        except asyncio.CancelledError:
            raise
        except VoiceUnavailable:
            return False
        return True

    results = [await warm(phrases[0])]
    results.extend(await asyncio.gather(*(warm(text) for text in phrases[1:])))
    warmed = sum(results)
    elapsed_ms = round((time.perf_counter() - started) * 1000)
    logger.info("tts_warmup_done engine=%s phrases=%d/%d elapsed_ms=%d", engine, warmed, len(phrases), elapsed_ms)
    return warmed
