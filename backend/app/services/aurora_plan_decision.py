"""Decisão humana sobre um plano pendente da Aurora (aprovar/recusar).

Serviço único usado pelo cockpit (`POST /aurora/orchestrator/plans/{id}/decision`) e pelo
bot do Telegram. `source` registra de onde veio a decisão (trilha de aprovação e auditoria).
Aprovar um plano executável despacha a execução no Orca (V3); falha do host não desfaz a aprovação.
Aprovar um plano de push (V5, `aurora_push`) publica a branch aprovada; o resultado vem em `push`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import AuroraPlan, OrcaRun, Project, User
from app.services import aurora_chat_orca, aurora_gates, aurora_push, auth, orca_runs

SOURCE_COCKPIT = "cockpit"
SOURCE_TELEGRAM = "telegram"
STATUS_PENDING = "pending_approval"
DECISION_APPROVED = "approved"


class PlanNotFound(LookupError):
    """Plano inexistente ou de outro solicitante."""


class PlanAlreadyDecided(RuntimeError):
    """O plano não está mais pendente de aprovação."""


class PlanExpired(RuntimeError):
    """O prazo de decisão do plano (30 min a partir do pedido de aprovação) acabou."""


class FallbackNotApprovable(RuntimeError):
    """Plano com fallback humano não pode ser aprovado."""


class PolicyDenied(PermissionError):
    """A política (gate do catálogo) nega o plano: aprovar é recusado; recusar continua permitido."""


@dataclass(frozen=True)
class DecisionResult:
    plan_id: str
    decision: str
    run: OrcaRun | None
    push: aurora_push.PushResult | None = None  # V5: resultado quando o plano aprovado era um push


async def _refuse_if_denied(session: AsyncSession, user: User, plan: AuroraPlan, source: str) -> None:
    """Gate negado vence a aprovação humana: recusa ANTES de mudar o plano, registra e levanta `PolicyDenied`."""
    project = await session.get(Project, plan.project_id) if plan.project_id else None
    restricted = plan.project_restricted or (project is not None and orca_runs.project_is_restricted(project))
    gates = aurora_gates.denied_gates(plan.selection_json, restricted)
    if not gates:
        return
    message = aurora_gates.denial_message(gates)
    now = datetime.now(timezone.utc)
    event = {
        "event": "approve_denied_by_policy",
        "at": now.isoformat(),
        "by": user.id,
        "gates": gates,
        "source": source,
    }
    plan.approval.audit_trail = [*plan.approval.audit_trail, event]
    await session.commit()
    await auth.audit(
        session,
        "aurora.plan.approve_denied",
        user,
        resource=plan.id,
        status_value="denied",
        metadata={"source": source, "gates": gates},
    )
    raise PolicyDenied(message)


async def decide(
    session: AsyncSession,
    user: User,
    plan_id: str,
    decision: str,
    *,
    note: str = "",
    source: str = SOURCE_COCKPIT,
    enforce_expiry: bool = False,
) -> DecisionResult:
    query = (
        select(AuroraPlan)
        .where(AuroraPlan.id == plan_id, AuroraPlan.requester_user_id == user.id)
        .options(selectinload(AuroraPlan.steps), selectinload(AuroraPlan.approval))
    )
    plan = (await session.execute(query)).scalar_one_or_none()
    if plan is None:
        raise PlanNotFound(plan_id)
    if plan.status != STATUS_PENDING:
        raise PlanAlreadyDecided(plan_id)
    if enforce_expiry and aurora_chat_orca.is_expired(plan):
        raise PlanExpired(plan_id)
    if plan.human_fallback and decision == DECISION_APPROVED:
        raise FallbackNotApprovable(plan_id)
    if decision == DECISION_APPROVED:
        await _refuse_if_denied(session, user, plan, source)
    push_claims = aurora_push.claims_of(plan)
    is_push = aurora_push.is_push_plan(plan)
    now = datetime.now(timezone.utc)
    plan.status = decision
    approval = plan.approval
    approval.status = decision
    approval.decided_by = user.id
    approval.decision_note = note or None
    approval.decided_at = now
    approval.audit_trail = [
        *approval.audit_trail,
        {"event": f"plan_{decision}", "at": now.isoformat(), "by": user.id, "note": note, "source": source},
    ]
    await session.commit()
    await auth.audit(session, f"aurora.plan.{decision}", user, resource=plan.id, metadata={"source": source})
    if decision != DECISION_APPROVED:
        return DecisionResult(plan_id=plan_id, decision=decision, run=None)
    if is_push:  # plano de push nunca vai ao Orca: só a ação aprovada, com as regras duras do host
        push = await aurora_push.execute_on_approval(session, plan_id, push_claims, user)
        return DecisionResult(plan_id=plan_id, decision=decision, run=None, push=push)
    run = await orca_runs.dispatch_on_approval(session, plan_id, user)
    return DecisionResult(plan_id=plan_id, decision=decision, run=run)
