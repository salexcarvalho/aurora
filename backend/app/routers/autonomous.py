from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import User
from app.schemas import AgentSnapshotOut
from app.services import agent_telemetry, auth

router = APIRouter(prefix="/autonomous", tags=["autonomous"])


@router.get("/snapshot", response_model=AgentSnapshotOut)
async def get_snapshot(
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.current_user),
):
    return await agent_telemetry.snapshot(session, user)
