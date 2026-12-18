from __future__ import annotations

from fastapi import APIRouter, HTTPException, Response

from app.schemas import TTSRequest, TTSStatusOut
from app.services import tts_engine
from app.services.tts_common import VoiceUnavailable

router = APIRouter(prefix="/tts", tags=["tts"])


@router.get("/status", response_model=TTSStatusOut)
async def status():
    return await tts_engine.status()


@router.post("/synthesize")
async def synthesize(body: TTSRequest):
    """Voz do agente (Kokoro local, com edge-tts de reserva). Se todos falharem, 503; o cliente decide o fallback."""
    try:
        speech = await tts_engine.synthesize(body.text, body.agent_id)
    except VoiceUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return Response(
        content=speech.audio,
        media_type=speech.mime,
        headers={
            "X-Jarvis-TTS-Provider": speech.provider,
            "X-Jarvis-TTS-Voice": speech.voice,
            "X-Jarvis-TTS-Language": speech.language,
        },
    )
