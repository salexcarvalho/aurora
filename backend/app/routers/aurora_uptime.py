"""Aurora L5 · disponibilidade dos serviços (somente leitura).

Permissão (`integrations.read`) aplicada no `include_router` em `app/main.py`,
como os demais routers pessoais da Aurora. Além dela, só o owner (mesmo usuário
do sync da agenda) lê: a resposta traz as URLs dos alvos monitorados e o último
erro de cada checagem, ou seja, o mapa da infraestrutura pessoal do dono.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import User
from app.services import agenda_sync, uptime_check
from app.services import auth as auth_service


async def require_owner(
    user: User = Depends(auth_service.current_user),
    session: AsyncSession = Depends(get_session),
) -> User:
    if user.id != await agenda_sync.owner_user_id(session):
        raise HTTPException(status_code=403, detail="Permissão negada")
    return user


router = APIRouter(prefix="/aurora/uptime", tags=["aurora"], dependencies=[Depends(require_owner)])

MAX_HISTORY_HOURS = 168


@router.get("")
async def get_uptime(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    return await uptime_check.build_overview(session)


@router.get("/{target_id}/history")
async def get_history(
    target_id: str,
    hours: int = Query(24, ge=1, le=MAX_HISTORY_HOURS),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    if target_id not in {t.id for t in uptime_check.load_targets()}:
        raise HTTPException(status_code=404, detail="Alvo não encontrado")
    return await uptime_check.build_history(session, target_id, hours)
