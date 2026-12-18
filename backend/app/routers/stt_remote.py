from __future__ import annotations

from fastapi import APIRouter

from app.services import stt_remote

router = APIRouter(prefix="/stt/remote", tags=["stt"])


@router.get("/status")
async def remote_status() -> dict:
    """Saúde do agente STT remoto (cache curto). Nunca expõe URL, token ou hostname."""
    return (await stt_remote.get_client().health()).to_public()
