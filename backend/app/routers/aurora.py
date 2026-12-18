"""Aurora · Cérebro Claude — status do provedor Anthropic e teste mínimo.

Permissão `settings.*` (owner/admin) aplicada no `include_router` em
`app/main.py`, igual ao router de provedores de IA.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.services import aurora_brain

router = APIRouter(prefix="/aurora/brain", tags=["aurora"])


@router.get("/status")
async def brain_status(session: AsyncSession = Depends(get_session)) -> dict:
    return await aurora_brain.status(session)


@router.post("/test")
async def brain_test() -> dict:
    return await aurora_brain.run_test()
