from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import User, UserToolShortcut
from app.schemas import (
    ToolExecuteResponse,
    UserToolShortcutCreate,
    UserToolShortcutExecute,
    UserToolShortcutOut,
    UserToolShortcutUpdate,
)
from app.services import auth, tool_shortcuts

router = APIRouter(prefix="/tool-shortcuts", tags=["tool-shortcuts"])


async def _owned(session: AsyncSession, shortcut_id: str, user_id: str):
    item = await session.get(UserToolShortcut, shortcut_id)
    if not item or item.user_id != user_id:
        raise HTTPException(status_code=404, detail="Ferramenta não encontrada.")
    return item


@router.get("", response_model=list[UserToolShortcutOut])
async def list_shortcuts(
    user: User = Depends(auth.current_user),
    session: AsyncSession = Depends(get_session),
):
    return await tool_shortcuts.list_for_user(session, user.id)


@router.post("", response_model=UserToolShortcutOut, status_code=201)
async def create_shortcut(
    body: UserToolShortcutCreate,
    user: User = Depends(auth.current_user),
    session: AsyncSession = Depends(get_session),
):
    try:
        item = await tool_shortcuts.create(
            session,
            user_id=user.id,
            name=body.name,
            kind=body.kind,
            target=body.target,
        )
    except tool_shortcuts.ToolShortcutConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except tool_shortcuts.ToolShortcutError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await auth.audit(
        session,
        "tool_shortcuts.create",
        user,
        resource=item.id,
        metadata={"kind": item.kind, "risk": item.risk},
    )
    await session.commit()
    return item


@router.patch("/{shortcut_id}", response_model=UserToolShortcutOut)
async def update_shortcut(
    shortcut_id: str,
    body: UserToolShortcutUpdate,
    user: User = Depends(auth.current_user),
    session: AsyncSession = Depends(get_session),
):
    item = await _owned(session, shortcut_id, user.id)
    try:
        item = await tool_shortcuts.update(session, item, name=body.name, target=body.target)
    except tool_shortcuts.ToolShortcutConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except tool_shortcuts.ToolShortcutError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await auth.audit(session, "tool_shortcuts.update", user, resource=item.id)
    await session.commit()
    return item


@router.delete("/{shortcut_id}", status_code=204)
async def delete_shortcut(
    shortcut_id: str,
    user: User = Depends(auth.current_user),
    session: AsyncSession = Depends(get_session),
):
    item = await _owned(session, shortcut_id, user.id)
    await session.delete(item)
    await auth.audit(session, "tool_shortcuts.delete", user, resource=item.id)
    await session.commit()
    return Response(status_code=204)


@router.post("/{shortcut_id}/execute", response_model=ToolExecuteResponse)
async def execute_shortcut(
    shortcut_id: str,
    body: UserToolShortcutExecute,
    user: User = Depends(auth.current_user),
    session: AsyncSession = Depends(get_session),
):
    item = await _owned(session, shortcut_id, user.id)
    try:
        result = await tool_shortcuts.execute(item, confirmed=body.confirmed)
    except tool_shortcuts.ToolShortcutError as exc:
        result = {
            "ok": False,
            "tool_id": f"shortcut.{item.id}",
            "status": "error",
            "reason": str(exc),
        }
    await auth.audit(
        session,
        "tool_shortcuts.execute",
        user,
        resource=item.id,
        status_value="ok" if result.get("ok") else str(result.get("status")),
        metadata={"kind": item.kind, "launch_method": (result.get("evidence") or {}).get("launch_method")},
    )
    await session.commit()
    return ToolExecuteResponse(
        ok=bool(result.get("ok")),
        tool_id=str(result.get("tool_id")),
        status=result.get("status", "error"),
        evidence=result.get("evidence") or {},
        reason=result.get("reason"),
    )
