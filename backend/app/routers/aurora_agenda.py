"""Aurora · Agenda — visão do dia a partir do snapshot do Outlook.

Permissão `integrations.read` aplicada no `include_router` em `app/main.py`;
além dela, só o owner da agenda (mesmo usuário do sync) pode ler: a agenda é
pessoal e `integrations.read` também é concedida a outros papéis.
"""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import User
from app.services import agenda_hermes_sync, agenda_sync, agenda_view
from app.services import auth as auth_service

router = APIRouter(prefix="/aurora/agenda", tags=["aurora"])


@router.get("/today")
async def agenda_today(
    date_: str | None = Query(default=None, alias="date", pattern=r"^\d{4}-\d{2}-\d{2}$"),
    user: User = Depends(auth_service.current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    if user.id != await agenda_sync.owner_user_id(session):
        raise HTTPException(status_code=403, detail="Permissão negada")
    now = datetime.now(timezone.utc)
    if date_ is None:
        day = now.astimezone(agenda_view.LOCAL_TZ).date()
    else:
        try:
            day = date.fromisoformat(date_)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="Data inválida (use YYYY-MM-DD).") from exc
    snapshot = await asyncio.to_thread(agenda_sync.load_snapshot_for_day, day)
    if snapshot is None:
        return agenda_view.build_day_view([], day, now, None)
    return agenda_view.build_day_view(snapshot.events, day, now, snapshot.captured_at)


@router.post("/sync")
async def agenda_sync_now(
    user: User = Depends(auth_service.current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Sincroniza a agenda agora (coletor do Hermes + recarga), igual à ferramenta `sincronizar_agenda`.

    Dispara por voz sem passar pelo LLM. Sempre 200 com `sincronizado` true/false e `motivo` honesto
    (gateway parado, Outlook deslogado, agentes locais desligados...); só o dono da agenda executa.
    """
    if user.id != await agenda_sync.owner_user_id(session):
        raise HTTPException(status_code=403, detail="Permissão negada")
    return await agenda_hermes_sync.sync(session, user.id, channel="voz", conversation_id=None, downgraded=False)
