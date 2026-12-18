"""Catálogo e execuções persistentes de squads temporários."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db import get_session
from app.models import Agent, SquadEvent, SquadRun, SquadStepRun, User
from app.schemas import (
    SquadCheckpointDecision,
    SquadDefinitionOut,
    SquadRunActionResponse,
    SquadRunCreate,
    SquadRunDetail,
    SquadRunSummary,
)
from app.services import auth, squad_jobs, squad_registry

router = APIRouter(prefix="/squads", tags=["squads"])

TERMINAL_STATUSES = {"completed", "cancelled"}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _definition_name(definition_id: str) -> str:
    try:
        return squad_registry.get_squad(definition_id).name
    except squad_registry.SquadDefinitionError:
        return definition_id


def _summary(run: SquadRun) -> SquadRunSummary:
    return SquadRunSummary(
        id=run.id,
        definition_id=run.definition_id,
        definition_name=_definition_name(run.definition_id),
        definition_version=run.definition_version,
        objective=run.objective,
        status=run.status,
        current_step=run.current_step,
        total_steps=run.total_steps,
        output_tokens_estimate=run.output_tokens_estimate,
        pending_checkpoint=run.pending_checkpoint,
        error_type=run.error_type,
        error_message=run.error_message,
        created_at=run.created_at,
        updated_at=run.updated_at,
        finished_at=run.finished_at,
    )


def _detail(run: SquadRun) -> SquadRunDetail:
    return SquadRunDetail(
        **_summary(run).model_dump(),
        checkpoint_payload_json=run.checkpoint_payload_json or {},
        steps=run.steps,
        artifacts=run.artifacts,
        events=run.events,
    )


async def _owned_run(
    session: AsyncSession,
    run_id: str,
    user: User,
    *,
    details: bool = False,
) -> SquadRun:
    query = select(SquadRun).where(SquadRun.id == run_id, SquadRun.user_id == user.id)
    if details:
        query = query.options(
            selectinload(SquadRun.steps),
            selectinload(SquadRun.artifacts),
            selectinload(SquadRun.events),
        )
    run = (await session.execute(query)).scalar_one_or_none()
    if not run:
        raise HTTPException(status_code=404, detail="Execução de squad não encontrada")
    return run


async def _append_event(
    session: AsyncSession,
    run: SquadRun,
    event_type: str,
    payload: dict | None = None,
) -> None:
    run.last_event_sequence = (run.last_event_sequence or 0) + 1
    session.add(
        SquadEvent(
            run_id=run.id,
            sequence=run.last_event_sequence,
            event_type=event_type,
            payload_json=payload or {},
        )
    )
    await session.flush()


@router.get("/definitions", response_model=list[SquadDefinitionOut])
async def list_definitions() -> list[SquadDefinitionOut]:
    return [
        SquadDefinitionOut(
            id=item.id,
            version=item.version,
            name=item.name,
            description=item.description,
            category=item.category,
            color=item.color,
            max_steps=item.max_steps,
            max_output_tokens=item.max_output_tokens,
            agent_ids=list(item.agent_ids),
            steps=[
                {
                    "id": step.id,
                    "title": step.title,
                    "agent_id": step.agent_id,
                    "checkpoint_after": step.checkpoint_after,
                    "max_attempts": step.max_attempts,
                }
                for step in item.steps
            ],
        )
        for item in squad_registry.list_squads()
    ]


@router.get("/runs", response_model=list[SquadRunSummary])
async def list_runs(
    limit: int = Query(default=30, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.current_user),
):
    runs = list(
        (
            await session.execute(
                select(SquadRun).where(SquadRun.user_id == user.id).order_by(SquadRun.created_at.desc()).limit(limit)
            )
        ).scalars()
    )
    return [_summary(run) for run in runs]


@router.post(
    "/runs",
    response_model=SquadRunActionResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(auth.require_permission("squads.manage"))],
)
async def create_run(
    body: SquadRunCreate,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.current_user),
):
    try:
        definition = squad_registry.get_squad(body.definition_id)
    except squad_registry.SquadDefinitionError as exc:
        raise HTTPException(status_code=404, detail="Squad não encontrado") from exc

    available_agents = set(
        (
            await session.execute(
                select(Agent.id).where(
                    Agent.id.in_(definition.agent_ids),
                    Agent.enabled.is_(True),
                )
            )
        ).scalars()
    )
    missing = [agent_id for agent_id in definition.agent_ids if agent_id not in available_agents]
    if missing:
        raise HTTPException(
            status_code=409,
            detail=f"Agentes indisponíveis para este squad: {', '.join(missing)}",
        )

    run = SquadRun(
        user_id=user.id,
        definition_id=definition.id,
        definition_version=definition.version,
        objective=body.objective.strip(),
        status="queued",
        total_steps=len(definition.steps),
        max_output_tokens=definition.max_output_tokens,
    )
    session.add(run)
    await session.flush()
    for sequence, step in enumerate(definition.steps):
        session.add(
            SquadStepRun(
                run_id=run.id,
                step_id=step.id,
                sequence=sequence,
                title=step.title,
                agent_id=step.agent_id,
                max_attempts=step.max_attempts,
                checkpoint_after=step.checkpoint_after,
            )
        )
    await _append_event(
        session,
        run,
        "queued",
        {"definition_id": definition.id, "definition_version": definition.version},
    )
    await session.commit()
    await auth.audit(
        session,
        "squad.run.create",
        user,
        run.id,
        metadata={"definition_id": definition.id, "steps": len(definition.steps)},
    )
    squad_jobs.dispatcher.submit(run.id)
    return SquadRunActionResponse(run_id=run.id, status="queued")


@router.get("/runs/{run_id}", response_model=SquadRunDetail)
async def get_run(
    run_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.current_user),
):
    return _detail(await _owned_run(session, run_id, user, details=True))


@router.post(
    "/runs/{run_id}/approve",
    response_model=SquadRunActionResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(auth.require_permission("squads.manage"))],
)
async def approve_checkpoint(
    run_id: str,
    body: SquadCheckpointDecision,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.current_user),
):
    run = await _owned_run(session, run_id, user, details=True)
    if run.status != "waiting_approval" or not run.pending_checkpoint:
        raise HTTPException(status_code=409, detail="Esta execução não aguarda aprovação")
    step = next((item for item in run.steps if item.step_id == run.pending_checkpoint), None)
    if not step or step.status != "completed":
        raise HTTPException(status_code=409, detail="Checkpoint inconsistente")

    step.approved_at = _now()
    step.approved_by_user_id = user.id
    approval_note = (body.note or "").strip()
    if approval_note:
        step.output_json = {**(step.output_json or {}), "approval_note": approval_note}
    run.status = "queued"
    run.pending_checkpoint = None
    run.checkpoint_payload_json = {}
    run.updated_at = _now()
    run.lease_owner = None
    run.lease_expires_at = None
    run.heartbeat_at = None
    await _append_event(
        session,
        run,
        "checkpoint_approved",
        {"step_id": step.step_id, "has_note": bool(approval_note)},
    )
    await session.commit()
    await auth.audit(
        session,
        "squad.checkpoint.approve",
        user,
        run.id,
        metadata={"step_id": step.step_id, "has_note": bool(approval_note)},
    )
    squad_jobs.dispatcher.submit(run.id)
    return SquadRunActionResponse(run_id=run.id, status="queued")


@router.post(
    "/runs/{run_id}/retry",
    response_model=SquadRunActionResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(auth.require_permission("squads.manage"))],
)
async def retry_run(
    run_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.current_user),
):
    run = await _owned_run(session, run_id, user, details=True)
    if run.status != "error":
        raise HTTPException(status_code=409, detail="Apenas execuções com erro podem ser repetidas")
    if run.current_step >= run.total_steps:
        raise HTTPException(status_code=409, detail="Não há etapa pendente para repetir")

    step = next((item for item in run.steps if item.sequence == run.current_step), None)
    if not step:
        raise HTTPException(status_code=409, detail="Estado da etapa não encontrado")
    step.status = "pending"
    step.attempt_count = 0
    step.output_tokens_estimate = 0
    step.error_type = None
    step.error_message = None
    step.started_at = None
    step.finished_at = None
    run.status = "queued"
    run.error_type = None
    run.error_message = None
    run.finished_at = None
    run.updated_at = _now()
    run.lease_owner = None
    run.lease_expires_at = None
    run.heartbeat_at = None
    await _append_event(session, run, "retried", {"step_id": step.step_id})
    await session.commit()
    await auth.audit(
        session,
        "squad.run.retry",
        user,
        run.id,
        metadata={"step_id": step.step_id},
    )
    squad_jobs.dispatcher.submit(run.id)
    return SquadRunActionResponse(run_id=run.id, status="queued")


@router.post(
    "/runs/{run_id}/cancel",
    response_model=SquadRunActionResponse,
    dependencies=[Depends(auth.require_permission("squads.manage"))],
)
async def cancel_run(
    run_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.current_user),
):
    run = await _owned_run(session, run_id, user, details=True)
    if run.status in TERMINAL_STATUSES:
        raise HTTPException(status_code=409, detail="A execução já foi encerrada")
    run.status = "cancelled"
    run.pending_checkpoint = None
    run.checkpoint_payload_json = {}
    run.finished_at = _now()
    run.updated_at = _now()
    run.lease_owner = None
    run.lease_expires_at = None
    run.heartbeat_at = None
    for step in run.steps:
        if step.status == "running":
            step.status = "skipped"
            step.finished_at = _now()
    await _append_event(session, run, "cancelled")
    await session.commit()
    await auth.audit(session, "squad.run.cancel", user, run.id)
    return SquadRunActionResponse(run_id=run.id, status="cancelled")
