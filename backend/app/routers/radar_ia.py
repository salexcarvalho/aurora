"""Radar IA — relatórios diários de notícias de IA (somente leitura).

Autenticação/permissão aplicadas no `include_router` em `app/main.py`, como os
demais routers pessoais. Handlers síncronos: o FastAPI os executa em threadpool,
então a leitura de disco não bloqueia o event loop.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Path, Query

from app.services import radar_ia

router = APIRouter(prefix="/radar-ia", tags=["radar-ia"])


@router.get("/latest", response_model=radar_ia.RadarReport)
def latest() -> radar_ia.RadarReport:
    report = radar_ia.latest_report()
    if report is None:
        raise HTTPException(status_code=404, detail="Nenhum relatório do Radar IA disponível.")
    return report


@router.get("/reports", response_model=list[radar_ia.RadarReportSummary])
def list_reports(limit: int = Query(default=30, ge=1, le=radar_ia.MAX_LIST_LIMIT)):
    return radar_ia.list_reports(limit)


@router.get("/reports/{report_date}", response_model=radar_ia.RadarReport)
def get_report(report_date: str = Path(pattern=r"^\d{4}-\d{2}-\d{2}$")) -> radar_ia.RadarReport:
    try:
        report = radar_ia.get_report(report_date)
    except radar_ia.InvalidReportDate as exc:
        raise HTTPException(status_code=422, detail="Data inválida (use YYYY-MM-DD).") from exc
    if report is None:
        raise HTTPException(status_code=404, detail="Relatório do Radar IA não encontrado.")
    return report
