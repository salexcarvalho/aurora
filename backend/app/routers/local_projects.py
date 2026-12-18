from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import User
from app.schemas import LocalProjectCatalogOut, LocalProjectSummaryOut, OpenLocalProjectRequest, ToolExecuteResponse
from app.services import auth, desktop_host, operational_tools

router = APIRouter(prefix="/local-projects", tags=["local-projects"])


@router.get("", response_model=LocalProjectCatalogOut)
async def list_projects(
    user: User = Depends(auth.current_user),
    session: AsyncSession = Depends(get_session),
):
    try:
        evidence = await desktop_host.list_local_projects()
    except desktop_host.DesktopHostUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except desktop_host.DesktopHostError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    projects = evidence.get("projects") or []
    await auth.audit(
        session,
        "local_projects.list",
        user,
        status_value="ok",
        metadata={
            "project_count": len(projects),
            "roots": list(evidence.get("roots") or []),
        },
    )
    await session.commit()
    return LocalProjectCatalogOut(
        roots=list(evidence.get("roots") or []),
        projects=projects,
    )


@router.post("/{project_id}/open-claude", response_model=ToolExecuteResponse)
async def open_project(
    project_id: str,
    body: OpenLocalProjectRequest,
    user: User = Depends(auth.current_user),
    session: AsyncSession = Depends(get_session),
):
    params = {"project_id": project_id}
    try:
        result = await operational_tools.execute(
            "desktop.open_claude_workspace",
            params,
            confirmed=body.confirmed,
        )
    except operational_tools.ToolUnavailable as exc:
        await auth.audit(
            session,
            "local_projects.open_claude",
            user,
            resource=project_id,
            status_value="blocked",
            metadata={"project_id": project_id, "error_type": type(exc).__name__},
        )
        await session.commit()
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except operational_tools.ToolError as exc:
        result = {
            "ok": False,
            "tool_id": "desktop.open_claude_workspace",
            "status": "error",
            "reason": str(exc),
        }

    await auth.audit(
        session,
        "local_projects.open_claude",
        user,
        resource=project_id,
        status_value="ok" if result.get("ok") else str(result.get("status") or "blocked"),
        metadata={
            "project_id": project_id,
            "launch_method": (result.get("evidence") or {}).get("launch_method"),
        },
    )
    await session.commit()
    return ToolExecuteResponse(
        ok=bool(result.get("ok")),
        tool_id="desktop.open_claude_workspace",
        status=result.get("status") or ("approved" if result.get("ok") else "blocked"),
        evidence=result.get("evidence") or {},
        reason=result.get("reason"),
    )


@router.get("/{project_id}/summary", response_model=LocalProjectSummaryOut)
async def summarize_project(
    project_id: str,
    user: User = Depends(auth.current_user),
    session: AsyncSession = Depends(get_session),
):
    try:
        result = await desktop_host.summarize_local_project(project_id)
    except desktop_host.DesktopHostUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except desktop_host.DesktopHostError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    await auth.audit(
        session,
        "local_projects.summary",
        user,
        resource=project_id,
        status_value="ok",
        metadata={"summary_source": result.get("summary_source")},
    )
    await session.commit()
    return result
