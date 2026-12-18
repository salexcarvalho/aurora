"""Núcleo orquestrador Aurora: simulação de seleção e planos pendentes de aprovação.

Nenhum endpoint executa agentes, chama LLM ou realiza ação externa. A decisão de
aprovação apenas muda status e registra auditoria.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db import get_session
from app.models import AuroraPlan, Project, User
from app.schemas.aurora_orchestrator import (
    ApprovalDecision,
    ApprovalOut,
    CatalogReloadOut,
    PlanOut,
    PlanStep,
    SelectionRequest,
    SelectionResult,
    SquadListOut,
)
from app.services import aurora_chat_orca, auth
from app.services import aurora_orchestrator as orchestrator
from app.services import aurora_plan_decision as plan_decision
from app.services.aurora_catalog import get_catalog, reload_catalog

router = APIRouter(prefix="/aurora/orchestrator", tags=["aurora-orchestrator"])

PERM_READ = "squads.read"
PERM_WRITE = "squads.manage"
RESTRICTED_GROUPS = {"corp"}


async def _project_restricted(session: AsyncSession, project_id: str | None) -> bool:
    """Restrição vem SEMPRE do cadastro do projeto, nunca do cliente."""
    if not project_id:
        return False
    project = await session.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Projeto não encontrado")
    return project.risk == "restricted" or (project.project_group or "") in RESTRICTED_GROUPS


def _plan_out(plan: AuroraPlan) -> PlanOut:
    approval = plan.approval
    return PlanOut(
        id=plan.id,
        request_id=plan.request_id,
        status=plan.status,
        request_text=plan.request_text,
        project_id=plan.project_id,
        project_restricted=plan.project_restricted,
        squad_id=plan.squad_id,
        human_fallback=plan.human_fallback,
        catalog_version=plan.catalog_version,
        selection=SelectionResult.model_validate(plan.selection_json),
        steps=[PlanStep.model_validate(step) for step in plan.steps],
        approval=ApprovalOut.model_validate(approval),
        created_at=plan.created_at,
    )


@router.get("/squads", response_model=SquadListOut)
async def list_squads(_user: User = Depends(auth.require_permission(PERM_READ))) -> SquadListOut:
    catalog = get_catalog()
    return SquadListOut(catalog_version=catalog.version, squads=catalog.list_squads())


@router.post("/catalog/reload", response_model=CatalogReloadOut)
async def reload_squad_catalog(
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.require_permission(PERM_WRITE)),
) -> CatalogReloadOut:
    """Invalida o cache e relê o catálogo versionado (após editar config/aurora-catalog)."""
    catalog = reload_catalog()
    await auth.audit(session, "aurora.catalog.reload", user, resource=catalog.version)
    return CatalogReloadOut(catalog_version=catalog.version, squads=len(catalog.list_squads()))


@router.post("/simulate", response_model=SelectionResult)
async def simulate(
    payload: SelectionRequest,
    session: AsyncSession = Depends(get_session),
    _user: User = Depends(auth.require_permission(PERM_READ)),
) -> SelectionResult:
    restricted = await _project_restricted(session, payload.project_id)
    return orchestrator.select_squad(payload.request_text, get_catalog(), restricted)


@router.post("/plans", response_model=PlanOut, status_code=status.HTTP_201_CREATED)
async def create_plan(
    payload: SelectionRequest,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.require_permission(PERM_WRITE)),
) -> PlanOut:
    restricted = await _project_restricted(session, payload.project_id)
    plan = await orchestrator.persist_plan(
        session,
        user_id=user.id,
        request_text=payload.request_text,
        project_id=payload.project_id,
        restricted=restricted,
        catalog=get_catalog(),
    )
    await auth.audit(session, "aurora.plan.create", user, resource=plan.id, metadata={"request_id": plan.request_id})
    return await _load_plan(session, plan.id, user)


async def _load_plan(session: AsyncSession, plan_id: str, user: User) -> PlanOut:
    query = (
        select(AuroraPlan)
        .where(AuroraPlan.id == plan_id, AuroraPlan.requester_user_id == user.id)
        .options(selectinload(AuroraPlan.steps), selectinload(AuroraPlan.approval))
        .execution_options(populate_existing=True)
    )
    plan = (await session.execute(query)).scalar_one_or_none()
    if plan is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plano não encontrado")
    return _plan_out(plan)


@router.get("/plans/{plan_id}", response_model=PlanOut)
async def get_plan(
    plan_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.require_permission(PERM_READ)),
) -> PlanOut:
    return await _load_plan(session, plan_id, user)


@router.post("/plans/{plan_id}/decision", response_model=PlanOut)
async def decide_plan(
    plan_id: str,
    payload: ApprovalDecision,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(auth.require_permission(PERM_WRITE)),
) -> PlanOut:
    """Registra a decisão humana. Aprovar um plano executável despacha a execução no Orca (V3)."""
    try:
        result = await plan_decision.decide(
            session,
            user,
            plan_id,
            payload.decision,
            note=payload.note,
            source=plan_decision.SOURCE_COCKPIT,
            enforce_expiry=True,
        )
    except plan_decision.PlanNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Plano não encontrado") from exc
    except plan_decision.PlanAlreadyDecided as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Plano já decidido") from exc
    except plan_decision.PlanExpired as exc:  # vale para aprovar e rejeitar; o plano fica intacto
        raise HTTPException(status_code=status.HTTP_410_GONE, detail=aurora_chat_orca.DECISION_EXPIRED_DETAIL) from exc
    except plan_decision.PolicyDenied as exc:  # deny da política vence a aprovação humana
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except plan_decision.FallbackNotApprovable as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Plano com fallback humano não pode ser aprovado"
        ) from exc
    out = await _load_plan(session, plan_id, user)
    if result.run is not None:
        out.run_id, out.run_state = result.run.id, result.run.state
    if result.push is not None:
        out.push_ok, out.push_reason = result.push.ok, result.push.reason
    return out
