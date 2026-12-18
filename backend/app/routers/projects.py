from __future__ import annotations

from dataclasses import asdict
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import Project, User
from app.schemas import ProjectCreate, ProjectOut, ProjectSyncOut, ProjectUpdate
from app.services import auth, memory_conclave, obsidian_kb, project_git, project_sync
from app.services.project_visibility import DISK_MISSING, STATUS_DISCOVERED

router = APIRouter(prefix="/projects", tags=["projects"])

GIT_STATUS_LIMIT = 100


@router.get("", response_model=list[ProjectOut])
async def list_projects(
    git: bool = Query(True, description="Inclui o status git dos projetos com path (git=false pula)."),
    status: str | None = Query(None, max_length=40, description="Filtra pelo status de negócio (ex.: descoberto)."),
    disk_status: Literal["ativo", "nao_encontrado"] | None = Query(None, description="Filtra pela presença no disco."),
    session: AsyncSession = Depends(get_session),
):
    query = select(Project).order_by(Project.name)
    if status:
        query = query.where(Project.status == status)
    if disk_status:
        query = query.where(Project.disk_status == disk_status)
    projects = (await session.execute(query)).scalars().all()
    items = [ProjectOut.model_validate(project) for project in projects]
    if git:
        # Só o recorte pedido, curados primeiro e com teto: com ~120 projetos descobertos não são 120 chamadas.
        probe = [item for item in items if item.path and item.disk_status != DISK_MISSING]
        probe.sort(key=lambda item: item.status == STATUS_DISCOVERED)
        probe = probe[:GIT_STATUS_LIMIT]
        statuses = await project_git.collect_git_status([item.path for item in probe if item.path])
        for item in probe:
            item.git, item.git_error = statuses.get(item.path or "", (None, None))
    return items


@router.post(
    "/sync",
    response_model=ProjectSyncOut,
    dependencies=[Depends(auth.require_permission("automations.*"))],
)
async def sync_projects(
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.current_user),
):
    """Varre o disco pelo host agent e sincroniza `projects` (D-U2, sob demanda). Exige `automations.*`."""
    try:
        summary = await project_sync.sync_projects(session, trigger="api", actor_id=user.id)
    except project_sync.SyncBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if summary.status == project_sync.STATUS_HOST_DOWN:
        raise HTTPException(status_code=503, detail="Host agent indisponível: a lista de projetos não foi alterada.")
    return ProjectSyncOut.model_validate(asdict(summary))


@router.post("", response_model=ProjectOut, status_code=201)
async def create_project(
    body: ProjectCreate,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.current_user),
):
    project = Project(**body.model_dump())
    session.add(project)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(status_code=409, detail="Projeto já existe") from exc
    await session.refresh(project)
    memory = await memory_conclave.record_project_memory(session, project, user_id=user.id)
    await obsidian_kb.export_project(project)
    await obsidian_kb.export_memory(session, memory)
    await session.commit()
    await session.refresh(project)
    return project


@router.patch("/{project_id}", response_model=ProjectOut)
async def update_project(
    project_id: str,
    body: ProjectUpdate,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.current_user),
):
    project = await session.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Projeto não encontrado")
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(project, key, value)
    await session.commit()
    await session.refresh(project)
    memory = await memory_conclave.record_project_memory(session, project, user_id=user.id)
    await obsidian_kb.export_project(project)
    await obsidian_kb.export_memory(session, memory)
    await session.commit()
    await session.refresh(project)
    return project


@router.delete("/{project_id}", status_code=204)
async def delete_project(project_id: str, session: AsyncSession = Depends(get_session)):
    project = await session.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Projeto não encontrado")
    await session.delete(project)
    await session.commit()
