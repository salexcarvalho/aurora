from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.services import performance

router = APIRouter(prefix="/performance", tags=["performance"])


@router.get("/report")
async def performance_report(session: AsyncSession = Depends(get_session)):
    body = await performance.report(session)
    await session.commit()
    return body


@router.post("/metrics/reset")
async def reset_metrics(session: AsyncSession = Depends(get_session)):
    performance.reset()
    await performance.reset_persisted(session)
    await session.commit()
    return {"status": "ok"}
