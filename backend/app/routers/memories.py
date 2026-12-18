from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import Agent, AgentMemory, Project, User
from app.schemas import (
    MemoryCompressionOut,
    MemoryCreate,
    MemoryOut,
    MemoryRetrieveOut,
    MemoryRetrieveRequest,
    MemoryUpdate,
)
from app.services import auth, memory_conclave, obsidian_kb
from app.services.agent_registry import DayContext

router = APIRouter(prefix="/memories", tags=["memories"])


async def _validate_agent(session: AsyncSession, agent_id: str | None) -> None:
    if not agent_id:
        return
    if not await session.get(Agent, agent_id):
        raise HTTPException(status_code=404, detail="Agente não encontrado")


async def _validate_project(session: AsyncSession, project_id: str | None) -> None:
    if not project_id:
        return
    if not await session.get(Project, project_id):
        raise HTTPException(status_code=404, detail="Projeto não encontrado")


@router.get("", response_model=list[MemoryOut])
async def list_memories(
    agent_id: str | None = Query(default=None),
    project_id: str | None = Query(default=None),
    memory_type: str | None = Query(default=None),
    include_global: bool = Query(default=True),
    active: bool | None = Query(default=True),
    session: AsyncSession = Depends(get_session),
):
    stmt = select(AgentMemory)
    if agent_id:
        if include_global:
            stmt = stmt.where((AgentMemory.agent_id == agent_id) | (AgentMemory.scope == "global"))
        else:
            stmt = stmt.where(AgentMemory.agent_id == agent_id)
    if project_id:
        stmt = stmt.where(AgentMemory.project_id == project_id)
    if memory_type:
        stmt = stmt.where(AgentMemory.memory_type == memory_type)
    if active is not None:
        stmt = stmt.where(AgentMemory.active.is_(active))
    stmt = stmt.order_by(AgentMemory.importance.desc(), AgentMemory.updated_at.desc())
    return (await session.execute(stmt)).scalars().all()


@router.post("", response_model=MemoryOut, status_code=201)
async def create_memory(
    body: MemoryCreate,
    user: User = Depends(auth.require_permission("memories.*")),
    session: AsyncSession = Depends(get_session),
):
    if body.memory_type == "short_term":
        raise HTTPException(status_code=422, detail="Short Term Memory é virtual e vem do histórico recente.")
    await _validate_agent(session, body.agent_id)
    await _validate_project(session, body.project_id)
    memory = await memory_conclave.upsert_memory(
        session,
        memory_type=body.memory_type,
        agent_id=body.agent_id if body.scope == "agent" else None,
        project_id=body.project_id if body.scope == "project" else body.project_id,
        user_id=user.id if body.scope == "user" else None,
        scope=body.scope,
        content=body.content.strip(),
        tags=[tag.strip() for tag in body.tags if tag.strip()][:12],
        importance=body.importance,
        source_type=body.source_type,
        source_id=body.source_id,
        created_by_user_id=user.id,
    )
    await session.commit()
    await session.refresh(memory)
    await obsidian_kb.export_memory(session, memory)
    await session.commit()
    await session.refresh(memory)
    await auth.audit(
        session,
        "memories.create",
        user,
        resource=memory.id,
        metadata={"agent_id": memory.agent_id, "scope": memory.scope},
    )
    return memory


@router.patch("/{memory_id}", response_model=MemoryOut)
async def update_memory(
    memory_id: str,
    body: MemoryUpdate,
    user: User = Depends(auth.require_permission("memories.*")),
    session: AsyncSession = Depends(get_session),
):
    memory = await session.get(AgentMemory, memory_id)
    if not memory:
        raise HTTPException(status_code=404, detail="Memória não encontrada")
    changes = body.model_dump(exclude_unset=True)
    await _validate_agent(session, changes.get("agent_id"))
    await _validate_project(session, changes.get("project_id"))
    if "content" in changes and changes["content"] is not None:
        changes["content"] = changes["content"].strip()
        changes["summary"] = memory_conclave.compress_text(changes["content"])
        changes["fingerprint"] = memory_conclave.memory_fingerprint(changes["content"])
        changes["tokens_estimate"] = memory_conclave.estimate_tokens(changes["summary"])
    if "tags" in changes and changes["tags"] is not None:
        changes["tags"] = [tag.strip() for tag in changes["tags"] if tag.strip()][:12]
    if changes.get("scope") == "global":
        changes["agent_id"] = None
        changes["project_id"] = None
        changes["user_id"] = None
    if changes.get("scope") == "user":
        changes["user_id"] = user.id
        changes["agent_id"] = None
    if changes.get("scope") == "project":
        changes["agent_id"] = None
    for key, value in changes.items():
        setattr(memory, key, value)
    await session.commit()
    await session.refresh(memory)
    if memory.active:
        await obsidian_kb.export_memory(session, memory)
        await session.commit()
        await session.refresh(memory)
    await auth.audit(session, "memories.update", user, resource=memory.id)
    return memory


@router.delete("/{memory_id}", status_code=204)
async def delete_memory(
    memory_id: str,
    user: User = Depends(auth.require_permission("memories.*")),
    session: AsyncSession = Depends(get_session),
):
    memory = await session.get(AgentMemory, memory_id)
    if not memory:
        raise HTTPException(status_code=404, detail="Memória não encontrada")
    await session.delete(memory)
    await session.commit()
    await auth.audit(session, "memories.delete", user, resource=memory_id)


@router.post("/conclave/retrieve", response_model=list[MemoryRetrieveOut])
async def retrieve_conclave(
    body: MemoryRetrieveRequest,
    user: User = Depends(auth.require_permission("memories.*")),
    session: AsyncSession = Depends(get_session),
):
    agent = await session.get(Agent, body.agent_id or "aurora")
    if not agent:
        raise HTTPException(status_code=404, detail="Agente não encontrado")
    ctx = DayContext(today="", projects=[], open_tasks=[], goals=[], memories=[])
    memories = await memory_conclave.retrieve_for_agent(
        session,
        agent=agent,
        ctx=ctx,
        command=body.query,
        user_id=user.id,
        limit=body.limit,
    )
    await session.commit()
    return memories


@router.post("/conclave/compress", response_model=MemoryCompressionOut)
async def compress_conclave(
    agent_id: str | None = Query(default=None),
    memory_type: str | None = Query(default=None),
    user: User = Depends(auth.require_permission("memories.*")),
    session: AsyncSession = Depends(get_session),
):
    stats = await memory_conclave.compress_existing(session, agent_id=agent_id, memory_type=memory_type)
    await session.commit()
    await auth.audit(session, "memories.compress", user, metadata=stats)
    return stats
