from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import Project, Task, User
from app.schemas import TaskCreate, TaskOut, TaskUpdate
from app.services import auth, memory_conclave, obsidian_kb

router = APIRouter(prefix="/tasks", tags=["tasks"])


@router.get("", response_model=list[TaskOut])
async def list_tasks(
    project: str | None = Query(default=None),
    project_id: str | None = Query(default=None),
    priority: str | None = Query(default=None),
    status: str | None = Query(default=None),
    assignee_agent_id: str | None = Query(default=None),
    session: AsyncSession = Depends(get_session),
):
    stmt = select(Task)
    if project_id:
        stmt = stmt.where(Task.project_id == project_id)
    if project:
        stmt = stmt.where(Task.project_name == project)
    if priority:
        stmt = stmt.where(Task.priority == priority)
    if status:
        stmt = stmt.where(Task.status == status)
    if assignee_agent_id:
        stmt = stmt.where(Task.assignee_agent_id == assignee_agent_id)
    return (await session.execute(stmt.order_by(Task.created_at))).scalars().all()


@router.post("", response_model=TaskOut, status_code=201)
async def create_task(
    body: TaskCreate,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.current_user),
):
    project_id = body.project_id
    project_name = body.project_name
    if body.project_id:
        proj = await session.get(Project, body.project_id)
        if not proj:
            raise HTTPException(status_code=404, detail="Projeto não encontrado")
        project_name = proj.name
    elif body.project_name:
        proj = (await session.execute(select(Project).where(Project.name == body.project_name))).scalar_one_or_none()
        project_id = proj.id if proj else None
    start_date = body.start_date or date.today()
    end_date = body.end_date or start_date
    if end_date < start_date:
        raise HTTPException(status_code=422, detail="Data final não pode ser anterior ao início")
    task = Task(
        title=body.title,
        description=body.description,
        start_date=start_date,
        end_date=end_date,
        priority=body.priority,
        project_name=project_name,
        project_id=project_id,
        requester_user_id=body.requester_user_id or user.id,
        assignee_user_id=body.assignee_user_id,
        assignee_agent_id=body.assignee_agent_id,
        status="open",
    )
    session.add(task)
    await session.commit()
    await session.refresh(task)
    memories = await memory_conclave.record_task_memory(session, task, user_id=user.id)
    await obsidian_kb.export_memories(session, memories)
    await obsidian_kb.export_task(task)
    await session.commit()
    await session.refresh(task)
    return task


@router.patch("/{task_id}", response_model=TaskOut)
async def update_task(
    task_id: str,
    body: TaskUpdate,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.current_user),
):
    task = await session.get(Task, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Tarefa não encontrada")
    changes = body.model_dump(exclude_unset=True)
    if "project_id" in changes and changes["project_id"]:
        project = await session.get(Project, changes["project_id"])
        if not project:
            raise HTTPException(status_code=404, detail="Projeto não encontrado")
        changes["project_name"] = project.name
    next_start = changes.get("start_date", task.start_date)
    next_end = changes.get("end_date", task.end_date)
    if next_end < next_start:
        raise HTTPException(status_code=422, detail="Data final não pode ser anterior ao início")
    for key, value in changes.items():
        setattr(task, key, value)
    await session.commit()
    await session.refresh(task)
    memories = await memory_conclave.record_task_memory(session, task, user_id=user.id)
    await obsidian_kb.export_memories(session, memories)
    await obsidian_kb.export_task(task)
    await session.commit()
    await session.refresh(task)
    return task


@router.delete("/{task_id}", status_code=204)
async def delete_task(task_id: str, session: AsyncSession = Depends(get_session)):
    task = await session.get(Task, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Tarefa não encontrada")
    await session.delete(task)
    await session.commit()
