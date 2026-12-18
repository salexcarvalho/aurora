"""Aurora L6 · estado do envio da agenda ao Meetbot (somente leitura).

Protegido por `integrations.read` no próprio router e restrito ao owner da
agenda (mesmo usuário do sync), como `aurora_agenda` e `aurora_briefing`.
Não expõe o token do Meetbot.
"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import User
from app.services import agenda_sync, meetbot_sync
from app.services import auth as auth_service

router = APIRouter(
    prefix="/aurora/meetbot",
    tags=["aurora"],
    dependencies=[Depends(auth_service.require_permission("integrations.read"))],
)


@router.get("/status")
async def meetbot_status(
    user: User = Depends(auth_service.current_user),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    if user.id != await agenda_sync.owner_user_id(session):
        raise HTTPException(status_code=403, detail="Permissão negada")
    return await asyncio.to_thread(meetbot_sync.get_status)
