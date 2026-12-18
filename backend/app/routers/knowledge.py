from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import User
from app.schemas import (
    ExternalKnowledgeSearchOut,
    ExternalKnowledgeVaultStatus,
    KnowledgeBacklinkRequest,
    KnowledgeNoteCreate,
    KnowledgeNoteOut,
    KnowledgeNoteUpdate,
    KnowledgeSearchOut,
    KnowledgeSummaryOut,
    KnowledgeSyncOut,
    KnowledgeVaultStatus,
)
from app.services import auth, external_obsidian, obsidian_kb

router = APIRouter(prefix="/knowledge", tags=["knowledge"])


def _note_out(note: obsidian_kb.Note) -> KnowledgeNoteOut:
    return KnowledgeNoteOut(
        path=note.path,
        kind=note.kind,
        title=note.title,
        body=note.body,
        frontmatter=note.frontmatter,
        backlinks=note.backlinks,
        summary=note.summary,
    )


@router.get("/vault/status", response_model=KnowledgeVaultStatus)
async def vault_status():
    return obsidian_kb.vault_status()


@router.get("/external/status", response_model=ExternalKnowledgeVaultStatus)
async def external_vault_status(
    _user: User = Depends(auth.require_permission("knowledge.*")),
):
    return await asyncio.to_thread(external_obsidian.status)


@router.get("/external/search", response_model=list[ExternalKnowledgeSearchOut])
async def search_external_vault(
    query: str = Query(min_length=1, max_length=200),
    limit: int = Query(default=12, ge=1, le=50),
    user: User = Depends(auth.require_permission("knowledge.*")),
    session: AsyncSession = Depends(get_session),
):
    try:
        results = await asyncio.to_thread(external_obsidian.search, query, limit=limit)
    except external_obsidian.ExternalObsidianError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    await auth.audit(
        session,
        "knowledge.external_search",
        user,
        status_value="ok",
        metadata={"query_length": len(query), "result_count": len(results)},
    )
    await session.commit()
    return results


@router.post("/vault/sync", response_model=KnowledgeSyncOut)
async def sync_vault(
    user: User = Depends(auth.require_permission("knowledge.*")),
    session: AsyncSession = Depends(get_session),
):
    stats = await obsidian_kb.sync_all(session, user_id=user.id)
    await session.commit()
    await auth.audit(session, "knowledge.sync", user, metadata=stats)
    return stats


@router.get("/notes", response_model=list[KnowledgeSearchOut])
async def search_notes(
    kind: str | None = Query(default=None),
    query: str = Query(default=""),
    agent_id: str | None = Query(default=None),
    project_id: str | None = Query(default=None),
    limit: int = Query(default=12, ge=1, le=50),
):
    try:
        return obsidian_kb.search_notes(
            kind=kind,
            query=query,
            agent_id=agent_id,
            project_id=project_id,
            limit=limit,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/notes", response_model=KnowledgeNoteOut, status_code=201)
async def create_note(
    body: KnowledgeNoteCreate,
    user: User = Depends(auth.require_permission("knowledge.*")),
    session: AsyncSession = Depends(get_session),
):
    try:
        note = obsidian_kb.create_note(
            kind=body.kind,
            title=body.title,
            body=body.body,
            metadata={
                **body.metadata,
                "agent_id": body.agent_id,
                "project_id": body.project_id,
                "tags": body.tags,
                "created_by_user_id": user.id,
            },
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await auth.audit(session, "knowledge.create_note", user, resource=note.path)
    return _note_out(note)


@router.get("/notes/{note_path:path}", response_model=KnowledgeNoteOut)
async def read_note(note_path: str):
    try:
        return _note_out(obsidian_kb.read_note(note_path))
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=404, detail="Nota não encontrada") from exc


@router.patch("/notes/{note_path:path}", response_model=KnowledgeNoteOut)
async def update_note(
    note_path: str,
    body: KnowledgeNoteUpdate,
    user: User = Depends(auth.require_permission("knowledge.*")),
    session: AsyncSession = Depends(get_session),
):
    try:
        note = obsidian_kb.update_note(
            note_path,
            title=body.title,
            body=body.body,
            metadata={
                **(body.metadata or {}),
                **({"tags": body.tags} if body.tags is not None else {}),
                "updated_by_user_id": user.id,
            },
        )
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=404, detail="Nota não encontrada") from exc
    await auth.audit(session, "knowledge.update_note", user, resource=note.path)
    return _note_out(note)


@router.post("/notes/{note_path:path}/backlinks", response_model=KnowledgeNoteOut)
async def create_backlink(
    note_path: str,
    body: KnowledgeBacklinkRequest,
    user: User = Depends(auth.require_permission("knowledge.*")),
    session: AsyncSession = Depends(get_session),
):
    try:
        note = obsidian_kb.add_backlink(note_path, body.target_path, body.label)
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=404, detail="Nota não encontrada") from exc
    await auth.audit(
        session,
        "knowledge.create_backlink",
        user,
        resource=note.path,
        metadata={"target_path": body.target_path},
    )
    return _note_out(note)


@router.post("/notes/{note_path:path}/summary", response_model=KnowledgeSummaryOut)
async def summarize_note(note_path: str):
    try:
        note = obsidian_kb.read_note(note_path)
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=404, detail="Nota não encontrada") from exc
    return KnowledgeSummaryOut(path=note.path, summary=note.summary or "")
