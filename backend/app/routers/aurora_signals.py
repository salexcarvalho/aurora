"""Aurora F · sinais externos e "agora" (somente leitura).

Permissão (`integrations.read`) aplicada no `include_router` em `app/main.py`. Os sinais trazem
remetentes, assuntos e pendências pessoais: além da permissão, só o owner da agenda (mesmo
usuário do sync) lê, como `aurora_sino` e `aurora_uptime`.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import User
from app.services import agenda_sync, aurora_heartbeat, signals
from app.services import auth as auth_service


async def require_owner(
    user: User = Depends(auth_service.current_user),
    session: AsyncSession = Depends(get_session),
) -> User:
    if user.id != await agenda_sync.owner_user_id(session):
        raise HTTPException(status_code=403, detail="Permissão negada")
    return user


router = APIRouter(prefix="/aurora", tags=["aurora"], dependencies=[Depends(require_owner)])

MAX_LIMIT = 200


@router.get("/signals")
async def list_signals(
    since: datetime | None = None,
    limit: int = Query(50, ge=1, le=MAX_LIMIT),
) -> dict[str, Any]:
    read = await asyncio.to_thread(signals.read_signals, None, since)
    items = [s.to_json() for s in read.signals[:limit]]
    return {"items": items, "total": len(read.signals), "skipped_lines": read.skipped, "limit": limit}


@router.get("/now")
async def get_now() -> dict[str, Any]:
    return await aurora_heartbeat.build_now(datetime.now(timezone.utc))
