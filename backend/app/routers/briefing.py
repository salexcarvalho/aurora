from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sse_starlette.sse import EventSourceResponse

import app.db as db_module
from app.db import get_session
from app.models import Briefing, BriefingEvent, User
from app.schemas import (
    BriefingOut,
    BriefingRunRequest,
    BriefingRunResponse,
    BriefingSummary,
)
from app.services import auth, briefing_jobs
from app.services.briefing import broker

router = APIRouter(prefix="/briefing", tags=["briefing"])
list_router = APIRouter(prefix="/briefings", tags=["briefing"])


async def _owned_briefing(
    session: AsyncSession,
    briefing_id: str,
    user: User,
    *,
    messages: bool = False,
) -> Briefing:
    query = select(Briefing).where(
        Briefing.id == briefing_id,
        Briefing.user_id == user.id,
    )
    if messages:
        query = query.options(selectinload(Briefing.messages))
    briefing = (await session.execute(query)).scalar_one_or_none()
    if not briefing:
        raise HTTPException(status_code=404, detail="Briefing não encontrado")
    return briefing


@router.post("/run", response_model=BriefingRunResponse, status_code=202)
async def run(
    body: BriefingRunRequest,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.current_user),
):
    briefing = Briefing(
        user_id=user.id,
        user_command=body.command,
        status="queued",
        mode=body.mode,
        target_agent_id=body.target_agent_id,
        history_json=[{"role": item.role, "text": item.text} for item in body.history],
        checkpoint="queued",
    )
    session.add(briefing)
    await session.commit()
    await session.refresh(briefing)
    briefing_jobs.dispatcher.submit(briefing.id)
    return BriefingRunResponse(briefing_id=briefing.id, status="queued")


@router.post("/{briefing_id}/retry", response_model=BriefingRunResponse, status_code=202)
async def retry_briefing(
    briefing_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.current_user),
):
    briefing = await _owned_briefing(session, briefing_id, user)
    try:
        await briefing_jobs.retry(session, briefing)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    briefing_jobs.dispatcher.submit(briefing.id)
    return BriefingRunResponse(briefing_id=briefing.id, status="queued")


@router.post("/{briefing_id}/cancel", response_model=BriefingRunResponse)
async def cancel_briefing(
    briefing_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.current_user),
):
    briefing = await _owned_briefing(session, briefing_id, user)
    try:
        await briefing_jobs.cancel(session, briefing)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    briefing_jobs.dispatcher.cancel(briefing.id)
    await broker.publish(
        briefing.id,
        "error",
        {
            "message": "Solicitação cancelada. Estou pronto para um novo comando.",
            "error_type": "CancelledByUser",
            "cancelled": True,
        },
    )
    return BriefingRunResponse(briefing_id=briefing.id, status="cancelled")


@router.get("/{briefing_id}", response_model=BriefingOut)
async def get_briefing(
    briefing_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.current_user),
):
    return await _owned_briefing(session, briefing_id, user, messages=True)


@router.get("/{briefing_id}/stream")
async def stream(
    briefing_id: str,
    request: Request,
    after: int = Query(default=0, ge=0),
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.current_user),
):
    # Autoriza antes de abrir a resposta longa. O gerador usa sessões curtas.
    await _owned_briefing(session, briefing_id, user)
    cursor = after
    if last_event_id:
        try:
            cursor = max(cursor, int(last_event_id))
        except ValueError:
            pass

    async def event_generator():
        nonlocal cursor
        try:
            while not await request.is_disconnected():
                async with db_module.SessionLocal() as event_session:
                    events = list(
                        (
                            await event_session.execute(
                                select(BriefingEvent)
                                .where(
                                    BriefingEvent.briefing_id == briefing_id,
                                    BriefingEvent.sequence > cursor,
                                )
                                .order_by(BriefingEvent.sequence)
                                .limit(100)
                            )
                        ).scalars()
                    )
                    current = await event_session.get(Briefing, briefing_id)

                terminal = False
                for event in events:
                    cursor = event.sequence
                    yield {
                        "id": str(event.sequence),
                        "event": event.event_type,
                        "data": json.dumps(event.payload_json, ensure_ascii=False),
                    }
                    if event.event_type in {"done", "error"}:
                        terminal = True
                if terminal:
                    return
                if current is None or current.user_id != user.id:
                    return
                if current.status in {"completed", "error", "cancelled"} and not events:
                    return
                await broker.wait(briefing_id, timeout=1.0)
        finally:
            broker.close(briefing_id)

    return EventSourceResponse(event_generator(), ping=15)


@list_router.get("", response_model=list[BriefingSummary])
async def list_briefings(
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.current_user),
):
    return list(
        (
            await session.execute(
                select(Briefing).where(Briefing.user_id == user.id).order_by(Briefing.started_at.desc()).limit(50)
            )
        ).scalars()
    )
