"""Aurora L7 · sino de alertas: feed do `alerts.jsonl` e marca de leitura por usuário.

Permissão (`integrations.read`) aplicada no `include_router` em `app/main.py`.
O feed (`alerts.jsonl`) é pessoal do dono da Aurora: além da permissão, só o owner
da agenda (mesmo usuário do sync) lê ou marca alertas, como em `aurora_briefing`.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import User
from app.services import agenda_sync, auth
from app.services import aurora_alert_feed as feed


async def require_owner(
    user: User = Depends(auth.current_user),
    session: AsyncSession = Depends(get_session),
) -> User:
    if user.id != await agenda_sync.owner_user_id(session):
        raise HTTPException(status_code=403, detail="Permissão negada")
    return user


router = APIRouter(prefix="/aurora/alerts", tags=["aurora"])

MAX_LIMIT = 200


class SeenIn(BaseModel):
    until: datetime | None = None


@router.get("")
async def list_alerts(
    since: datetime | None = None,
    unread: bool = False,
    limit: int = Query(50, ge=1, le=MAX_LIMIT),
    offset: int = Query(0, ge=0),
    user: User = Depends(require_owner),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    alerts = await feed.read_alerts()
    seen_until = await feed.get_seen_until(session, user.id)
    items, total = feed.select_page(alerts, seen_until, feed.to_utc(since) if since else None, unread, limit, offset)
    return {
        "items": items,
        "total": total,
        "unread_count": feed.unread_count(alerts, seen_until),
        "limit": limit,
        "offset": offset,
    }


@router.post("/seen")
async def mark_seen(
    body: SeenIn | None = None,
    user: User = Depends(require_owner),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    until = (body.until if body else None) or datetime.now().astimezone()
    seen_until = await feed.mark_seen(session, user.id, until)
    alerts = await feed.read_alerts()
    return {"seen_until": seen_until.isoformat(), "unread_count": feed.unread_count(alerts, seen_until)}
