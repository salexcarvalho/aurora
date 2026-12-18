"""Agentes locais (ADR 0026): resolver fala, listar agentes e decidir pendências de aprovação por voz.

Tudo atrás de `automations.*`. Com `LOCAL_AGENTS_ENABLED=false` (padrão) toda rota responde 503 com o motivo
acionável. Quem executa no desktop é o host agent; aqui só se orquestra, aplica a política e audita.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import User
from app.schemas.local_agents import (
    CatalogResponse,
    DecisionRequest,
    DecisionResponse,
    PendingOut,
    PendingResponse,
    ResolveRequest,
    ResolveResponse,
)
from app.services import auth, local_agents

router = APIRouter(prefix="/local-agents", tags=["local-agents"])

PERM_LOCAL_AGENTS = "automations.*"


def _http(exc: local_agents.LocalAgentsError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.detail)


def _pending(row) -> PendingOut | None:
    return PendingOut.model_validate(local_agents.pending_view(row)) if row is not None else None


@router.get("", response_model=CatalogResponse)
async def list_local_agents(_user: User = Depends(auth.require_permission(PERM_LOCAL_AGENTS))) -> dict:
    try:
        return await local_agents.catalog()
    except local_agents.LocalAgentsError as exc:
        raise _http(exc) from exc


@router.post("/resolve", response_model=ResolveResponse)
async def resolve_text(
    body: ResolveRequest,
    user: User = Depends(auth.require_permission(PERM_LOCAL_AGENTS)),
    session: AsyncSession = Depends(get_session),
) -> ResolveResponse:
    """Resolvedor determinístico (sem LLM). `handled=false` = não é pedido de app local: siga para o chat."""
    try:
        outcome = await local_agents.handle_text(session, user.id, body.text, conversation_id=body.conversation_id)
    except local_agents.LocalAgentsError as exc:
        raise _http(exc) from exc
    return ResolveResponse(
        handled=outcome.handled,
        speech=outcome.speech,
        result=outcome.result,
        pending=_pending(outcome.pending),
        options=outcome.options,
    )


@router.get("/pending", response_model=PendingResponse)
async def get_pending(
    user: User = Depends(auth.require_permission(PERM_LOCAL_AGENTS)),
    session: AsyncSession = Depends(get_session),
) -> PendingResponse:
    try:
        local_agents.ensure_enabled()
    except local_agents.LocalAgentsError as exc:
        raise _http(exc) from exc
    return PendingResponse(pending=_pending(await local_agents.current_pending(session, user.id)))


@router.post("/pending/{pending_id}/decision", response_model=DecisionResponse)
async def decide_pending(
    pending_id: str,
    body: DecisionRequest,
    user: User = Depends(auth.require_permission(PERM_LOCAL_AGENTS)),
    session: AsyncSession = Depends(get_session),
) -> DecisionResponse:
    try:
        decision = await local_agents.decide(session, user.id, pending_id, approve=body.approve, spoken=body.spoken)
    except local_agents.LocalAgentsError as exc:
        raise _http(exc) from exc
    still_open = decision.pending if decision.state == local_agents.STATE_PENDING else None
    return DecisionResponse(
        state=decision.state, speech=decision.speech, result=decision.result, pending=_pending(still_open)
    )
