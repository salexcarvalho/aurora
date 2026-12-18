from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException, Request, status

from app.config import get_settings
from app.schemas import STTStatusOut, STTTranscriptionOut
from app.services import stt

router = APIRouter(prefix="/stt", tags=["stt"])
_settings = get_settings()

_AUDIO_TYPES = {
    "audio/webm": ".webm",
    "video/webm": ".webm",
    "audio/ogg": ".ogg",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/mpeg": ".mp3",
    "audio/mp4": ".m4a",
}


@router.get("/status", response_model=STTStatusOut)
async def service_status():
    # nvidia-smi pode bloquear até o timeout: fora do event loop.
    return await asyncio.to_thread(stt.status)


async def _bounded_audio(request: Request) -> bytes:
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > _settings.local_stt_max_audio_bytes:
                raise HTTPException(
                    status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="Bloco de áudio muito grande."
                )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Content-Length inválido.") from exc
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > _settings.local_stt_max_audio_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="Bloco de áudio muito grande."
            )
    return bytes(data)


@router.post("/transcribe", response_model=STTTranscriptionOut)
async def transcribe(request: Request):
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    suffix = _AUDIO_TYPES.get(content_type)
    if suffix is None:
        raise HTTPException(status_code=415, detail="Formato de áudio não suportado.")
    data = await _bounded_audio(request)
    try:
        result = await stt.transcribe(data, suffix=suffix)
    except stt.STTUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except stt.STTTimeout as exc:
        raise HTTPException(status_code=504, detail=str(exc)) from exc
    except stt.STTInvalidAudio as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return STTTranscriptionOut(
        text=result.text,
        language=result.language,
        duration_seconds=result.duration_seconds,
    )
