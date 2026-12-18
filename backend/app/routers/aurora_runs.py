"""Aurora V3: execuções (runs) despachadas para o Orca. Somente leitura."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import AuroraPlan, OrcaRun, Project, User
from app.schemas.aurora_runs import RunListOut, RunOut, RunSnapshot
from app.services import auth

router = APIRouter(prefix="/aurora/runs", tags=["aurora-runs"])

PERM_READ = "squads.read"
LIST_LIMIT = 100


def _run_out(run: OrcaRun, project_name: str | None) -> RunOut:
    snapshot = RunSnapshot.model_validate(run.last_snapshot) if run.last_snapshot else None
    return RunOut(
        id=run.id,
        plan_id=run.plan_id,
        project_id=run.project_id,
        project_name=project_name,
        worktree_path=run.worktree_path or "",
        branch=run.branch,
        state=run.state,
        last_snapshot=snapshot,
        pr_url=run.pr_url,
        created_at=run.created_at,
        finished_at=run.finished_at,
    )


@router.get("", response_model=RunListOut)
async def list_runs(
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.require_permission(PERM_READ)),
) -> RunListOut:
    query = (
        select(OrcaRun, Project.name)
        .join(AuroraPlan, AuroraPlan.id == OrcaRun.plan_id)
        .outerjoin(Project, Project.id == OrcaRun.project_id)
        .where(AuroraPlan.requester_user_id == user.id)
        .order_by(OrcaRun.created_at.desc())
        .limit(LIST_LIMIT)
    )
    rows = (await session.execute(query)).all()
    return RunListOut(items=[_run_out(run, name) for run, name in rows])


@router.get("/{run_id}", response_model=RunOut)
async def get_run(
    run_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.require_permission(PERM_READ)),
) -> RunOut:
    # Escopo igual ao dos planos: só o solicitante do plano enxerga o run.
    query = (
        select(OrcaRun)
        .join(AuroraPlan, AuroraPlan.id == OrcaRun.plan_id)
        .where(OrcaRun.id == run_id, AuroraPlan.requester_user_id == user.id)
    )
    run = (await session.execute(query)).scalar_one_or_none()
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run não encontrado")
    project = await session.get(Project, run.project_id) if run.project_id else None
    return _run_out(run, project.name if project else None)
