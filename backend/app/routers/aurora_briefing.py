"""Aurora · Bom dia — resumo proativo (manhã, tarde ou noite).

O resumo inclui a agenda (pessoal): além de `integrations.read`, só o owner da
agenda (mesmo usuário do sync) pode lê-lo, como em `aurora_agenda`. A permissão
também é exigida aqui, então um `include_router` simples em `app/main.py` basta.

`period` (`morning`|`afternoon`|`night`) padrão pela hora local; o resumo é guardado por (data, período).
`acknowledged_at` é a 1ª ativação do dia do usuário (a voz só fala a rotina automática uma vez por dia).
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import User
from app.services import agenda_sync, morning_briefing, morning_settings
from app.services import auth as auth_service

router = APIRouter(
    prefix="/aurora/briefing",
    tags=["aurora"],
    dependencies=[Depends(auth_service.require_permission("integrations.read"))],
)

Period = Annotated[Literal["morning", "afternoon", "night"] | None, Query(description="Padrão pela hora local")]


async def _owner_only(user: User, session: AsyncSession) -> None:
    if user.id != await agenda_sync.owner_user_id(session):
        raise HTTPException(status_code=403, detail="Permissão negada")


async def _with_ack(briefing: dict[str, Any], user: User, session: AsyncSession) -> dict[str, Any]:
    acknowledged = await morning_settings.get_ack(session, user.id, morning_settings.local_day())
    return {**briefing, "acknowledged_at": acknowledged.isoformat() if acknowledged else None}


@router.get("/today")
async def briefing_today(
    period: Period = None,
    refresh: bool = False,
    user: User = Depends(auth_service.current_user),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    await _owner_only(user, session)
    briefing = await morning_briefing.generate(period=period, refresh=refresh)
    return await _with_ack(briefing, user, session)


@router.post("/today/refresh")
async def briefing_refresh(
    period: Period = None,
    user: User = Depends(auth_service.current_user),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """Refaz o resumo se o do período tem mais de 30 min; senão devolve o existente."""
    await _owner_only(user, session)
    briefing = await morning_briefing.generate(period=period, refresh=True)
    return await _with_ack(briefing, user, session)


@router.post("/today/ack")
async def briefing_ack(
    user: User = Depends(auth_service.current_user),
    session: AsyncSession = Depends(get_session),
) -> dict[str, str]:
    """Registra a 1ª ativação do dia (idempotente: repetir devolve o primeiro horário)."""
    await _owner_only(user, session)
    acknowledged = await morning_settings.ack(session, user.id)
    return {"acknowledged_at": acknowledged.isoformat()}
