from __future__ import annotations

from datetime import date as date_type

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import Report
from app.schemas import ReportOut

router = APIRouter(prefix="/reports", tags=["reports"])


@router.get("/daily", response_model=ReportOut)
async def daily_report(
    date: date_type | None = Query(default=None),
    session: AsyncSession = Depends(get_session),
):
    stmt = select(Report).where(Report.kind == "daily")
    if date:
        stmt = stmt.where(Report.date == date)
    stmt = stmt.order_by(Report.created_at.desc()).limit(1)
    report = (await session.execute(stmt)).scalar_one_or_none()
    if not report:
        raise HTTPException(status_code=404, detail="Nenhum relatório diário encontrado")
    return report


@router.get("/{report_id}", response_model=ReportOut)
async def get_report(report_id: str, session: AsyncSession = Depends(get_session)):
    report = await session.get(Report, report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Relatório não encontrado")
    return report
