"""Aurora L3 · clima e alertas do município (somente leitura).

Permissão (`integrations.read`) aplicada no `include_router` em `app/main.py`,
como os demais routers pessoais da Aurora.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.services import weather_sync

router = APIRouter(prefix="/aurora/weather", tags=["aurora"])


@router.get("")
async def get_weather(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    return await weather_sync.build_response(session)
